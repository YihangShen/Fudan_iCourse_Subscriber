from semester import status,seal,roster,login_with_retry,ICourseClient
from src.api.icourse import fetch_ppt_image
from src.ai.ppt_dedup import compute_dhash,match_garbage
from main import _check_session
from PIL import Image
import base64,os,contextlib,time,subprocess,io,sys,json,hashlib
from concurrent.futures import ThreadPoolExecutor
TARGET=[2,3,6,7,8,9,11,12,13,14,16,18,19,23,24,26,27]
cid='38095'
def attempt(fn,default=None):
    for k in range(3):
        try: return fn()
        except Exception as e:
            status('retry',type(e).__name__)
            if k<2: time.sleep(3+k*4)
    return default
def thumb(data,width=288):
    im=Image.open(io.BytesIO(data)).convert('RGB')
    im.thumbnail((width,width))
    b=io.BytesIO()
    im.save(b,'JPEG',quality=78)
    return base64.b64encode(b.getvalue()).decode()
def sample(client,r):
    b=fetch_ppt_image(client,r,max_attempts=1,timeout=10)
    if not b:return ['unavailable',None]
    dh=compute_dhash(b)
    if not dh:return ['decode',None]
    return ['filtered' if match_garbage([dh]) else 'pass',thumb(b)]
def probe(client,k,row):
    sid=str(row['sub_id'])
    info=attempt(lambda:client.get_sub_info(cid,sid),{})
    vs=info.get('video_list') or {}
    meta={'keys':list(info),'streams':[(key,list(v) if isinstance(v,dict) else type(v).__name__) for key,v in vs.items()] if isinstance(vs,dict) else len(vs),'play':list((info.get('playurl') or {}).keys()) if isinstance(info.get('playurl'),dict) else 0}
    pages=attempt(lambda:client.get_ppt_list(cid,sid),[])
    idx=sorted(set(round(i*(len(pages)-1)/8) for i in range(9))) if pages else []
    with ThreadPoolExecutor(3) as ex:
        samples=list(ex.map(lambda i:sample(client,pages[i]),idx))
    meta.update(date=row['date'],count=len(pages),times=[pages[i]['created_sec'] for i in idx],samples=samples)
    seal(meta,f'p{k:02}')
    status('session',k,len(pages),[x[0] for x in samples])
def main():
    c=ICourseClient(login_with_retry(max_attempts=3))
    course=attempt(lambda:roster(c,cid))
    items=[r for r in course['lectures'] if r['has_playback']]
    assert hashlib.sha256(','.join(str(r['sub_id']) for r in items).encode()).hexdigest()=='6d03954495511717b2171b4c7b43f2de834ff3458c079cae2a6f2ec875de3f38'
    for k in TARGET:
        _check_session(c)
        attempt(lambda:probe(c,k,items[k-1]))
if __name__=='__main__':
    with open(os.devnull,'w') as sink,contextlib.redirect_stdout(sink),contextlib.redirect_stderr(sink):
        try: main()
        except Exception as e:
            status('Stopped',type(e).__name__)
            sys.exit(1)
