"""Find and process the graph theory and probability lectures after the last export."""
import base64
import contextlib
import json
import os
from pathlib import Path
import sys
import time

from frames import extract
from main import ICourseClient, _check_session, login_with_retry
import refresh
from semester import seal, status
from src.ai import bucketer

TARGETS = {
    '38095': ('集合与图论', '2026-12-17'),
    '38916': ('概率论与数理统计', '2026-12-16'),
}
END = '2026-12-27'

def recent_roster(client, course_id):
    expected, since = TARGETS[course_id]
    course = client.get_course_detail(course_id)
    if course['title'] != expected:
        raise ValueError('Course identity changed')
    unique = {}
    for lecture in course['lectures']:
        if not since < lecture.get('date', '') <= END:
            continue
        key = lecture['sub_title'] or lecture['sub_id']
        previous = unique.get(key)
        if previous is None or (lecture['has_playback'] and not previous['has_playback']):
            unique[key] = lecture
    return dict(id=course_id, title=course['title'], teacher=course['teacher'],
                lectures=sorted(unique.values(),key=lambda x:(x['date'], int(x['sub_id']))))

def catalog():
    client = ICourseClient(login_with_retry(max_attempts=7))
    courses, tasks = [], []
    for course_id in TARGETS:
        for attempt in range(3):
            try:
                _check_session(client)
                course = recent_roster(client, course_id)
                break
            except Exception:
                if attempt == 2:
                    raise
                time.sleep(12)
        courses.append(course)
        for row in course['lectures']:
            if row['has_playback']:
                tasks.append(dict(course=refresh.TARGETS.index(course_id),
                                  lecture=str(row['sub_id']),
                                  day=row['date'], lane=len(tasks), lanes=0))
        status('Course',course_id,'listed',len(course['lectures']),'available',sum(r['has_playback'] for r in course['lectures']))
    for task in tasks:
        task['lanes']=len(tasks)
    seal(courses,'roster')
    with Path(os.environ['GITHUB_OUTPUT']).open('a') as output:
        print('has_work='+('true' if tasks else 'false'),file=output)
        print('matrix='+json.dumps({'include':tasks},separators=(',',':')),file=output)

def selected_roster(client, course_id):
    course = recent_roster(client, course_id)
    lecture_id, day = os.environ['LECTURE_ID'], os.environ['LECTURE_DAY']
    course['lectures']=[r for r in course['lectures'] if str(r['sub_id'])==lecture_id and r['date']==day]
    return course

class TimedNotesRun(refresh.Run):
    def _load_vision_images(self, sub_id, deduped_pages):
        images=super()._load_vision_images(sub_id,deduped_pages)
        if images:
            self.visual_source='课件截图'
        return images

    def _summarize(self,sub_id,course_title,transcript,transcript_segments):
        self.visual_source='无'
        slides=self._db.get_done_ppt_pages(sub_id,include_empty=True)
        if len(slides) < 5:
            try:
                course_id=refresh.TARGETS[int(os.environ['COURSE'])]
                _check_session(self._client)
                info=self._client.get_sub_info(course_id,sub_id)
                url=info['video_list']['0']['preview_url']
                frames=extract(self._client,self._client.sign_video_url(url))
                if len(frames)>=8:
                    pages=[dict(page_num=i,created_sec=t,text='') for i,(t,_) in enumerate(frames,1)]
                    frame_bytes={i:base64.b64decode(b) for i,(_,b) in enumerate(frames,1)}
                    text,parts,_,count=bucketer.assemble_multimodal(
                        transcript,transcript_segments,pages,frame_bytes,already_deduped=True)
                    if count:
                        self.visual_source='录播教室画面'
                        body,model=self._summarizer.summarize(course_title,text,parts)
                        self._db.update_summary(sub_id,body,model)
                        return body
            except Exception as error:
                status('Video frame fallback',type(error).__name__)
        return super()._summarize(sub_id,course_title,transcript,transcript_segments)

refresh.sm.SYSTEM_PROMPT+='\n本次仅整理当堂材料。若有期末复习或答疑，请保留原题、推导和易错点，明确区分任课老师的考试说明和普通课堂练习。'
refresh.Run=TimedNotesRun
refresh.roster=selected_roster

if __name__=='__main__':
    with open(os.devnull,'w') as sink,contextlib.redirect_stdout(sink),contextlib.redirect_stderr(sink):
        try:
            if sys.argv[-1]=='list':
                catalog()
            else:
                refresh.go()
        except Exception as error:
            status('Stopped',type(error).__name__)
            raise SystemExit(1) from None
