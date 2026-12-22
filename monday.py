import refresh
from refresh import *
from main import _check_session
from frames import extract
from src.ai import bucketer
from pathlib import Path
from datetime import date
import base64
DAY='2026-12-21'
def checked_roster(client,cid):
    c=client.get_course_detail(cid)
    key={'37757':'数据结构','37535':'数字逻辑与部件设计'}
    if c['title']!=key[cid]:raise ValueError('course mismatch')
    rows={}
    for r in c['lectures']:
        if r.get('date')!=DAY:continue
        k=r['sub_title'] or str(r['sub_id'])
        if k not in rows or r['has_playback']:rows[k]=r
    c['lectures']=sorted(rows.values(),key=lambda r:int(r['sub_id']))
    c['id']=cid
    return c
def catalog():
    client=ICourseClient(login_with_retry(max_attempts=7))
    out=[]
    for cid in [TARGETS[2],TARGETS[1]]:
        for i in range(4):
            try:
                c=checked_roster(client,cid)
                break
            except Exception:
                if i==3:raise
                time.sleep(10)
                _check_session(client)
        out.append(c)
        status('Meetings',len(c['lectures']),'available',sum(r['has_playback'] for r in c['lectures']))
    seal(out,'monday')
class MondayRun(Run):
    def _summarize(self,sub_id,course_title,transcript,transcript_segments):
        if not self._db.get_done_ppt_pages(sub_id,include_empty=True):
            for tr in range(2):
                try:
                    _check_session(self._client)
                    info=self._client.get_sub_info(TARGETS[int(os.environ['COURSE'])],sub_id)
                    url=info['video_list']['0']['preview_url']
                    frames=extract(self._client,self._client.sign_video_url(url))
                    if len(frames)>=12:
                        pages=[{'page_num':i,'created_sec':t,'text':''} for i,(t,b) in enumerate(frames,1)]
                        text,parts,mode,count=bucketer.assemble_multimodal(transcript,transcript_segments,pages,{i:base64.b64decode(b) for i,(t,b) in enumerate(frames,1)},already_deduped=True)
                        if parts:
                            body,model=self._summarizer.summarize(course_title,text,parts)
                            self._db.update_summary(sub_id,body,model)
                            return body
                except Exception as e:
                    status('Board fallback',type(e).__name__)
                    time.sleep(6)
        return super()._summarize(sub_id,course_title,transcript,transcript_segments)
sm.SYSTEM_PROMPT+='\n仅根据本次材料整理。若含复习答疑，请逐题保留题意、解法、易错细节。考试原话只引用音频转录确有的片段，使用材料中的时间段。'
refresh.Run=MondayRun
refresh.roster=checked_roster
if __name__=='__main__':
    with open(os.devnull,'w') as sink,contextlib.redirect_stdout(sink),contextlib.redirect_stderr(sink):
        try:
            if sys.argv[-1]=='list':catalog()
            else:go()
        except Exception as e:
            status('Stopped',type(e).__name__)
            sys.exit(1)
