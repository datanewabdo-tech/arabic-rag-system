"""Summarise the 10-run loop verification: loop stats, calls, cache writes, timings."""
import json

runs = []
for line in open('/tmp/verify_10runs.jsonl', encoding='utf-8'):
    r = json.loads(line)
    if r.get('kind') == 'run':
        runs.append(r)

print(f'runs: {len(runs)}')
loops = 0
for r in runs:
    ac = r['answer_calls']
    loops += 1 if r['loop'] else 0
    print(
        f"run {r['run']:2d}: loop={r['loop']} lines={r['lines']:2d} "
        f"dups={r['dup_lines']} bare={r['bare_numbers']} "
        f"total={r['total_secs']:6.2f}s "
        f"answer_calls={[(c['max_tokens'], c['finish'], c['ctok'], c['secs']) for c in ac]} "
        f"loop_detected={r['stats_delta']['llm_loop_detected']} "
        f"trunc_retry={r['stats_delta']['llm_truncated_after_retry']} "
        f"would_cache={r['answer_would_cache']} "
        f"cited={r['cited']} not_found={r['not_found']} route={r['route']}"
    )
print(f'\nTOTAL LOOPS IN FINAL ANSWERS: {loops}/{len(runs)}')
totals = [r['total_secs'] for r in runs]
print(f'total_secs: min={min(totals):.1f} max={max(totals):.1f} avg={sum(totals)/len(totals):.1f}')
cached = [r for r in runs if r['answer_would_cache']]
print(f'runs that would cache an answer: {len(cached)}')
retried = [r for r in runs if r['stats_delta']['llm_truncated_after_retry']]
print(f'runs that did the 2x truncation retry: {len(retried)}')
detected = [r for r in runs if r['stats_delta']['llm_loop_detected']]
print(f'runs with llm_loop_detected: {len(detected)}')
