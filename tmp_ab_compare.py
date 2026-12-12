"""A/B compare: branch (fix) vs deployed 1.0.2 baseline on the full question set."""
import json


def load(path):
    out = {}
    for line in open(path, encoding='utf-8'):
        r = json.loads(line)
        if r.get('key'):
            out[r['key']] = r
    return out


fix = load('/tmp/fullset_out.jsonl')
base = load('/tmp/fullset_base.jsonl')

print(f"{'key':16s} {'BASE nf/loop/secs':>22s} {'FIX nf/loop/secs':>20s}  same_outcome")
diffs = []
for k in fix:
    b, f = base.get(k), fix[k]
    if not b:
        print(f"{k:16s} MISSING in baseline")
        continue
    same = (b['not_found'] == f['not_found']) and (b['final'] == f['final'])
    if not same:
        diffs.append(k)
    print(
        f"{k:16s} nf={b['not_found']!s:5s} loop={b['loop']!s:5s} {b['total_secs']:6.1f}s "
        f"  nf={f['not_found']!s:5s} loop={f['loop']!s:5s} {f['total_secs']:6.1f}s  {'SAME' if same else 'DIFF'}"
    )
print()
print("keys with different final text:", diffs)
for k in diffs:
    print('=' * 90)
    print(k)
    print('BASE:', base[k]['final'][:500])
    print('FIX :', fix[k]['final'][:500])
