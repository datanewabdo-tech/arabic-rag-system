"""Summarise the 10-run loop reproduction."""
import json

rows = []
for line in open('/tmp/loop_repro_out.jsonl', encoding='utf-8'):
    line = line.strip()
    if line.startswith('{'):
        rows.append(json.loads(line))

loops = 0
for r in rows:
    if r.get('kind') == 'settings':
        print('SETTINGS:', json.dumps(r, ensure_ascii=False))
        continue
    if r.get('kind') != 'run':
        continue
    ans_calls = [c for c in r['calls'] if c['prompt'].startswith('answer_')]
    if r['loop']:
        loops += 1
    print(f"run{r['run']:>2} loop={str(r['loop']):5} dup_lines={r['dup_lines']:>3} "
          f"(exact_norm={r['exact_norm_dups']} near={r['near_dups']} max_sim={r['max_sim']}) "
          f"frags={r['numeric_fragments']} lines={r['lines']} len={r['text_len']} "
          f"total_s={r['total_secs']} answer_calls={len(ans_calls)} "
          f"finish={[c['finish'] for c in ans_calls]} ctok={[c['ctok'] for c in ans_calls]} "
          f"asec={[c['secs'] for c in ans_calls]}")
print(f"\nLOOPS: {loops}/10")
