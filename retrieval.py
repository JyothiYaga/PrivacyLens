from databricks.ai_search.client import AISearchClient

ENDPOINT = "privacylens-endpoint"
INDEX = "workspace.privacylens.silver_chunks_index"
COLUMNS = ["chunk_id", "law", "section_num", "citation", "page_start", "chunk_text"]

_index = None


def _get_index():
    global _index
    if _index is None:
        client = AISearchClient(disable_notice=True)
        _index = client.get_index(endpoint_name=ENDPOINT, index_name=INDEX)
    return _index


def _rows(res):
    cols = [c["name"] for c in res["manifest"]["columns"]]
    return [dict(zip(cols, row)) for row in res["result"].get("data_array", [])]


def retrieve(question, law=None, k=5, query_type="ANN"):
    kwargs = dict(query_text=question, columns=COLUMNS,
                  num_results=k, query_type=query_type)
    if law:
        kwargs["filters"] = {"law": law}
    return _rows(_get_index().similarity_search(**kwargs))


def _part_number(chunk_id):
    return int(chunk_id.rsplit("_", 1)[1])


def expand_sections(question, hits):
    """Article expansion: return every part of each section found in `hits`.

    Long sections are split into parts (e.g. GDPR_35_1, GDPR_35_2, ...).
    Retrieval may return part 2 while the needed sentence is in part 1, so
    for each retrieved section we fetch all of its parts and keep them in
    order. Sections keep the order in which retrieval first found them.
    One extra index call per law.
    """
    sections_by_law = {}
    for h in hits:
        secs = sections_by_law.setdefault(h["law"], [])
        if h["section_num"] not in secs:
            secs.append(h["section_num"])

    all_parts = {}
    for law, sections in sections_by_law.items():
        res = _get_index().similarity_search(
            query_text=question,
            columns=COLUMNS,
            num_results=50,
            query_type="ANN",
            filters={"law": law, "section_num": sections},
        )
        for row in _rows(res):
            all_parts[row["chunk_id"]] = row

    ordered, seen = [], set()
    for h in hits:
        key = (h["law"], h["section_num"])
        if key in seen:
            continue
        seen.add(key)
        parts = [c for c in all_parts.values() if (c["law"], c["section_num"]) == key]
        parts.sort(key=lambda c: _part_number(c["chunk_id"]))
        ordered.extend(parts or [h])
    return ordered


def retrieve_context(question, law=None, expand=False):
    """ANN search. Both laws by default (3 cards each); 5 cards when one law is chosen.
    With expand=True, every part of each retrieved section is returned."""
    if law:
        hits = retrieve(question, law=law, k=5)
    else:
        hits = retrieve(question, "GDPR", 3) + retrieve(question, "DPDP", 3)
    return expand_sections(question, hits) if expand else hits