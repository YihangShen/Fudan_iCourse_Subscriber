from visual import *
import imageio_ffmpeg
def shot(c,url,seconds,width=480):
    stream,headers=c.get_stream_params(url)
    proc=subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(),'-v','error','-nostdin','-headers',headers,'-ss',str(seconds),'-i',stream,'-an','-frames:v','1','-vf','scale='+str(width)+':-2','-q:v','3','-f','image2pipe','-vcodec','mjpeg','pipe:1'],capture_output=True,timeout=55)
    return thumb(proc.stdout,width)
def options(client,sid):
    data=client.get_sub_info(cid,sid)
    v=data.get('video_list') or {}
    seen=set()
    results=[]
    if isinstance(v,dict):
        for key,info in v.items():
            if not isinstance(info,dict):continue
            source=info.get('preview_url')
            if source and source.endswith('.mp4') and source not in seen:
                results.append((str(key),client.sign_video_url(source)))
                seen.add(source)
    if not results:
        default=client.get_video_url(cid,sid)
        if default: results.append(('standard',default))
    return results
def angles():
    c=ICourseClient(login_with_retry(max_attempts=3))
    items=[r for r in attempt(lambda:roster(c,cid))['lectures'] if r['has_playback']]
    for k in [2,8,16,13,26]:
        sid=str(items[k-1]['sub_id'])
        opts=attempt(lambda:options(c,sid),[])
        samples=[]
        for key,url in opts[:4]:
            t=time.time()
            try:pic=shot(c,url,2120,640)
            except Exception as e:pic=None;status('err',type(e).__name__)
            samples.append([key,pic])
            status(k,len(samples),bool(pic),round(time.time()-t,1))
        seal(dict(count=len(opts),samples=samples),f'a{k:02}')
if __name__=='__main__':
    with open(os.devnull,'w') as sink,contextlib.redirect_stdout(sink),contextlib.redirect_stderr(sink):
        angles()
