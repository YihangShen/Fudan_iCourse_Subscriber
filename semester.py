import os, sys, io, json, base64, subprocess, contextlib, hashlib
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
from openai import OpenAI
from src.runtime import config
from main import ICourseClient, login_with_retry

def seal(data,name):
    path=Path('sealed')
    path.mkdir(exist_ok=True)
    subprocess.run(['openssl','cms','-encrypt','-binary','-aes-256-cbc','-outform','DER','-out',str(path/(name+'.der')),'scripts/semester-recipient.pem'], input=json.dumps(data,ensure_ascii=False).encode(),check=True)

def status(*args):
    print(*args,file=sys.__stdout__,flush=True)

def check():
    img=Image.new('RGB',(450,140),'white')
    ImageDraw.Draw(img).text((30,16),'824631',fill='black',font=ImageFont.load_default(size=94))
    buf=io.BytesIO()
    img.save(buf,'PNG')
    uri='data:image/png;base64,'+base64.b64encode(buf.getvalue()).decode()
    for p in config.resolve_model_providers():
        try:
            client=OpenAI(api_key=p['api_key'],base_url=p['base_url'],timeout=45,max_retries=0)
            r=client.chat.completions.create(model=p['models'][0],messages=[{'role':'user','content':[{'type':'text','text':'Read the six digits in this picture. Output digits only.'},{'type':'image_url','image_url':{'url':uri,'detail':'high'}}]}],extra_body={'thinking':{'type':'disabled'}},max_tokens=64)
            status(p['name'],'vision', 'pass' if '824631' in (r.choices[0].message.content or '') else 'mismatch')
        except Exception as e:
            status(p['name'],type(e).__name__,getattr(e,'status_code',None),str(getattr(e,'code',''))[:40])

def roster(client, cid):
    course=client.get_course_detail(cid)
    lectures={}
    for item in course['lectures']:
        if not '2026-09-01' <= (item.get('date') or '')[:10] <= '2026-12-19': continue
        k=item['sub_title'] or str(item['sub_id'])
        if k not in lectures or (not lectures[k]['has_playback'] and item['has_playback']):
            lectures[k]=item
    course['lectures']=sorted(lectures.values(),key=lambda x:(x['date'],int(x['sub_id'])))
    course['id']=cid
    return course

def catalog():
    check()
    client=ICourseClient(login_with_retry(max_attempts=3))
    courses=[]
    for n,cid in enumerate(TARGETS):
        c=roster(client,cid)
        status('Course',n+1,'sessions',len(c['lectures']),'replay',sum(x['has_playback'] for x in c['lectures']))
        courses.append(c)
    seal(courses,'catalog')

TARGETS='38095 37757 37535 38916'.split()

if __name__=='__main__':
    with open(os.devnull,'w') as sink, contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
        try: catalog()
        except Exception as e:
            status('Failed',type(e).__name__)
            sys.exit(1)
