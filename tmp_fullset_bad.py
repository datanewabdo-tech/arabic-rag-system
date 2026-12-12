"""Print the four questionable answers from the full-set run."""
import json

want = {'trap_plain', 'unsc', 'dhow', 'long_route_en'}
for line in open('/tmp/fullset_out.jsonl', encoding='utf-8'):
    r = json.loads(line)
    if r.get('key') in want:
        print('=' * 90)
        print(r['key'], '| nf=', r['not_found'], '| cited=', r['cited'],
              '| calls=', [(c['max_tokens'], c['ctok']) for c in r['answer_calls']])
        print(r['final'])
