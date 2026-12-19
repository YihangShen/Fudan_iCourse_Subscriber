from angles import *
from main import _check_session
import tempfile,re
from pathlib import Path

def extract(client,url):
    stream,headers=client.get_stream_params(url)
    with tempfile.TemporaryDirectory() as d:
        cmd=[imageio_ffmpeg.get_ffmpeg_exe(),'-nostdin','-hide_banner','-loglevel','info','-nostats','-headers',headers,'-reconnect','1','-reconnect_streamed','1','-reconnect_delay_max','5','-skip_frame','nokey','-threads','2','-i',stream,'-an','-vf',"select='gte(t,65+selected_n*110)',showinfo,scale=min(1920\\,iw):-2",'-fps_mode','vfr','-frames:v','60','-q:v','3',str(Path(d)/'f%04d.jpg')]
        try:
            proc=subprocess.run(cmd,capture_output=True,timeout=1180)
            logs=proc.stderr
        except subprocess.TimeoutExpired as e:
            logs=e.stderr or b''
        times=[int(float(v)) for v in re.findall(r'pts_time:\s*([0-9.]+)',logs.decode(errors='ignore'))]
        frames=[]
        for i,p in enumerate(sorted(Path(d).glob('f*.jpg'))):
            if i>=len(times) or p.stat().st_size<1500:continue
            try:
                frames.append([times[i],thumb(p.read_bytes(),1800)])
            except Exception:continue
        return frames

def gather():
    slots=[int(i) for i in os.environ['SLOTS'].split(',')]
    assert 1<=len(slots)<=4 and set(slots)<=set(TARGET)
    c=ICourseClient(login_with_retry(max_attempts=7))
    items=[r for r in attempt(lambda:roster(c,cid))['lectures'] if r['has_playback']]
    assert hashlib.sha256(','.join(str(r['sub_id']) for r in items).encode()).hexdigest()=='6d03954495511717b2171b4c7b43f2de834ff3458c079cae2a6f2ec875de3f38'
    for k in slots:
        row=items[k-1];sid=str(row['sub_id'])
        best=[]
        for tr in range(3):
            if tr:time.sleep(25*tr)
            attempt(lambda:_check_session(c))
            opts=attempt(lambda:options(c,sid),[])
            if not opts:continue
            url=next((u for key,u in opts if key=='0'),None)
            if not url:continue
            status('start',k,len(opts))
            try:frames=extract(c,url)
            except Exception as e:status('error',type(e).__name__);continue
            if len(frames)>len(best):best=frames
            if len(best)>49 and best[-1][0]>5400:break
        status('done',k,len(best),best[-1][0] if best else -1)
        seal(dict(date=row['date'],kind='教师机位板书截图',frames=best),f'c1-{k:02}')
if __name__=='__main__':
    with open(os.devnull,'w') as sink,contextlib.redirect_stdout(sink),contextlib.redirect_stderr(sink):
        gather()
