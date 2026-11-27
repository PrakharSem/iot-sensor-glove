# Dashboard server for saved recordings (local folder and, optionally, the cloud copy)
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from urllib.request import urlopen
from urllib.parse import unquote
import argparse,csv,io,json,math,os,threading
ROOT=Path(__file__).resolve().parents[1]
FILES=ROOT/'recordings'
LIVE=[]; LOCK=threading.Lock()
CLOUD=os.environ.get('GLOVE_CLOUD_DB')  # Firebase URL, optional
def number(v):
 try:
  n=float(v);return n if math.isfinite(n) else None
 except (ValueError,TypeError):return None
def recordings():return sorted(FILES.glob('*/capacitive.csv'))
def cloud_get(path,timeout=10):
 with urlopen(CLOUD.rstrip('/')+'/glove/'+path+'.json',timeout=timeout) as r:return json.loads(r.read() or b'null')
def cloud_list():
 if not CLOUD:return []
 try:index=cloud_get('index',5) or {}
 except Exception:return []
 return [{'id':'cloud:'+n,'name':'[Cloud] '+n} for n in sorted(index)]
def cloud_rows(name):
 meta=cloud_get('recordings/'+name+'/meta');batches=cloud_get('recordings/'+name+'/batches',60)
 if not meta or not batches:raise KeyError(name)
 items=batches.items() if isinstance(batches,dict) else enumerate(batches)
 lines=[l for _,b in sorted(items,key=lambda kv:int(kv[0])) if b for l in b['rows']]
 return list(csv.DictReader(io.StringIO('\n'.join([meta['header']]+lines))))
def samples(rows):return [{'t':number(r.get('device_elapsed_ms')),'seq':number(r.get('sequence')),'values':[number(r.get(n+'_pf')) for n in ['thumb','index','middle','ring']]} for r in rows]
class Handler(BaseHTTPRequestHandler):
 def send(self,data,status=200,kind='application/json'):
  b=(json.dumps(data,allow_nan=False).encode() if kind=='application/json' else data)
  self.send_response(status);self.send_header('Content-Type',kind);self.send_header('Content-Length',str(len(b)));self.end_headers();self.wfile.write(b)
 def do_GET(self):
  if self.path=='/':return self.send((Path(__file__).parent/'index.html').read_bytes(),kind='text/html; charset=utf-8')
  if self.path=='/api/recordings':return self.send([{'id':i,'name':p.parent.name} for i,p in enumerate(recordings())]+cloud_list())
  if self.path.startswith('/api/recording/cloud:'):
   name=unquote(self.path.split('cloud:',1)[1])
   if not CLOUD or not all(c.isalnum() or c in '_-' for c in name):return self.send({'error':'Not found'},404)
   try:return self.send({'name':'[Cloud] '+name,'samples':samples(cloud_rows(name))})
   except Exception as e:return self.send({'error':'Cloud recording unavailable: '+str(e)},502)
  if self.path.startswith('/api/recording/'):
   try:p=recordings()[int(self.path.split('/')[-1])]
   except (ValueError,IndexError):return self.send({'error':'Not found'},404)
   with p.open() as f:rows=list(csv.DictReader(f))
   return self.send({'name':p.parent.name,'samples':samples(rows)})
  if self.path=='/api/live':
   with LOCK:return self.send({'name':'Live device stream','samples':list(LIVE)})
  self.send({'error':'Not found'},404)
 def do_POST(self):
  if self.path!='/api/live':return self.send({'error':'Not found'},404)
  try:
   size=int(self.headers.get('Content-Length',0))
   if not 0<size<=4096:raise ValueError()
   r=json.loads(self.rfile.read(size));t=number(r.get('device_elapsed_ms'));seq=number(r.get('sequence'));v=[number(r.get(n+'_pf')) for n in ['thumb','index','middle','ring']]
   if t is None or t<0 or seq is None:raise ValueError()
   with LOCK:
    if LIVE and t<LIVE[-1]['t']:LIVE.clear()
    LIVE.append({'t':t,'seq':seq,'values':v});del LIVE[:-12000]
   self.send({'ok':True})
  except (ValueError,TypeError,KeyError):self.send({'error':'Expected timestamp, sequence and four finger values'},400)
if __name__=='__main__':
 ap=argparse.ArgumentParser();ap.add_argument('--cloud',default=CLOUD,help='Firebase Realtime Database URL for cloud recordings');ap.add_argument('--port',type=int,default=8765);a=ap.parse_args();CLOUD=a.cloud
 print(f'Glove dashboard: http://localhost:{a.port}\nLocal-network prototype. Live buffer is memory-only, not a recording.'+('\nCloud recordings: '+CLOUD if CLOUD else ''))
 ThreadingHTTPServer(('0.0.0.0',a.port),Handler).serve_forever()
