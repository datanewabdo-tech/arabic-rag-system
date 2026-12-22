from app.generation.pipeline import _SSB_INTENT, QueryPipeline as Q

for q in (
    "Find the vessel called AURORA.",
    "The report mentions the vessel AURORA. What is its MMSI?",
    "Which MMSI belongs to the vessel named in this news item?",
    "Show its history.",
):
    print(repr(q), "pre=", bool(Q._SSB_QUESTION.search(q)), "intent=", bool(_SSB_INTENT.search(q)))
