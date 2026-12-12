"""Summarise the pre-deploy full-set run: per-question status and final answers."""
import json

rows = []
for line in open('/tmp/fullset_out.jsonl', encoding='utf-8'):
    r = json.loads(line)
    if r.get('key'):
        rows.append(r)
    elif r.get('kind') == 'done':
        done = r

print(f"questions: {len(rows)}  fails: {done.get('fails')}")
for r in rows:
    ac = [(c['max_tokens'], c['finish'], c['ctok'], c['secs']) for c in r['answer_calls']]
    status = 'OK ' if r['ok'] else 'FAIL'
    print(
        f"[{status}] {r['key']:16s} route={r['route']:10s} lang={r['lang']} "
        f"nf={r['not_found']} loop={r['loop']} dups={r['dup_lines']} bare={r['bare_numbers']} "
        f"lines={r['lines']:2d} {r['total_secs']:6.1f}s cited={r['cited']} calls={ac}"
    )
print()
for r in rows:
    print('=' * 100)
    print(r['key'])
    print(r['final'])
