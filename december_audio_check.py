"""Compare the available student and instructor recording tracks."""
import base64
import contextlib
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import os
from pathlib import Path
import subprocess
import tempfile
import time

from PIL import Image, ImageDraw
from main import ICourseClient, login_with_retry
from semester import seal, status
from src.ai.transcriber import Transcriber

COURSE = '38095'
LECTURE = '747496'
POINTS = (60, 330, 1020, 2500, 3620, 4850)

def tracks(client):
    info=client.get_sub_info(COURSE,LECTURE)
    urls={}
    for field in ('video_list','playurl'):
        values=info.get(field) or {}
        for key,value in values.items():
            candidate=value.get('preview_url') if isinstance(value,dict) else value
            if not isinstance(candidate,str) or not candidate.startswith(('https://','http://')):
                continue
            if key in urls:
                continue
            urls[key]=candidate if '?' in candidate else client.sign_video_url(candidate)
    return urls

def sample(client, url, start, path):
    stream,headers=client.get_stream_params(url)
    command=['ffmpeg','-nostdin','-hide_banner','-v','error','-y','-headers',headers,'-ss',str(start),
             '-i',stream,'-t','14','-map','0:a:0','-vn','-c:a','pcm_s16le','-ar','16000','-ac','1',str(path)]
    try:
        result=subprocess.run(command,capture_output=True,timeout=45)
        return result.returncode==0 and path.stat().st_size>1000
    except (TimeoutError, OSError, subprocess.TimeoutExpired):
        return False

def main():
    client=ICourseClient(login_with_retry(max_attempts=7))
    sessions=client.get_course_detail(COURSE)
    row=next(r for r in sessions['lectures'] if str(r['sub_id'])==LECTURE)
    if row['date']!='2026-12-24' or not row['has_playback']:
        raise ValueError('Wrong recording')
    urls=tracks(client)
    status('available channels',sorted(urls))
    with tempfile.TemporaryDirectory() as directory:
        folders=Path(directory)
        pending={}
        with ThreadPoolExecutor(max_workers=4) as pool:
            for key,url in sorted(urls.items()):
                for t in POINTS:
                    dest=folders/f'{int(key)}-{t}.wav'
                    pending[(key,t)]=(dest,pool.submit(sample,client,url,t,dest))
            recognizer=Transcriber()
            results=[]
            for (key,t),(dest,work) in pending.items():
                if not work.result():
                    results.append(dict(channel=key,second=t,error='unavailable'))
                    continue
                try:
                    transcript,segments=recognizer.transcribe_video(str(dest))
                except Exception as err:
                    results.append(dict(channel=key,second=t,error=type(err).__name__))
                    continue
                results.append(dict(channel=key,second=t,text=transcript))
                status('channel',key,'sample',t,'characters',len(transcript))
        seal(dict(date=row['date'],channels=sorted(urls),samples=results),'audio-check')

if __name__=='__main__':
    with open(os.devnull,'w') as sink,contextlib.redirect_stdout(sink),contextlib.redirect_stderr(sink):
        try:
            main()
        except Exception as error:
            status('Stopped',type(error).__name__)
            raise SystemExit(1) from None
