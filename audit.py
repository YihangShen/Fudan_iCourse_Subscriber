from visual import TARGET
from semester import status,seal
from src.ai.ppt_dedup import match_garbage
import sqlite3
db=sqlite3.connect('file:cached.db?mode=ro',uri=True)
out=[]
for sid,date in db.execute("select sub_id,date from lectures where course_id='38095' and date between '2026-09-07' and '2026-12-17' order by date"):
    counts=dict(db.execute('select ocr_status,count(*) from ppt_pages where sub_id=? group by ocr_status',(sid,)))
    seen=[v[0] for v in db.execute('select dhash from ppt_pages where sub_id=?',(sid,)) if v[0]]
    out.append([date,counts,len(seen),len(match_garbage(seen))])
seal(out,'audit')
