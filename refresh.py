from semester import TARGETS, seal, status, roster
import os, sys, json, time, contextlib, hashlib
from main import (Database, ICourseClient, login_with_retry, Reporter, Scheduler, Transcriber,
                  Summarizer, LectureRunner, config, _check_session)
from src.ai import summarizer as sm

sm.SYSTEM_PROMPT += """
六、考试证据
若本次课明确谈到考试，末尾另起“### 考试原话与范围”，分清期末、期中和未指明类别。每项摘录一小段确实存在于转录的原话并标注材料给出的时间段（无时间轴则只写来源）。严格区分会考、不考和一般教学重点，不能把作业、例题、往年题升级为考试承诺。没有考试依据则略去此节。
优先对照课件图检查数学和技术细节。
"""

class Notes(Summarizer):
    count=0
    def summarize(self,title,content,content_parts=None):
        self.count=sum(x['type']=='image_url' for x in content_parts or [])
        status('Summarizing',len(content),'chars',self.count,'images')
        client=self._clients['DeepSeek']
        for attempt in range(3):
            try:
                result=self._call_llm(client,'deepseek-flash',title,content,content_parts)
                return result,'DeepSeek/deepseek-flash'
            except Exception as e:
                status('API',type(e).__name__,getattr(e,'status_code',None))
                if attempt==2 or getattr(e,'status_code',None) in (401,402,403):
                    raise
                if self.count>1 and getattr(e,'status_code',None) in (400,413,422):
                    imgs=[i for i,p in enumerate(content_parts) if p['type']=='image_url']
                    omit=set(imgs[1::2])
                    content_parts=[p for i,p in enumerate(content_parts) if i not in omit]
                    self.count-=len(omit)
                time.sleep(8*(attempt+1))

class Run(LectureRunner):
    def _get_transcript(self,existing,course_id,sub_id):
        self.source='FireRed'
        status('Starting FireRed')
        return super()._get_transcript(existing,course_id,sub_id)

def go():
    n,lane=int(os.environ['COURSE']),int(os.environ['LANE'])
    cid=TARGETS[n]
    config.MODEL_PROVIDERS[:]=[p for p in config.MODEL_PROVIDERS if p['name']=='DeepSeek']
    config.MODEL_PROVIDERS[0]['vision']=True
    config.USE_OFFICIAL_TRANSCRIPT=False
    notes=Notes()
    # Spread sign-ins over separate 30-second windows.
    period=30*int(os.environ['LANES'])
    wait=(lane*30+2-time.time())%period
    time.sleep(wait)
    client=ICourseClient(login_with_retry(max_attempts=7))
    for attempt in range(4):
        try:
            c=roster(client,cid)
            break
        except Exception as e:
            status('Roster error',type(e).__name__)
            if attempt==3: raise
            time.sleep(12*(attempt+1))
            _check_session(client)
    items=[r for r in c['lectures'] if r['has_playback']]
    if not items:
        status('No playable lecture for requested date')
        sys.exit(1)
    if len(items)!=1 or items[0]['date']!=os.environ['LECTURE_DAY']:raise ValueError('Lecture identity changed')
    db=Database('fresh/notes.db')
    db.upsert_course(cid,c['title'],c['teacher'])
    reporter=Reporter()
    scheduler=Scheduler(reporter=reporter)
    runner=Run(client,db,scheduler,Transcriber(),notes,reporter)
    failures=[]
    try:
        for i in range(len(items)):
            t=time.monotonic()
            r=items[i]
            sid=str(r['sub_id'])
            db.insert_lecture(sid,cid,r['sub_title'],r['date'])
            status('Start session',i+1)
            notes.count=0
            runner.source='none'
            for attempt in range(5):
                try:
                    if attempt: time.sleep(25*attempt)
                    _check_session(client)
                    runner.prefetch_first(cid,sid)
                    runner.run(cid,c['title'],r)
                except Exception as e:
                    status('Error',type(e).__name__)
                finally:
                    scheduler.audio_downloader.release(sid)
                    scheduler.image_cache.discard(sid)
                item=db.get_lecture(sid)
                if item['summary'] or item['error_stage']=='summarize':
                    break
                status('Retry check',attempt+1,item['error_stage'])
            row=db.get_lecture(sid)
            out={k:row[k] for k in ['sub_id','sub_title','date','summary','transcript','error_stage','summary_model']}
            out.update(id=cid,source=runner.source,images=notes.count,seconds=int(time.monotonic()-t),
                       pages=db.count_total_ppt_pages(sid),image_source=runner.visual_source if item['summary'] else '无')
            seal(out,f'lecture-{sid}')
            status('Finished',i+1,out['source'],out['seconds'],'sec',out['images'],'imgs',len(out['summary'] or ''),'chars',out['error_stage'])
            if not (out['summary'] or '').strip(): failures.append(i)
    finally:
        scheduler.shutdown()
    if failures: sys.exit(1)

if __name__=='__main__':
    with open(os.devnull,'w') as sink,contextlib.redirect_stdout(sink),contextlib.redirect_stderr(sink):
        try: go()
        except Exception as e:
            status('Stopped',type(e).__name__)
            sys.exit(1)
