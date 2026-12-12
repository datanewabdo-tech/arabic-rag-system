"""Print a smoke-run result: loop stats, per-call finish/tokens and raw tails.

usage: python3 tmp_smoke_summary.py <jsonl-path>
"""
import json
import sys

path = sys.argv[1] if len(sys.argv) > 1 else '/tmp/verify_smoke3.jsonl'
r = json.loads(open(path, encoding='utf-8').readline())
print('loop:', r['loop'], 'lines:', r['lines'], 'dups:', r['dup_lines'],
      'bare:', r['bare_numbers'], 'total_s:', r['total_secs'])
print('stats:', r['stats_delta'])
print('would_cache:', r['answer_would_cache'])
for c in r['answer_calls']:
    print('CALL', c['max_tokens'], c['finish'], c['ctok'], c['secs'],
          'tail_repeats=', c['tail_repeats'], 'raw_len=', c['raw_len'])
print('FINAL_LINES', len(r['final'].splitlines()))
print(r['final'])
