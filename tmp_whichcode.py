import app

print("APP", app.__file__)
from app.generation.pipeline import MAX_LIST_ITEMS

print("MAX_LIST_ITEMS", MAX_LIST_ITEMS)
try:
    import app.core.textutils as t

    print("TEXTUTILS", t.__file__, hasattr(t, "cut_repeated_tail"))
except Exception as ex:  # noqa: BLE001
    print("TEXTUTILS_FAIL", type(ex).__name__, ex)
