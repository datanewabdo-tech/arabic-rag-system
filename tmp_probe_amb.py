from app.generation import pipeline as P

q = "The report mentions the vessel AURORA. What is its MMSI?"
print("explicit:", P._EXPLICIT_ID.search(q))
print("deictic:", P._DEICTIC.search(q))
print("identity deictic:", P._IDENTITY_DEICTIC.search(q))
print("identity intent:", P._IDENTITY_INTENT.search(q))
print("guard:", P._missing_referent(q, None))
