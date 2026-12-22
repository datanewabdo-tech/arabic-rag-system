import app.generation.pipeline as P
from app.ssb.inventory import parse_request

q = "Show all available SSB vessels"
print("pipeline file:", P.__file__)
print("parse:", parse_request(q))
print("pre-filter:", bool(P.QueryPipeline._SSB_QUESTION.search(q)))
