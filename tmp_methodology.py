"""Detail the baseline methodology loop vs fix."""
import json

for line in open('/tmp/fullset_base.jsonl', encoding='utf-8'):
    r = json.loads(line)
    if r.get('key') == 'methodology':
        print('BASE methodology: lines=%d dups=%d bare=%d' % (r['lines'], r['dup_lines'], r['bare_numbers']))
        print('BASE calls:', [(c['max_tokens'], c['finish'], c['ctok']) for c in r['answer_calls']])
        # show duplicated lines
        seen = set()
        for ln in r['final'].splitlines():
            k = ln.strip()
            if k and k in seen:
                print('  DUP LINE:', k[:120])
            if k:
                seen.add(k)
for line in open('/tmp/fullset_out.jsonl', encoding='utf-8'):
    r = json.loads(line)
    if r.get('key') == 'methodology':
        print('FIX  methodology: lines=%d dups=%d bare=%d' % (r['lines'], r['dup_lines'], r['bare_numbers']))
        print('FIX  calls:', [(c['max_tokens'], c['finish'], c['ctok']) for c in r['answer_calls']])
