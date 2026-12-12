"""Replace the loop_stats helper in the baseline script with a self-contained version."""
import re

SRC = '/tmp/fullset_base.py'
dst = open(SRC, encoding='utf-8').read()

old_start = dst.index('def loop_stats(')
old_end = dst.index('s = get_settings()')
new_fn = '''def loop_stats(text: str) -> dict:
    """Repeated/bare-number lines, computed without app.core.textutils."""
    def norm(line: str) -> str:
        x = re.sub(r"\\[\\d{1,3}\\]", " ", line or "")
        x = re.sub(r"^\\s*\\d{1,3}[.)]\\s+", "", x)
        x = re.sub(r"\\W+", " ", x, flags=re.UNICODE)
        return " ".join(x.split())

    def bare(line: str) -> bool:
        x = re.sub(r"\\[\\d{1,3}\\]", " ", line or "")
        x = re.sub(r"\\W+", " ", x, flags=re.UNICODE)
        x = " ".join(x.split())
        return bool(x) and x.isdigit()

    lines = [line for line in (text or "").splitlines() if line.strip()]
    seen: list[set[str]] = []
    dups = bares = 0
    for line in lines:
        if bare(line):
            bares += 1
            continue
        toks = set(norm(line).split())
        if not toks:
            continue
        dup = False
        for s in seen:
            if toks == s or (len(toks & s) / len(toks | s) > 0.8):
                dup = True
                break
            if len(toks) <= len(s) and all(
                any(t == u or (min(len(t), len(u)) >= 3 and (t.startswith(u) or u.startswith(t)))
                    for u in s)
                for t in toks
            ):
                dup = True
                break
        if dup:
            dups += 1
            continue
        seen.append(toks)
    return {"lines": len(lines), "dup_lines": dups, "bare_numbers": bares}


'''
dst = dst[:old_start] + new_fn + dst[old_end:]
if 'import re' not in dst.split('def loop_stats')[0]:
    dst = dst.replace('import json\n', 'import json\nimport re\n', 1)
open(SRC, 'w', encoding='utf-8').write(dst)
print('rewritten, has textutils:', 'textutils' in dst)
