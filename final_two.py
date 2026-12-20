import refresh
from refresh import *
from frames import extract,options
from src.ai import bucketer
class WithBoard(Run):
    def _summarize(self,sub_id,course_title,transcript,transcript_segments):
        if os.environ['COURSE']=='0':
            for attempt in range(2):
                try:
                    _check_session(self._client)
                    url=next(u for key,u in options(self._client, sub_id) if key=='0')
                    frames=extract(self._client,url)
                    if len(frames)<20 or frames[-1][0]<4500:continue
                    text,mode=bucketer.assemble(transcript,transcript_segments,[])
                    parts=[dict(type='text',text=text)]
                    for t,b in frames:
                        parts.extend([dict(type='text',text='教师板书 %02d:%02d:%02d'%(t//3600,t%3600//60,t%60)),dict(type='image_url',image_url=dict(url='data:image/jpeg;base64,'+b,detail='high'))])
                    body,model=self._summarizer.summarize(course_title,text,parts)
                    self._db.update_summary(sub_id,body,model)
                    return body
                except Exception as e:
                    status('Board capture',type(e).__name__)
                    time.sleep(6)
        return super()._summarize(sub_id,course_title,transcript,transcript_segments)
from main import _check_session
refresh.Run=WithBoard
if __name__=='__main__':
    with open(os.devnull,'w') as sink,contextlib.redirect_stdout(sink),contextlib.redirect_stderr(sink):
        try:go()
        except Exception as e:
            status('Stopped',type(e).__name__)
            sys.exit(1)
