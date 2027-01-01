"""Portable editions and private viewing policy. Only verified publications enter the viewer."""
import os,sys,time,json,re,uuid,hashlib,hmac,secrets,sqlite3,shutil,tempfile,subprocess
from contextlib import contextmanager
from pathlib import Path
import xml.etree.ElementTree as ET
import urllib.request,urllib.parse
import playback, preshow
import cinema as cm, media_labels as ml,job_control
from film_tools import require,publish
DATA=cm.HERE/'dashboard-data'
RATINGS=['Unrated','U','PG','12A','12','15','18','R18']
PUBLIC='title year original director genres collection plot language imdb tmdb rating us cut edition model playback automation'.split()
PRIVATE='decision child supervision guests family trailerApproved notes minimum threat violence languageAdvice sexual'.split()
PROFILES=['Genevieve','Family','Guests','Ioannis']
def uid():return str(uuid.uuid4())
@contextmanager
def db(write=False):
    DATA.mkdir(exist_ok=True,parents=True)
    c=sqlite3.connect(DATA/'catalogue.sqlite3',timeout=15)
    try:
        c.execute('create table if not exists records(k text primary key,v text)')
        if write:c.execute('begin immediate')
        yield c
        c.commit()
    finally:c.close()
def read(c,k,default=None):
    row=c.execute('select v from records where k=?',(k,)).fetchone()
    return json.loads(row[0]) if row else default
def put(c,k,v):c.execute('insert or replace into records values(?,?)',(k,json.dumps(v)))
def records(c,prefix):
    return {k[len(prefix):]:json.loads(v) for k,v in c.execute('select k,v from records where k like ?',(prefix+'%',))}
def signature(p):
    s=Path(p).stat()
    return [s.st_size,s.st_mtime_ns]
def valid(e):
    try:return signature(e['path'])==e['sig']
    except OSError:return False
def allowed(e,profile,settings):
    if profile=='Ioannis':return True
    p=e.get('policy',{})
    if profile=='Guests':return p.get('guests') is True
    if profile not in ('Genevieve','Family'):return False
    if p.get('decision')=='Blocked' or p.get('supervision') or p.get('child')=='No':return False
    if int(p.get('minimum') or 0)>int(settings.get('age',6)):return False
    if profile=='Family' and not p.get('family'):return False
    if p.get('decision')=='Approved':return True
    return e.get('rating') in settings.get('automatic',['U']) and e.get('rating') in ('U','PG')
def clean(d):
    x={k:(d[k] if type(d[k])==bool else str(d[k]).strip()[:4000]) for k in PUBLIC+PRIVATE if k in d}
    require(x.get('title') and x.get('rating') in RATINGS,'Enter title and UK classification.')
    require(not x.get('year') or re.fullmatch('[0-9]{4}',x['year']),'Use a four digit year.')
    require(0<=int(x.get('minimum') or 0)<=99,'Invalid age.')
    require(x.get('decision') in ('Review','Approved','Blocked'),'Select parental decision.')
    return x
def moviekey(app,m):
    import projects
    group=projects.group(app,m['id'])
    return 'project-'+group['id'] if group else m['id']
def draft(c,app,m):
    d=read(c,'draft:'+m['id'],{})
    if d.get('_sig')!=signature(m['path']):d={}
    return dict(dict(title=m['title'],rating='Unrated',decision='Review',cut='Theatrical'),**d)
def annotate(app,items):
    with db() as c:
        settings=read(c,'settings',{})
        grouped={}
        for e in records(c,'edition:').values():
            if e.get('mid'):grouped.setdefault(e['mid'],[]).append(e)
        for m in items:
            rows=grouped.get(m['id'],[])
            if rows:
                e=rows[0];d=e.get('policy',{})
                m['classification']=dict(rating=e.get('rating','Unrated'),decision=d.get('decision','Review'),
                    count=len(rows),filters=sorted({str(v) for r in rows for v in (r.get('rating'),r.get('policy',{}).get('decision')) if v}),
                    supervision=any(r.get('policy',{}).get('supervision') for r in rows),friendly=any(allowed(row,'Genevieve',settings) and valid(row) for row in rows))
            else:
                d=draft(c,app,m)
                m['classification']=dict(rating=d['rating'],decision=d['decision'],supervision=d.get('supervision'),friendly=allowed(dict(rating=d['rating'],policy=d),'Genevieve',settings))
    return items
def tmdb(d):
    token=os.environ.get('TMDB_READ_TOKEN')
    require(token,'Set TMDB_READ_TOKEN in your Windows environment and restart the dashboard.')
    def get(path,args):
        req=urllib.request.Request('https://api.themoviedb.org/3/'+path+'?'+urllib.parse.urlencode(args),headers={'Authorization':'Bearer '+token})
        with urllib.request.urlopen(req,timeout=12) as res:return json.load(res)
    if not d.get('tmdb'):
        hits=get('search/movie',dict(query=d['title'],year=d.get('year',''),include_adult='false'))['results']
        return dict(matches=[dict(id=h['id'],title=h['title'],year=h.get('release_date','')[:4]) for h in hits[:12]])
    j=get('movie/'+str(int(d['tmdb'])),dict(append_to_response='credits,release_dates'))
    def ratings(region):
        return sorted({a['certification'] for group in j['release_dates']['results'] if group['iso_3166_1']==region for a in group['release_dates'] if a.get('certification')})
    gb=ratings('GB')
    return dict(title=j['title'],year=j.get('release_date','')[:4],original=j.get('original_title'),plot=j.get('overview'),genres=', '.join(g['name'] for g in j['genres']),director=', '.join(x['name'] for x in j['credits']['crew'] if x['job']=='Director'),language=j.get('original_language'),collection=(j.get('belongs_to_collection') or {}).get('name',''),imdb=j.get('imdb_id'),tmdb=j['id'],us=', '.join(ratings('US')),rating=gb[0] if len(gb)==1 and gb[0] in RATINGS else 'Unrated',suggestions=gb,poster=j.get('poster_path'),fanart=j.get('backdrop_path'))
def slug(s):
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]','-',str(s)).strip(' .')[:100].rstrip(' .')
def meter(stage,total):
    start=time.monotonic();last=None
    def report(done):
        nonlocal last
        now=time.monotonic()
        if last is not None and done<total and now-last<0.75:return
        last=now
        speed=done/max(now-start,0.001)
        cm.tell('LIBRARY_PROGRESS '+json.dumps(dict(stage=stage,bytes=done,total=total,
            overall_percent=min(100,round(100*done/max(1,total),1)),
            speed=f'{done/1e9:.2f} / {total/1e9:.2f} GB · {speed/1e6:.1f} MB/s',
            eta_seconds=round(max(0,total-done)/speed) if speed else None)))
    report(0)
    return report

def blocks(p,stage):
    report=meter(stage,Path(p).stat().st_size)
    with Path(p).open('rb') as f:
        while b:=f.read(4<<20):
            job_control.checkpoint()
            yield b
            report(f.tell())

def remux(cmd,tmp,p):
    import threading
    total=p.stat().st_size
    report=meter('Remux · estimated',total)
    stop=threading.Event()
    def watch():
        while not stop.wait(1):
            try:report(min(tmp.stat().st_size,int(total*0.99)))
            except OSError:pass
    thread=threading.Thread(target=watch,daemon=True);thread.start()
    try:cm.run_cmd(cmd+[tmp])
    finally:stop.set();thread.join()
    report(total)

def digest(p):
    h=hashlib.sha256()
    for b in blocks(p,'SHA-256 verification'):h.update(b)
    return h.hexdigest()
def describe(c,p,extra):
    pj=cm.probe(c,p);v=cm.video_track(pj);mi=ml.supplement(c,p)
    audio=ml.audio(pj,mi)
    require(audio,'A published edition needs audio.')
    tags=v.get('tags',{});mode=tags.get('stereo_mode','')
    stereo=ml.stereo(c,p,pj,mi)
    if stereo=='3D (filename)':stereo=''
    layout=extra.get('layout') or mode or stereo or '2D'
    hdr='DV' if cm.is_dv(pj) else {'smpte2084':'HDR PQ','arib-std-b67':'HLG'}.get(v.get('color_transfer'),'SDR' if v.get('color_transfer') in ('bt709','smpte170m') else 'Colour unknown')
    extra=dict(extra,pixelFormat=v.get('pix_fmt'),transfer=v.get('color_transfer'),matrix=v.get('color_space'),
               range=v.get('color_range'),sampleAspectRatio=v.get('sample_aspect_ratio'),
               displayAspectRatio=v.get('display_aspect_ratio'),fieldOrder=v.get('field_order'),
               chapters=len(pj.get('chapters',[])))
    sub=[dict(index=s.get('index'),title=s.get('tags',{}).get('title',''),forced=bool(s.get('disposition',{}).get('forced')),language=s.get('tags',{}).get('language','und'),codec=s.get('codec_name'),default=s.get('disposition',{}).get('default')) for s in pj['streams'] if s['codec_type']=='subtitle']
    return dict(width=v['width'],height=v['height'],codec=v['codec_name'],fps=str(cm.fps_fraction(v)),layout=layout,signal=mode,colour=hdr,primaries=v.get('color_primaries'),audio=audio,subtitles=sub,duration=float(pj['format']['duration']),**{k:v for k,v in extra.items() if k!='layout'})
def name(e,style):
    t=e['technical'];a=next((x for x in t['audio'] if x['default']),t['audio'][0])
    title=slug(e['title'])[:65]+(' ('+e['year']+')' if e.get('year') else '')
    size={2160:'4K',4320:'8K'}.get(t['height'],str(t['height'])+'p')
    bits=[e.get('cut'),e.get('edition'),size,t['layout'],t['colour'],a['label']]
    if style=='Detailed':bits+=['-'.join(dict.fromkeys(x['language'].upper() for x in t['subtitles'])),'Topaz' if t.get('topaz') else '','UHD detail' if t.get('reference') else '']
    if style=='Short':bits=bits[:2]
    return (title+' '+''.join('['+slug(x)[:35]+']' for x in bits if x)).strip()[:175]
def xml(e):
    root=ET.Element('movie')
    for key,k in [('title','title'),('year','year'),('originaltitle','original'),('plot','plot'),('director','director'),('set','collection')]:
        if e.get(k):ET.SubElement(root,key).text=str(e[k])
    for g in e.get('genres','').split(','):
        if g.strip():ET.SubElement(root,'genre').text=g.strip()
    for k in ['tmdb','imdb','cinema']:
        val=e.get(k) if k!='cinema' else e['movie']
        if val:ET.SubElement(root,'uniqueid',type=k,default='true' if root.find('uniqueid') is None else 'false').text=str(val)
    ET.SubElement(root,'mpaa').text='UK:'+e['rating']
    for tag in [e.get('cut'),e.get('edition'),e['technical']['layout']]:
        if tag:ET.SubElement(root,'tag').text=tag
    ET.SubElement(root,'videoassettitle').text=e.get('edition') or e.get('cut') or e['file']
    return ET.tostring(root,encoding='utf-8',xml_declaration=True)
def embed(c,p,tmp,e):
    fields={'TITLE':e['title'],'CINEMA_MOVIE_ID':e['movie'],'CINEMA_EDITION_ID':e['id'],'CINEMA_BBFC':e['rating'],'CINEMA_METADATA':json.dumps(e,ensure_ascii=False)}
    for k,key in [('year','DATE_RELEASED'),('director','DIRECTOR'),('imdb','IMDB'),('tmdb','TMDB'),('plot','SUMMARY'),('genres','GENRE')]:
        if e.get(k):fields[key]=e[k]
    editor=cm.tool(c,'mkvpropedit',False) or shutil.which('mkvpropedit')
    if not editor and cm.tool(c,'mkvmerge',False):
        candidate=Path(cm.tool(c,'mkvmerge')).with_name('mkvpropedit.exe')
        if candidate.exists():editor=str(candidate)
    if editor and p.suffix.lower()=='.mkv':
        with tmp.open('xb') as f:
            for b in blocks(p,'Copy movie'):f.write(b)
        tags=ET.Element('Tags');tag=ET.SubElement(tags,'Tag');ET.SubElement(tag,'Targets')
        for k,v in fields.items():
            n=ET.SubElement(tag,'Simple');ET.SubElement(n,'Name').text=k;ET.SubElement(n,'String').text=v
        path=tmp.with_suffix('.xml');path.write_bytes(ET.tostring(tags,encoding='utf-8',xml_declaration=True))
        cm.run_cmd([editor,tmp,'--edit','info','--set','title='+e['title'],'--tags','global:'+str(path)])
    else:
        tech=e['technical']
        require(p.suffix.lower()!='.mkv' or (tech['codec'] in ('ffv1','hevc') and tech['colour'] in ('SDR','Colour unknown') and not tech['signal'] and tech['layout']=='2D'),'Install MKVToolNix with mkvpropedit for this MKV.')
        cmd=[cm.tool(c,'ffmpeg'),'-v','error','-i',p,'-map','0','-c','copy']
        for k,v in fields.items():cmd+=['-metadata',k+'='+v]
        remux(cmd,tmp,p)
    cm.tell('LIBRARY_PROGRESS {"stage":"Checking tags and tracks"}')
    check=cm.probe(c,tmp)
    tags={k.upper():v for k,v in check['format'].get('tags',{}).items()}
    require(tags.get('CINEMA_EDITION_ID')==e['id'] and json.loads(tags['CINEMA_METADATA'])==e,'Embedded metadata verification failed.')
    orig=cm.probe(c,p)
    def tracks(j):return [(s['codec_type'],s.get('codec_name'),s.get('width'),s.get('height'),s.get('channels')) for s in j['streams']]
    require(tracks(check)==tracks(orig) and len(check.get('chapters',[]))==len(orig.get('chapters',[])),'Track or chapter change.')
def library(app):return Path(app.root)/'_CinemaLibrary'
def eligible(m):return [o for o in m['outputs'] if o.get('verified') and not any(o.get(k) for k in ('sample','video_only','is_stereo_eye'))]
# A review belongs to this source revision and cut, never just a title or project.
SHARED=[k for k in PUBLIC if k not in ('edition','model','playback','automation')]
def cut_key(d):
    return ' '.join((d.get('cut') or '').casefold().split())

def lineage(m,o,raw):
    """Return the original running time only for known, uncut transformations."""
    if not raw or raw.get('status')!='completed' or raw.get('sample'):return 0
    src=cm.file_descriptor(Path(m['path']))
    kind=raw.get('kind','pipeline')
    if kind=='topaz_post':
        if not raw.get('source') or Path(raw['source']).resolve()!=Path(src['path']):return 0
        try:raw=cm.read_json(Path(raw['source_manifest']))
        except (KeyError,OSError,ValueError):return 0
        if raw.get('status')!='completed' or raw.get('sample'):return 0
        kind=raw.get('kind','pipeline')
    if kind not in ('pipeline','sbs','edition'):return 0
    analysis=raw.get('source_analysis',{})
    if analysis.get('source')!=src:return 0
    plan=raw.get('plan') or {}
    if plan.get('preview') or (raw.get('options') or {}).get('clip') or raw.get('audio_edition'):return 0
    if kind=='edition' and (plan.get('base')!=src or plan.get('source')!=src):return 0
    if any(t.get('donor') or t.get('asset') or t.get('file')!=src for t in plan.get('tracks',[])):return 0
    for info in (raw,plan,raw.get('options') or {}):
        if info.get('cut') and cut_key(info)!=cut_key(o):return 0
        if any(info.get(k) for k in ('donor','trim','clip','edited','joined','content_changed')):return 0
    duration=float(analysis.get('duration') or 0)
    return duration if 0<duration<float('inf') else 0

def bind(spec,defaults,automatic=False):
    fields=spec['data']
    follow=(defaults.get('_inherit') and cut_key(defaults) and cut_key(fields)==cut_key(defaults)
            and spec.get('same') and defaults.get('_sig')==signature(spec['source'])
            and all((fields.get(k) or '')==(defaults.get(k) or '') for k in SHARED+PRIVATE))
    if follow:
        spec['link']=dict(sig=defaults['_sig'],cut=cut_key(defaults))
        spec['defaultsRevision']=revision(defaults)
        spec['reviewedTrailer']=defaults.get('_trailer')
    elif automatic:
        fields.update(decision='Blocked',family=False,guests=False,trailerApproved=False,rating='Unrated')
    return spec

def inherit(e,x):
    updated=dict(e)
    for k in SHARED:
        if x.get(k):updated[k]=x[k]
        else:updated.pop(k,None)
    updated['policy']={k:x[k] for k in PRIVATE if k in x}
    if e.get('trailer'):
        updated['policy']['trailerApproved']=bool(x.get('trailerApproved') and x.get('_trailer')
            and x['_trailer']==e.get('trailer_hash') and trailer(e))
    return updated

def save_defaults(app,m,x,expected=None):
    key='draft:'+m['id']
    src=Path(m['path'])
    trail=src.with_name(src.stem+'-trailer.mp4')
    if x.get('trailerApproved') and trail.is_file() and not trail.is_symlink():
        x['_trailer']=digest(trail)
    x['_inherit']=True
    undo=[];count=0;detached=0
    try:
        with db(True) as con:
            previous=draft(con,app,m)
            require(not expected or expected==revision(previous),'Movie defaults changed. Reopen the editor.')
            require(signature(src)==x['_sig'],'Source changed. Reopen the editor.')
            for eid,old in records(con,'edition:').items():
                if old.get('mid')!=m['id'] or not old.get('link'):continue
                if old['link']!=dict(sig=x['_sig'],cut=cut_key(x)) or not cut_key(x):
                    # Preserve the old cut's own review, but never transfer it to a new cut.
                    old.pop('link');put(con,'edition:'+eid,old);detached+=1
                    continue
                e=inherit(old,x)
                if public_record(e)!=public_record(old):
                    p=checked(old,library(app))
                    for dest,raw in sidecars(p,e).items():
                        require(not dest.is_symlink(),'Unexpected sidecar link.')
                        old_bytes=dest.read_bytes() if dest.exists() else None
                        atomic_bytes(dest,raw)
                        undo.append((dest,old_bytes))
                put(con,'edition:'+eid,e);count+=1
            put(con,key,x)
    except BaseException:
        for dest,raw in reversed(undo):
            if raw is None:dest.unlink(missing_ok=True)
            else:atomic_bytes(dest,raw)
        raise
    return dict(updated=count,detached=detached)

def atomic_bytes(dest,raw):
    with tempfile.NamedTemporaryFile(dir=dest.parent,delete=False) as f:
        tmp=Path(f.name)
        f.write(raw)
    try:os.replace(tmp,dest)
    finally:tmp.unlink(missing_ok=True)

def sidecars(p,e):
    return {p.with_suffix('.nfo'):xml(e),
            p.with_suffix('.playback.json'):json.dumps(preshow.document(e),indent=2).encode(),
            p.with_suffix('.cinema.json'):json.dumps(public_record(e),indent=2).encode()}

def plan(app,m,target):
    o=next((x for x in eligible(m) if x['name']==target),None)
    require(not target or o,'Select a complete verified edition.')
    p=Path(o['path'] if o else m['path'])
    with db(True) as c:
        d=draft(c,app,m);key='movie:'+moviekey(app,m)
        movie=read(c,key) or uid();put(c,key,movie)
        settings=read(c,'settings',{})
    raw=None
    info={'hdrOrigin':'source' if not o else 'unknown'}
    if o:
        job=next(j for j in m['jobs'] if j['id']==o['job_id'])
        info.update(topaz=bool(o['is_topaz']),reference='UHD-detail' in str(job['branch']),branch=job['branch'],source_size=[m['meta'].get('width'),m['meta'].get('height')])
        if job.get('job_file'):
            raw=cm.read_json(Path(job['job_file']))
            recipe=raw.get('plan',{})
            exact=next((x for x in raw.get('outputs',[]) if x.get('path')==str(p)),{})
            swap=exact.get('swap')
            if swap is None:swap=(raw.get('options') or {}).get('swap',(raw.get('recipe') or {}).get('swap'))
            if isinstance(swap,bool) and o.get('stereo'):info['swap']=swap
            if exact.get('hdrOrigin')=='artificial' or raw.get('hdr_experiment') or recipe.get('hdr') or recipe.get('pq'):
                info['hdrOrigin']='artificial'
            elif raw.get('mode')=='passthrough' or raw.get('source_analysis',{}).get('hdr_detected'):
                info['hdrOrigin']='source'
            elif raw.get('kind')=='sbs' and raw.get('source_analysis',{}).get('hdr_detected') is False:
                info['hdrOrigin']='artificial'
            if recipe.get('view')=='stereo' and recipe['size']!='native':
                import editions
                info.update(layout=editions.FORMATS[recipe['form']],swap=recipe.get('swap'))
            info['donor_audio']=any(t.get('donor') and t['kind']=='audio' for t in recipe.get('tracks',[]))
    if o and o.get('stereo') and 'layout' not in info:info['layout']=o['stereo']
    return dict(same=True if not o else lineage(m,d,raw),p=str(p),source=m['path'],sig=signature(p),root=str(library(app)),movie=movie,mid=m['id'],data=d,info=info,style=settings.get('style','Detailed'))
def public_record(e):
    return {k:v for k,v in e.items() if k in PUBLIC or k in (
        'movie','id','version','technical','file','sha256','poster','fanart','trailer','trailer_hash')}

def revision(e):
    return hashlib.sha256(json.dumps(e,sort_keys=True).encode()).hexdigest()

def checked(e,root):
    p=Path(e['path'])
    require(p.resolve().parent.parent==Path(root).resolve() and not p.is_symlink()
            and p.name==e['file'] and p.suffix.lower()=='.mkv' and valid(e),
            'Edition missing or changed. Verify the library before editing.')
    return p

def replace_record(root,old,e,assets=None,media=None,expected=None):
    p=checked(old,root)
    writes=dict(assets or {})
    writes.update(sidecars(p,e))
    tmp=Path(tempfile.mkdtemp(dir=root,prefix='_metadata-'))
    cleanup=True
    try:
        pairs=[]
        for dest,data in writes.items():
            new=tmp/dest.name
            new.write_bytes(data)
            pairs.append((dest,new))
        if media:pairs.append((p,media))
        undo=[]
        try:
            with db(True) as con:
                if expected:
                    latest=read(con,'draft:'+expected[0],{})
                    require(dict(dict(cut='Theatrical'),**latest)==expected[1],'Defaults changed. Reopen the editor.')
                key='edition:'+old['id']
                require(read(con,key)==old,'Edition changed. Reopen the editor.')
                checked(old,root)
                for dest,new in pairs:
                    require(not dest.is_symlink() and (not dest.exists() or dest.is_file()),'Unexpected library entry.')
                    backup=None
                    if dest.exists():
                        backup=tmp/('old-'+dest.name)
                        os.replace(dest,backup)
                    undo.append((dest,backup))
                    os.replace(new,dest)
                if media:e['sig']=signature(p)
                put(con,key,e)
        except BaseException:
            cleanup=False
            for dest,backup in reversed(undo):
                if backup:os.replace(backup,dest)
                else:dest.unlink(missing_ok=True)
            cleanup=True
            raise
    finally:
        if cleanup:shutil.rmtree(tmp,ignore_errors=True)

def update_edition(app,old,d):
    p=checked(old,library(app))
    require(d.get('revision')==revision(old),'Edition changed. Reopen the editor.')
    x=clean({**old,**old.get('policy',{}),**d['fields']})
    e=dict(old)
    e.update({k:x[k] for k in PUBLIC if k in x and (k in old or x[k])})
    e['policy']={k:x[k] for k in PRIVATE if k in x}
    if e.get('trailer') and e['policy'].get('trailerApproved') and not old.get('policy',{}).get('trailerApproved'):
        require(trailer(old) and digest(p.with_name(e['trailer']))==e.get('trailer_hash'),'Trailer changed.')
    if old.get('link') and (any(e.get(k)!=old.get(k) for k in SHARED) or e['policy']!=old.get('policy')):
        e.pop('link')
    if cut_key(old)!=cut_key(e):
        e['policy'].update(decision='Blocked',family=False,guests=False,trailerApproved=False)
        e['rating']='Unrated'
    assets={};warnings=[]
    for key,size in [('poster','w500'),('fanart','w1280')]:
        path=d.get(key)
        if not path or not re.fullmatch('/[a-zA-Z0-9_-]+[.]jpg',path):continue
        try:
            with urllib.request.urlopen('https://image.tmdb.org/t/p/'+size+path,timeout=12) as res:
                raw=res.read(12582913)
            require(len(raw)<=12582912 and raw.startswith(b'\xff\xd8'),'Invalid artwork')
            dest=p.with_name(p.stem+'-'+key+'.jpg')
            assets[dest]=raw;e[key]=dest.name
        except (OSError,ValueError):warnings.append(key)
    if assets or public_record(e)!=public_record(old):
        replace_record(library(app),old,e,assets)
    else:
        with db(True) as con:
            key='edition:'+e['id']
            require(read(con,key)==old,'Edition changed. Reopen the editor.')
            put(con,key,e)
    return dict(warnings=warnings,linked=bool(e.get("link")),review=cut_key(old)!=cut_key(e))

def reembed(c,spec):
    with db() as con:old=read(con,'edition:'+spec['reembed'])
    require(old and revision(old)==spec['revision'],'Edition changed. Queue again.')
    root=Path(spec['root']);p=checked(old,root)
    require(shutil.disk_usage(root).free>p.stat().st_size+32*1024**2,'Insufficient space for temporary copy.')
    require(digest(p)==old['sha256'],'Integrity mismatch. Original retained.')
    with tempfile.TemporaryDirectory(dir=root,prefix='_embedding-') as work:
        tmp=Path(work)/p.name
        tags=public_record(old);tags.pop('sha256')
        embed(c,p,tmp,tags)
        e=dict(old,sha256=digest(tmp))
        job_control.checkpoint()
        replace_record(root,old,e,media=tmp)
    cm.tell('Updated embedded tags and checksum')

def run(spec):
    c=cm.config(cm.HERE/'config.json')
    if 'reembed' in spec:return reembed(c,spec)
    if 'check' in spec:
        require(digest(spec['path'])==spec['check'],'SHA-256 mismatch. Inspect the file.');return
    p=Path(spec['p']);d=spec['data'];require(signature(p)==spec['sig'],'Source changed since selection.')
    cm.tell('Metadata enrichment')
    e={k:d[k] for k in PUBLIC if d.get(k)}
    e.update(movie=spec['movie'],id=uid(),version='1.10.0',technical=describe(c,p,spec['info']))
    link=spec.get('link')
    if link and spec['same'] is not True and not abs(e['technical']['duration']-spec['same'])<=1:
        link=None
        d.update(decision='Blocked',family=False,guests=False,trailerApproved=False)
        e['rating']='Unrated'
        cm.tell('Duration changed. Independent parental review required.')
    root=Path(spec['root']);folder=root/(slug(d['title'])[:70]+(' ('+d['year']+')' if d.get('year') else ''))
    require(folder.resolve().parent==root.resolve() and folder!=root,'Invalid title.')
    folder.mkdir(parents=True,exist_ok=True)
    require(shutil.disk_usage(folder).free>p.stat().st_size+32*1024**2,'Insufficient space for library copy.')
    base=name(e,spec['style'])[:max(20,225-len(str(folder)))]
    for i in range(1,10000):
        stem=base+(f' [v{i}]' if i>1 else '')
        if not any((folder/(stem+suffix)).exists() for suffix in ['.mkv','.nfo','.cinema.json','.playback.json','-poster.jpg','-fanart.jpg','-trailer.mp4']):break
    else:raise ValueError('Too many editions.')
    e['file']=stem+'.mkv'
    with tempfile.TemporaryDirectory(dir=root,prefix='_publishing-') as td:
        tmp=Path(td)/e['file'];embed(c,p,tmp,e)
        cm.tell('SHA-256 integrity check')
        e['sha256']=digest(tmp)
        cm.tell('LIBRARY_PROGRESS {"stage":"Artwork and library files"}')
        # Read final stream indices and dispositions after remuxing.
        e['technical']=describe(c,tmp,dict(spec['info'],layout=e['technical']['layout']))
        files=[]
        for kind in ['poster','fanart']:
            local=Path(spec['source']).with_name(kind+'.jpg')
            path=d.get(kind)
            dest=tmp.with_name(stem+'-'+kind+'.jpg')
            if local.is_file():shutil.copyfile(local,dest)
            elif path and re.fullmatch('/[a-zA-Z0-9_-]+[.]jpg',path):
                try:
                    with urllib.request.urlopen('https://image.tmdb.org/t/p/'+('w500' if kind=='poster' else 'w1280')+path,timeout=12) as res:
                        raw=res.read(12582913)
                        require(len(raw)<=12582912 and raw.startswith(b'\xff\xd8'),'Invalid artwork')
                        dest.write_bytes(raw)
                except (OSError,ValueError) as err:cm.tell('Artwork skipped '+str(err))
            if dest.exists():e[kind]=dest.name;files.append(dest)
        trail=Path(spec['source']).with_name(Path(spec['source']).stem+'-trailer.mp4')
        if trail.is_file() and not trail.is_symlink():
            dest=tmp.with_name(stem+'-trailer.mp4')
            with dest.open('wb') as out:
                for b in blocks(trail,'Copy trailer'):out.write(b)
            files.append(dest);e['trailer']=dest.name;e['trailer_hash']=digest(dest)
        cm.tell('LIBRARY_PROGRESS {"stage":"Finalising library files"}')
        nfo=tmp.with_suffix('.nfo');nfo.write_bytes(xml(e))
        playback_file=tmp.with_suffix('.playback.json')
        cm.write_json(playback_file,preshow.document(e))
        meta=tmp.with_suffix('.cinema.json');cm.write_json(meta,e)
        require(signature(p)==spec['sig'],'Source changed during publication.')
        job_control.checkpoint();cm.tell('Library publication')
        made=[]
        try:
            for f in files+[nfo,tmp,meta,playback_file]:
                dest=folder/f.name;publish(f,dest);made.append(dest)
            e.update(path=str(folder/tmp.name),sig=signature(folder/tmp.name),mid=spec['mid'],policy={k:d[k] for k in PRIVATE if k in d})
            if e.get('trailer'):e['trailer_sig']=signature(folder/e['trailer'])
            with db(True) as con:
                if link:
                    latest=read(con,'draft:'+spec['mid'],{})
                    if signature(spec['source'])==link['sig'] and revision(latest)==spec['defaultsRevision']:
                        e['link']=link
                    else:
                        e['policy'].update(decision='Blocked',family=False,guests=False,trailerApproved=False)
                        cm.tell('Review changed during publication. Copy retained independently and blocked pending review.')
                    if e.get('trailer') and e['trailer_hash']!=spec.get('reviewedTrailer'):e['policy']['trailerApproved']=False
                put(con,'edition:'+e['id'],e)
        except BaseException:
            for f in made:f.unlink(missing_ok=True)
            raise
        cm.tell('Published '+e['path'])
def queue(app,m,spec):
    key=uuid.uuid4().hex[:12]
    path=DATA/'publications'/(key+'.json');cm.write_json(path,spec)
    with app.cv:
        app.queue.append(dict(id=key,source=m['path'],source_id=m['id'],title=m['title']+' · '+('Check integrity' if 'check' in spec else 'Re-embed tags' if 'reembed' in spec else 'Publish edition'),action='publish',options={},created_utc=cm.now(),status='pending',message='Library',log=str(DATA/'logs'/(key+'.log'))))
        app._save_queue();app.cv.notify_all()
    return dict(id=key)
def restore(app):
    count=0
    with db(True) as c:
        for path in library(app).glob('*/*.cinema.json'):
            e=cm.read_json(path);p=path.with_suffix('').with_suffix('.mkv')
            if not p.is_file() or p.is_symlink() or p.name!=e.get('file') or read(c,'edition:'+e['id']):continue
            if not re.fullmatch('[a-f0-9]{64}',e.get('sha256','')):continue
            for k,ext in [('poster','-poster.jpg'),('fanart','-fanart.jpg'),('trailer','-trailer.mp4')]:
                if e.get(k)!=p.stem+ext:e.pop(k,None)
            e.update(path=str(p),sig=signature(p),policy=dict(decision='Blocked'),mid=None)
            put(c,'edition:'+e['id'],e);count+=1
    return dict(count=count)
def admin(app,d):
    a=d['action']
    if a=='lookup':return tmdb(d)
    if a=='restore':return restore(app)
    if a=='export-preshow':
        with db() as c:rows=list(records(c,'edition:').values())
        return preshow.export_all(rows,library(app))
    if a=='playback':
        with db(True) as c:
            if 'routing' in d:
                put(c,'routing',playback.validate(d['routing']))
            return dict(routing=read(c,'routing',{'profile':'legacy'}),profiles=playback.PROFILES,
                        webhook=playback.HOOK.is_file(),player=read(c,'settings',{}).get('player',''))
    if a=='settings':
        with db(True) as c:
            settings=read(c,'settings',{})
            if 'age' in d:
                require(0<=int(d['age'])<=99,'Check age.')
                settings.update(autoPublish=bool(d.get('autoPublish')),age=int(d['age']),automatic=d['automatic'],style=d['style'],player=d.get('player',''),volume=d.get('volume',20))
                put(c,'settings',settings)
                if d.get('pin'):
                    require(re.fullmatch('[0-9]{6,12}',d['pin']),'Use 6 to 12 digits.')
                    salt=secrets.token_hex(16);put(c,'pin',[salt,secure(d['pin'],salt)])
                    sessions.clear()
            return dict(settings=settings,locked=bool(read(c,'pin')),editions=list(records(c,'edition:').values()))
    if a=='policy':
        with db(True) as c:
            k='edition:'+d['id'];e=read(c,k);require(e,'Unknown edition.')
            item=clean({**e,**e.get('policy',{}),**d['fields']})
            e['policy']={k:item[k] for k in PRIVATE if k in item}
            e.pop('link',None)
            if e.get('trailer') and e['policy'].get('trailerApproved'):
                trailer=Path(e['path']).with_name(e['trailer'])
                require(digest(trailer)==e.get('trailer_hash'),'Trailer changed.')
                e['trailer_sig']=signature(trailer)
            put(c,k,e)
            if d.get('preferred'):put(c,'preferred:'+e['movie']+':'+d['device'],e['id'])
        return {}
    m=app.movie(d['mid'])
    if a=='load':
        with db() as c:
            editions=[dict(id=e['id'],file=e['file'],linked=bool(e.get('link')),revision=revision(e),
                      fields={**{k:e[k] for k in PUBLIC if k in e},**e.get('policy',{})})
                      for e in records(c,'edition:').values() if e.get('mid')==m['id']]
            return dict(fields=draft(c,app,m),defaultsRevision=revision(draft(c,app,m)),outputs=[o['name'] for o in eligible(m)],editions=editions)
    if a=='unlink':
        with db(True) as c:
            e=read(c,'edition:'+d['id'])
            require(e and e.get('mid')==m['id'] and revision(e)==d['revision'],'Reopen this edition.')
            e.pop('link',None);put(c,'edition:'+e['id'],e)
        return {}
    if a=='follow':
        with db(True) as c:
            e=read(c,'edition:'+d['id'])
            require(e and e.get('mid')==m['id'] and revision(e)==d['revision'],'Reopen this edition.')
            x=draft(c,app,m)
            require(x.get('_inherit') and revision(x)==d.get('defaultsRevision'),'Save movie defaults first and reopen this edition.')
            require(d.get('confirmed') is True and cut_key(e) and cut_key(e)==cut_key(x),'Confirm the same cut before linking.')
        checked(e,library(app))
        updated=inherit(e,x)
        updated['link']=dict(sig=x['_sig'],cut=cut_key(x))
        replace_record(library(app),e,updated,expected=(m['id'],x))
        return {}
    if a in ('update','reembed'):
        with db() as c:e=read(c,'edition:'+d['id'])
        require(e and e.get('mid')==m['id'],'Select an edition of this movie.')
        if a=='update':return update_edition(app,e,d)
        checked(e,library(app))
        require(d.get('revision')==revision(e),'Reopen the editor.')
        return queue(app,m,dict(reembed=e['id'],revision=revision(e),root=str(library(app))))
    if a=='verify':
        with db() as c:e=read(c,'edition:'+d['id'])
        return queue(app,m,dict(check=e['sha256'],path=e['path']))
    if a in ('save','publish'):
        x=clean(d['fields']);x.update(_sig=signature(m['path']),poster=d.get('poster'),fanart=d.get('fanart'))
        x.setdefault('cut','Theatrical')
        if a=='save':return save_defaults(app,m,x,d.get('defaultsRevision'))
        spec=plan(app,m,d.get('target'))
        defaults=spec['data'];spec['data']=x
        if d.get('inherit'):
            bind(spec,defaults)
            require(spec.get('link'),'Save movie defaults first, or publish with an independent review.')
        return queue(app,m,spec)
    raise ValueError('Unknown action.')
sessions={};fails=[]
def secure(pin,salt):return hashlib.pbkdf2_hmac('sha256',pin.encode(),salt.encode(),400000).hex()
def granted(token):
    with db() as c:return not read(c,'pin') or sessions.get(token,0)>time.monotonic()
def login(pin):
    with db() as c:auth=read(c,'pin')
    if not auth:return dict(token='')
    now=time.monotonic();fails[:]=[t for t in fails if t>now-60]
    require(len(fails)<5,'Wait one minute before trying again.')
    fails.append(now)
    require(hmac.compare_digest(secure(pin,auth[0]),auth[1]),'Incorrect PIN.')
    fails.clear();key=secrets.token_urlsafe(32);sessions[key]=now+3600
    return dict(token=key)
def trailer(e):
    if not e.get('trailer'):return False
    p=Path(e['path']).with_name(e['trailer'])
    return p.is_file() and not p.is_symlink() and signature(p)==e.get('trailer_sig')
def feature(app,c,e,profile,settings):
    def usable(row):
        path=Path(row['path'])
        return (allowed(row,profile,settings) and valid(row) and not path.is_symlink()
                and path.name==row['file'] and path.resolve().parent.parent==library(app).resolve())
    require(usable(e),'Unavailable edition')
    doc=preshow.document(e)
    doc['relativeFile']=Path(e['path']).relative_to(library(app)).as_posix()
    doc['fallbacks']=[]
    if doc['playback']['fallbackProfile'] and e.get('cut'):
        for other in records(c,'edition:').values():
            if (other['movie']!=e['movie'] or other['id']==e['id'] or other.get('cut')!=e['cut']
                    or not usable(other) or abs(other['technical']['duration']-doc['durationSeconds'])>1):
                continue
            candidate=preshow.document(other)
            if candidate['playback']['preferredProfile']==doc['playback']['fallbackProfile']:
                doc['fallbacks'].append(dict(editionId=other['id'],file=other['file']))
    return doc

def viewer(app,d,token):
    profile=d.get('profile','Genevieve')
    require(profile in PROFILES,'Unknown profile.')
    if profile!='Genevieve':
        with db() as c:require(read(c,'pin'),'Set a parent PIN in Studio first.')
        require(granted(token),'Parent PIN required.')
    action=d.get('action','list')
    with db(action not in ('list','preshow')) as c:
        settings=read(c,'settings',{})
        state=read(c,'viewer:'+profile,{})
        rows=[]
        for e in records(c,'edition:').values():
            if not allowed(e,profile,settings) or not valid(e):continue
            if Path(e['path']).resolve().parent.parent!=library(app).resolve():continue
            eid=e['id'];key='preferred:'+e['movie']+':'+d.get('device','Titan')
            cantrail=trailer(e) and (profile=='Ioannis' or e['policy'].get('trailerApproved') is True)
            if action=='list':
                row={k:e.get(k) for k in ['movie','id','title','year','cut','edition','rating','plot','technical','file']}
                row.update(state=state.get(eid,{}),preferred=read(c,key)==eid,trailer=cantrail,poster=bool(e.get('poster')))
                rows.append(row);continue
            if d.get('id')!=eid:continue
            if action=='preshow':
                return feature(app,c,e,profile,settings)
            s=state.setdefault(eid,{})
            if action=='poster':
                path=Path(e['path']).with_name(e['poster'])
                require(not path.is_symlink() and path.stat().st_size<=12582912,'Invalid artwork.')
                return path.read_bytes()
            if action=='favorite':s['favorite']=not s.get('favorite')
            elif action=='bookmark':s['seconds']=max(0,min(int(d['seconds']),int(e['technical']['duration'])))
            elif action in ('play','trailer'):
                clip=action=='trailer';require(not clip or cantrail,'Trailer restricted.')
                routing=read(c,'routing',{'profile':'legacy'})
                path=Path(e['path'])
                if clip:path=path.with_name(e['trailer'])
                args=[]
                if not clip:
                    if s.get('seconds') and d.get('resume'):args+=['/start',str(int(s['seconds'])*1000)]
                    s['played']=cm.now()
                    if not d.get('resume'):s['seconds']=0
                if profile!='Ioannis':args+=['/volume',str(min(100,max(0,int(settings.get('volume',20)))))]
                if routing['profile']=='legacy':
                    player=playback.executable(settings.get('player',''))
                    subprocess.Popen([str(player),str(path),'/play','/fullscreen',*args])
                    message='Sent to the cinema PC.'
                else:
                    message=playback.launch(routing,path,None if clip else e['technical'].get('layout'),args)
            else:raise ValueError('Unknown viewer command.')
            put(c,'viewer:'+profile,state)
            return {'message':message} if action in ('play','trailer') else {}
        require(action=='list','Unavailable in this profile.')
        return dict(editions=rows)
def auto_start(app,task):
    if task['action'] not in ('edition','run','resume','sbs','audio','topaz_finish','greek'):return None
    with db() as c:
        if not read(c,'settings',{}).get('autoPublish'):return None
    return {o['path'] for o in eligible(app.movie(task['source_id']))}
def auto_finish(app,task,previous):
    if previous is None:return
    m=app.movie(task['source_id'])
    for out in eligible(m):
        if out['path'] in previous:continue
        spec=plan(app,m,out['name'])
        bind(spec,spec['data'],automatic=True)
        with app.cv:
            if task.get('cancel_requested'):return
            queue(app,m,spec)
            task['message']+=' Publication queued.'
def childfeed(app):
    rows=[]
    with db() as c:
        for e in records(c,'edition:').values():
            if not valid(e) or not allowed(e,'Genevieve',read(c,'settings',{})):continue
            path=Path(e['path'])
            if path.resolve().parent.parent!=library(app).resolve():continue
            row=dict(id=e['id'],title=e['title'],rating=e['rating'],file=str(path))
            if trailer(e) and e['policy'].get('trailerApproved'):row['trailer']=str(path.with_name(e['trailer']))
            if e.get('poster') and path.with_name(e['poster']).is_file() and not path.with_name(e['poster']).is_symlink():row['poster']=str(path.with_name(e['poster']))
            rows.append(row)
    return rows
def kiosk(handler,route):
    if route=='/family/':return handler.static('children.html','text/html')
    rows=childfeed(handler.app)
    if route=='/family/list':
        return handler.respond([dict(id=x['id'],title=x['title'],**{k:x['id']+'/'+k for k in ('poster','trailer') if k in x}) for x in rows])
    if route=='/family/trailers.m3u':
        content=('#EXTM3U\n'+''.join(x['trailer']+'\n' for x in rows if 'trailer' in x)).encode()
        handler.send_response(200);handler.send_header('Content-Type','audio/x-mpegurl');handler.send_header('Cache-Control','no-store');handler.send_header('Content-Length',str(len(content)));handler.end_headers();handler.wfile.write(content);return
    match=re.fullmatch('/family/([a-f0-9-]{36})/(poster|trailer)',route)
    if not match:return handler.respond({},404)
    eid,kind=match.groups()
    path=next((x[kind] for x in rows if x['id']==eid and kind in x),None)
    if not path:return handler.respond({},404)
    with Path(path).open('rb') as f:
        size=os.fstat(f.fileno()).st_size
        r=re.fullmatch(r'bytes=(\d+)-(\d*)',handler.headers.get('Range',''))
        start=int(r[1]) if r else 0;end=min(size-1,int(r[2])) if r and r[2] else size-1
        if start>end:return handler.respond({},416)
        handler.send_response(206 if r else 200)
        handler.send_header('Content-Type','image/jpeg' if kind=='poster' else 'video/mp4')
        handler.send_header('Cache-Control','no-store');handler.send_header('Accept-Ranges','bytes')
        handler.send_header('X-Content-Type-Options','nosniff')
        if r:handler.send_header('Content-Range',f'bytes {start}-{end}/{size}')
        remaining=end-start+1
        handler.send_header('Content-Length',str(remaining));handler.end_headers();f.seek(start)
        try:
            while remaining:
                b=f.read(min(remaining,1<<18))
                if not b:break
                handler.wfile.write(b);remaining-=len(b)
        except (BrokenPipeError,ConnectionResetError):pass
if __name__=='__main__':run(cm.read_json(Path(sys.argv[1])))
