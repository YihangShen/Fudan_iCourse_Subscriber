"""Check the recorded screen channel for missed scrolling positions."""
from concurrent.futures import ThreadPoolExecutor
import contextlib
from io import BytesIO
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import zipfile

import imageio_ffmpeg
from PIL import Image, ImageChops, ImageStat

from exam_screens import COURSE, LECTURE
from main import ICourseClient, login_with_retry
from semester import status

def grab(client, url, label, start, duration, folder, rate):
    stream,headers=client.get_stream_params(url)
    template=str(folder/f'{label}-%04d.png')
    cmd=[imageio_ffmpeg.get_ffmpeg_exe(),'-nostdin','-hide_banner','-loglevel','info','-nostats',
         '-headers',headers,'-reconnect','1','-reconnect_streamed','1','-reconnect_delay_max','5',
         '-ss',str(start),'-i',stream,'-t',str(duration),'-map','0:v:0','-an',
         '-vf',f'fps={rate},showinfo','-threads','2',template]
    try:
        result=subprocess.run(cmd,capture_output=True,timeout=150)
        log=result.stderr.decode(errors='replace')
    except subprocess.TimeoutExpired as e:
        log=(e.stderr or b'').decode(errors='replace')
    stamps=[round(float(t)+start,2) for t in re.findall(r'\[Parsed_showinfo_.*?pts_time:\s*([0-9.]+)',log)]
    files=sorted(folder.glob(f'{label}-*.png'))
    chosen={}
    prior=None
    for f,t in zip(files,stamps):
        with Image.open(f) as raw:
            visual=raw.crop((55,140,810,498)).convert('L').resize((330,160))
        if prior is not None and ImageStat.Stat(ImageChops.difference(prior,visual)).mean[0] < 0.6:
            continue
        prior=visual
        chosen[f.name]=t
    status(label,len(files),len(chosen))
    return chosen

def camera_urls(client):
    info=client.get_sub_info(COURSE,LECTURE)
    assert str(info.get('sub_id',LECTURE)) == LECTURE
    video=info.get('video_list') or {}
    playback=info.get('playurl') or {}
    for key in ['4','2','3','0']:
        item=video.get(key) or {}
        regular=item.get('preview_url') if isinstance(item,dict) else None
        regular=regular or playback.get(key)
        if isinstance(regular,str) and regular.startswith(('http://','https://')):
            if '?' not in regular:
                regular=client.sign_video_url(regular)
            yield key, regular

def pack(folder, times):
    Path('sealed').mkdir(exist_ok=True)
    with zipfile.ZipFile('video-frames.zip','w') as archive:
        for name in times:
            archive.write(folder/name,name)
        archive.writestr('times.json',json.dumps(times))
    subprocess.run(['openssl','cms','-encrypt','-binary','-stream','-aes-256-cbc','-in','video-frames.zip',
                    '-outform','DER','-out','sealed/screens.der','scripts/semester-recipient.pem'],check=True)

def main():
    client=ICourseClient(login_with_retry(max_attempts=6))
    urls=dict(camera_urls(client))
    status('Video channel numbers',','.join(urls))
    with tempfile.TemporaryDirectory() as tmp:
        folder=Path(tmp)
        key='4' if '4' in urls else '0'
        url=urls[key]
        windows=[
            ('ax',5325,32,4), ('ay',5619,30,4),
            ('az',5700,37,4), ('aw',5930,28,3),
            ('bx',7450,65,3), ('by',7565,57,3),
        ]
        times={}
        with ThreadPoolExecutor(max_workers=3) as pool:
            for result in pool.map(lambda w:grab(client,url,w[0],w[1],w[2],folder,w[3]),windows):
                times.update(result)
        pack(folder,times)
if __name__=='__main__':
    with open(os.devnull,'w') as sink,contextlib.redirect_stdout(sink),contextlib.redirect_stderr(sink):
        try:
            main()
        except Exception as error:
            status('Stopped',type(error).__name__)
            raise SystemExit(1) from None
