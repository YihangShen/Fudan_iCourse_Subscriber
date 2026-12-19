from semester import *
import sqlite3, time
from src.pipeline.lecture_runner import LectureRunner

def survey():
    db=sqlite3.connect('file:cached.db?mode=ro',uri=True)
    client=ICourseClient(login_with_retry(max_attempts=3))
    courses=[]
    for n,cid in enumerate(TARGETS):
        c=roster(client,cid)
        for row in c['lectures']:
            if not row['has_playback']: continue
            sid=str(row['sub_id'])
            a=db.execute('select length(transcript),length(summary),error_stage from lectures where course_id=? and sub_id=?',(cid,sid)).fetchone() or (0,0,None)
            pages,last=db.execute('select count(*),max(created_sec) from ppt_pages where sub_id=?',(sid,)).fetchone()
            row.update(cache=a[0] or 0,old=a[1] or 0,stage=a[2],pages=pages,last=last or 0)
            try:
                parts=client.get_transcript_segments(sid)
                row.update(official=sum(len(t['text']) for t in parts or []),usable=LectureRunner._official_transcript_usable(parts,12,last or 0),end=parts[-1]['end_ms']//1000 if parts else 0)
            except Exception as e:
                row['failure']=type(e).__name__
            time.sleep(0.35)
        courses.append(c)
        seal(courses,'survey')
        status('Course',n+1,'cached',sum(bool(t.get('cache')) for t in c['lectures']),'timed',sum(bool(t.get('usable')) for t in c['lectures']))
if __name__=='__main__':
    with open(os.devnull,'w') as sink,contextlib.redirect_stdout(sink),contextlib.redirect_stderr(sink):
        try: survey()
        except Exception as e:
            status('Failed',type(e).__name__)
            sys.exit(1)
