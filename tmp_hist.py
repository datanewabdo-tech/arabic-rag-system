"""Document upload times (explains trap_plain historical refusals vs answers)."""
from sqlalchemy import text as sqltext
from sqlalchemy.orm import Session

from app.core.settings import get_settings
from app.db.session import get_engine

s = get_settings()
e = get_engine(s)
with Session(e) as db:
    for row in db.execute(sqltext(
        "select dv.file_name, dv.created_at, d.created_at from document_versions dv "
        "join documents d on d.id = dv.document_id order by dv.created_at"
    )):
        print(row[0][:60], "| version:", row[1], "| doc:", row[2])
