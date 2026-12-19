from angles import *
from main import _check_session
import re
def take(c,url,t):
    stream,headers=c.get_stream_params(url)
    cmd=[imageio_ffmpeg.get_ffmpeg_exe(),'-v','warning','-nostdin','-headers',headers,'-reconnect','1','-reconnect_streamed','1','-reconnect_delay_max','5','-ss',str(t),'-i',stream,'-an','-frames:v','1','-vf','scale=960:-2','-q:v','3','-f','image2pipe','-vcodec','mjpeg','pipe:1']
    proc=subprocess.run(cmd,capture_output=True,timeout=75)
    if not proc.stdout:
        err=proc.stderr.decode(errors='ignore')
        status('video error',proc.returncode,[x for x in ['403','400','404','500','Invalid data','partial file','timed out','401','503','Connection','End of file','Invalid argument','failed to resolve','Protocol not found','Error opening input'] if x.lower() in err.lower()])
        return None
    return thumb(proc.stdout,960)
def test():
    c=ICourseClient(login_with_retry(max_attempts=3))
    items=[r for r in attempt(lambda:roster(c,cid))['lectures'] if r['has_playback']]
    for k in [2,8]:
        samples=[]
        for idx in [0,1]:
            _check_session(c)
            sid=str(items[k-1]['sub_id'])
            opts=attempt(lambda:options(c,sid),[])
            if idx>=len(opts):continue
            key,url=opts[idx]
            try:pic=take(c,url,1140)
            except Exception as e:pic=None;status('error',type(e).__name__)
            samples.append([key,pic])
            status(k,idx,bool(pic),c.check_alive())
        seal(dict(count=len(samples),samples=samples),f't{k:02}')
        if any(x[1] for x in samples):break
if __name__=='__main__':
    with open(os.devnull,'w') as sink,contextlib.redirect_stdout(sink),contextlib.redirect_stderr(sink):test()
