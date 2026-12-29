from pathlib import Path
import tempfile,subprocess,sys,json,shutil,time,os,urllib.request,urllib.error,threading
with tempfile.TemporaryDirectory() as td:
 dest=Path(td)/'app';movies=Path(td)/'movies';movies.mkdir()
 shutil.copytree(Path.cwd(),dest,ignore=shutil.ignore_patterns('dashboard-data','__pycache__','Examples'))
 os.chdir(dest);sys.path.insert(0,str(dest))
 cfg=json.loads(Path('config.json').read_text());cfg['library_root']=str(movies);cfg['encoder']['x265']['preset']='ultrafast'
 Path('config.json').write_text(json.dumps(cfg))
 subprocess.run(['ffmpeg','-loglevel','error','-f','lavfi','-i','testsrc2=s=320x180:d=1:r=24','-f','lavfi','-i','sine=duration=1','-c:v','ffv1','-c:a','flac',str(movies/'Sample.mkv')],check=True)
 (movies/'poster.jpg').write_bytes(b'fakeposter')
 (movies/'Sample-trailer.mp4').write_bytes(b'trailer')
 import dashboard as d
 app=d.Dashboard();server=d.ThreadingHTTPServer(('127.0.0.1',0),d.Handler);server.app=app
 threading.Thread(target=server.serve_forever,daemon=True).start()
 key=''
 def api(url,p=None):
    req=urllib.request.Request('http://127.0.0.1:'+str(server.server_port)+'/api/'+url,json.dumps(p).encode() if p!=None else None,headers={'Content-Type':'application/json','X-Cinema':key})
    try:return json.load(urllib.request.urlopen(req))
    except urllib.error.HTTPError as ex:print(ex.read());raise
 while api('state')['scan']['running']:time.sleep(.1)
 mid=api('movies')['movies'][0]['id']
 f=api('catalogue',dict(action='load',mid=mid))['fields'];f.update(year='2011',rating='PG',decision='Approved',trailerApproved=True,notes='private')
 api('catalogue',dict(action='publish',mid=mid,fields=f))
 for i in range(120):
    q=api('state')['queue']['items']
    if q[-1]['status'] in ['failed','completed']:break
    time.sleep(.15)
 print(q[-1]['status'],q[-1]['message'])
 if q[-1]['status']!='completed':print(Path(q[-1]['log']).read_text()[-500:]);raise Exception()
 ed=api('catalogue',dict(action='load',mid=mid))['editions'][0]
 path=next((movies/'_CinemaLibrary').glob('*/*.mkv'))
 before=path.stat().st_mtime_ns
 assert q[-1]['transfer']['stage']=='Finalising library files'
 assert 'LIBRARY_PROGRESS' in Path(q[-1]['log']).read_text()
 def change(**fields):
    ref=api('catalogue',dict(action='load',mid=mid))['editions'][0]
    api('catalogue',dict(action='update',mid=mid,id=ref['id'],revision=ref['revision'],fields=fields))
 change(supervision=True,plot='')
 assert not api('viewer',{})['editions']
 change(title='Renamed',tmdb='123',supervision=False)
 assert api('viewer',{})['editions'][0]['title']=='Renamed'
 for suffix in ['.nfo','.cinema.json','.playback.json']:
    data=path.with_suffix(suffix).read_text()
    assert 'Renamed' in data and 'private' not in data and 'supervision' not in data
 assert path.stat().st_mtime_ns==before and len(api('state')['queue']['items'])==1
 assert len(list((movies/'_CinemaLibrary').glob('*/*.mkv')))==1
 ref=api('catalogue',dict(action='load',mid=mid))['editions'][0]
 api('catalogue',dict(action='reembed',mid=mid,id=ref['id'],revision=ref['revision']))
 for _ in range(120):
    q=api('state')['queue']['items']
    if q[-1]['status'] in ['failed','completed']:break
    time.sleep(.15)
 assert q[-1]['status']=='completed',Path(q[-1]['log']).read_text()
 assert api('viewer',{})['editions'][0]['id']==ed['id']
 import hashlib
 assert json.loads(path.with_suffix('.playback.json').read_text())['sha256']==hashlib.sha256(path.read_bytes()).hexdigest()
 change(title='Sample')
 api('catalogue',dict(action='settings',pin='123456',style='Standard',automatic=['U'],age=6,autoPublish=True))
 try:api('movies');raise AssertionError()
 except urllib.error.HTTPError as ex:assert ex.code==403
 row=api('viewer',{})['editions'][0]
 assert 'private' not in str(row)
 url='http://127.0.0.1:'+str(server.server_port)+'/family/'
 item=json.load(urllib.request.urlopen(url+'list'))[0]
 assert 'file' not in item and 'notes' not in item
 assert urllib.request.urlopen(url+item['poster']).read()==b'fakeposter'
 assert urllib.request.urlopen(urllib.request.Request(url+item['trailer'],headers={'Range':'bytes=1-3'})).read()==b'rai'
 assert b'Sample' in urllib.request.urlopen(url+'trailers.m3u').read()
 key=api('unlock',dict(pin='123456'))['token']
 api('catalogue',dict(action='policy',id=row['id'],fields=dict(decision='Blocked')))
 assert not api('viewer',{})['editions']
 assert json.load(urllib.request.urlopen(url+'list'))==[]
 try:urllib.request.urlopen(url+item['poster']);raise AssertionError()
 except urllib.error.HTTPError as ex:assert ex.code==404
 api('catalogue',dict(action='save',mid=mid,fields=f))
 inv=api('editions',dict(movie_id=mid,action='inventory'))['tracks']
 api('editions',dict(movie_id=mid,action='queue',tracks=inv,branches=[dict(size='native',form='half',encoder='x265')]))
 for i in range(120):
    q=api('state')['queue']['items']
    if len(q)==4 and q[-1]['status']=='completed':break
    time.sleep(.12)
 print([(x['status'],x['message']) for x in q]);assert len(q)==4 and q[-1]['status']=='completed'
 rows=api('viewer',{})['editions']
 assert len(rows)==1 and rows[0]['id']!=ed['id'],rows
 loaded=api('catalogue',dict(action='load',mid=mid))
 new=next(e for e in loaded['editions'] if e['linked'])
 assert new['fields']['rating']=='PG' and new['fields']['decision']=='Approved'
 linked=next(x for x in (movies/'_CinemaLibrary').glob('*/*.mkv') if x.name==new['file'])
 stamp=linked.stat().st_mtime_ns
 saved=api('catalogue',dict(action='save',mid=mid,fields=dict(f,title='Movie review',supervision=True)))
 assert saved['updated']==1 and not api('viewer',{})['editions']
 assert json.loads(linked.with_suffix('.playback.json').read_text())['title']=='Movie review'
 assert linked.stat().st_mtime_ns==stamp
 api('catalogue',dict(action='save',mid=mid,fields=f))
 assert len(api('viewer',{})['editions'])==1
 api('catalogue',dict(action='policy',id=new['id'],fields=dict(decision='Blocked')))
 assert api('catalogue',dict(action='save',mid=mid,fields=f))['updated']==0
 assert not api('viewer',{})['editions']
 loaded=api('catalogue',dict(action='load',mid=mid))
 same=next(e for e in loaded['editions'] if e['id']==new['id'])
 api('catalogue',dict(action='follow',mid=mid,id=same['id'],confirmed=True,revision=same['revision'],defaultsRevision=loaded['defaultsRevision']))
 assert len(api('viewer',{})['editions'])==1
 print('HTTP PASS')
