"""One line per eval result file: timestamp, label, pass/fail/skip counts."""
import glob
import json

for path in sorted(glob.glob("/mnt/d/rag-fix-arabic/eval/results_*.json")):
    doc = json.load(open(path, encoding="utf-8"))
    s = doc["summary"]
    print(
        f"{doc['meta']['timestamp'][:19]}  {s['passed']:2}/{s['ran']:2} pass  "
        f"{s['failed']} fail  {s['skipped']} skip  [{doc['meta'].get('label', '')}]"
    )
