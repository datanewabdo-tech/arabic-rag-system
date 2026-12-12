"""Print run 1's full looped text with line numbers (exact bad output for the test)."""
import json

for line in open('/tmp/loop_repro_out.jsonl', encoding='utf-8'):
    r = json.loads(line)
    if r.get('kind') == 'run' and r['run'] == 1:
        for i, l in enumerate(r['final'].splitlines(), 1):
            print(f'{i:>3}| {l}')
        break
