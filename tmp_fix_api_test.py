from pathlib import Path

p = Path("backend/tests/test_api.py")
lines = p.read_text(encoding="utf-8").splitlines()
assert len(lines) == 1082, len(lines)
prefix = lines[:519]  # everything before test_documents_lifecycle
head = lines[519:559]  # lifecycle, up to the "# no image" assertion
mine = lines[561:608]  # the inserted SSB admin test
remainder = lines[609:693]  # the rest of the lifecycle test
rest = lines[693:]  # from test_upload_visibility on
assert head[-1].strip().startswith(")  # no image"), head[-1]
assert mine[0].startswith("def test_ssb_documents_open"), mine[0]
assert remainder[0].strip() == "# new version", remainder[0]
assert rest[0].startswith("def test_upload_visibility"), rest[0]
new = prefix + head + [""] + remainder + [""] + mine + [""] + rest
p.write_text("\n".join(new) + "\n", encoding="utf-8")
print("lines", len(new))
