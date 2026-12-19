from angles import *
from main import _check_session
import tempfile,re
from pathlib import Path

def extract(client,url):
    stream,headers=client.get_stream_params(url)
    with tempfile.TemporaryDirectory() as d:
        cmd=[imageio_ffmpeg.get_ffmpeg_exe(),'-nostdin','-hide_banner','-loglevel','info','-nostats','-headers',headers,'-reconnect','1','-reconnect_streamed','1','-reconnect_delay_max','5','-skip_frame','nokey','-threads','2','-i',stream,'-an','-vf',"select='gte(t,65+selected_n*110)',showinfo,scale=min(1920\\,iw):-2",'-fps_mode','vfr','-frames:v','60','-q:v','3',str(Path(d)/'f%04d.jpg')]
        proc=subprocess.run(cmd,capture_output=True,timeout=1000)
        times=[int(float(v)) for v in re.findall(r'pts_time:\s*([0-9.]+)',proc.stderr.decode(errors='ignore'))]
        frames=[]
        for i,p in enumerate(sorted(Path(d).glob('f*.jpg'))):
            frames.append([times[i] if i<len(times) else (65+i*110),thumb(p.read_bytes(),1728)])
        return frames

def gather():
    lane=int(os.environ['LANE'])
    time.sleep((lane*30+5-time.time())%60)
    c=ICourseClient(login_with_retry(max_attempts=3))
    items=[r for r in attempt(lambda:roster(c,cid))['lectures'] if r['has_playback']]
    assert hashlib.sha256(','.join(str(r['sub_id']) for r in items).encode()).hexdigest()=='6d03954495511717b2171b4c7b43f2de834ff3458c079cae2a6f2ec875de3f38'
    for k in [2]:
        row=items[k-1];sid=str(row['sub_id'])
        best=[]
        for tr in range(1):
            _check_session(c)
            opts=attempt(lambda:options(c,sid),[])
            if not opts:continue
            if lane>=len(opts):break
            key,url=opts[lane]
            status('start',k,len(opts))
            try:frames=extract(c,url)
            except Exception as e:status('error',type(e).__name__);continue
            if len(frames)>len(best):best=frames
            if len(best)>53:break
        status('done',k,len(best))
        seal(dict(view=lane,date=row['date'],kind='录播抽帧，时间为近似定位点',frames=best),f'cam{lane}')
if __name__=='__main__':
    with open(os.devnull,'w') as sink,contextlib.redirect_stdout(sink),contextlib.redirect_stderr(sink):
        gather()
