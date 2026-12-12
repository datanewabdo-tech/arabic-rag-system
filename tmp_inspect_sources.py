"""Find the table-of-contents discussion in demo.docx."""
import re
import zipfile

with zipfile.ZipFile("/mnt/d/Rag project/CHINA/demo.docx") as z:
    xml = z.read("word/document.xml").decode("utf-8", "replace")
text = "\n".join(re.findall(r"<w:t[^>]*>(.*?)</w:t>", xml, flags=re.S))
for m in re.finditer(r"(?i)contents|toc|heading", text):
    s = max(0, m.start() - 250)
    print("...", text[s:m.end() + 400].replace("\n", " "), "...")
    print("-" * 60)
