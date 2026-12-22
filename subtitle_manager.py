"""Local subtitle preparation. All decoded images live in a private temporary directory."""
from pathlib import Path
import hashlib, os, re, subprocess, tempfile
import cinema as cm

LIMIT=4*1024*1024
STAGING=Path(__file__).resolve().parent/'dashboard-data'/'subtitle-uploads'
TIMING=re.compile(r'(?m)^\s*(\d{2,}):([0-5]\d):([0-5]\d)[,.](\d{3})\s*-->\s*(\d{2,}):([0-5]\d):([0-5]\d)[,.](\d{3})')
def ms(parts):
    h,m,s,f=map(int,parts)
    return ((h*60+m)*60+s)*1000+f

def timings(text):
    if not isinstance(text,str) or len(text.encode('utf8'))>LIMIT or '\x00' in text:
        raise ValueError('Choose a UTF-8 SRT up to 4 MiB.')
    text=text.lstrip('\ufeff').replace('\r','').strip()
    out=[]
    for i,block in enumerate(re.split(r'\n[ \t]*\n+',text),1):
        lines=block.strip().splitlines()
        if lines and lines[0].strip().isdigit():lines=lines[1:]
        match=TIMING.match(lines[0]) if len(lines)>1 else None
        if not match or any('-->' in s for s in lines[1:]):raise ValueError(f'Check SRT formatting at cue {i}.')
        t=match.groups()
        start,end=ms(t[:4]),ms(t[4:])
        if start>=end or (out and start<out[-1][0]):raise ValueError(f'Check timestamps at cue {i}.')
        out.append((start,end))
    return out

def validate(text,english=None,duration=0):
    cues=timings(text)
    if not re.search('[\u0370-\u03ff\u1f00-\u1fff]',text):raise ValueError('The SRT contains no Greek characters.')
    if duration and max(b for a,b in cues)>1000*(duration+1):raise ValueError('Subtitles extend beyond the film. Check the edition and timing.')
    if english is not None:
        source=timings(english)
        if len(cues)!=len(source):raise ValueError(f'Cue count differs. English has {len(source)}, Greek has {len(cues)}.')
        for i,(a,b) in enumerate(zip(cues,source),1):
            if a!=b:raise ValueError(f'Timing mismatch at cue {i}. Keep the original start and end times.')
    return {'cues':len(cues),'matched':english is not None}

def tracks(c,src):
    items=[]
    for st in cm.probe(c,src)['streams']:
        if st['codec_type']!='subtitle':continue
        tags=st.get('tags',{});lang=tags.get('language','und')
        codec=st.get('codec_name','unknown')
        forced=bool(st.get('disposition',{}).get('forced'))
        items.append(dict(index=st['index'],codec=codec,lang=lang,title=tags.get('title',''),
                          forced=forced,english=lang.lower().split('-')[0] in ('eng','en'),
                          supported=codec in ('subrip','ass','ssa','webvtt','mov_text','hdmv_pgs_subtitle')))
    return sorted(items,key=lambda t:(not t['supported'],not t['english'],t['forced'],t['index']))

def stamp(value):
    s,f=divmod(value,1000);m,s=divmod(s,60);h,m=divmod(m,60)
    return f'{h:02}:{m:02}:{s:02},{f:03}'

def recognize(c,sup,folder,duration,progress,lang="eng"):
    tess=cm.tool(c,'tesseract',False)
    if not tess:raise ValueError('Install Tesseract with English language data and set its executable in Configuration.')
    # Decode only subtitle events. showinfo captures their true presentation
    # times before sequential numbering eliminates duplicate image timestamps.
    log=folder/'frames.log'
    with log.open('wb') as f:
        proc=subprocess.run([cm.tool(c,'ffmpeg'),'-hide_banner','-nostdin','-nostats','-copyts','-i',str(sup),
            '-filter_complex','[0:s]format=gray,settb=1/1000,showinfo,negate,setpts=N*1000[out]',
            '-map','[out]','-fps_mode','passthrough','-threads:v','1',str(folder/'frame-%06d.png')],stderr=f)
    if proc.returncode:raise ValueError('PGS decoding failed. '+log.read_text(errors='replace')[-350:])
    events={}
    with log.open(errors='replace') as f:
        for line in f:
            match=re.search(r'\bn:\s*(\d+)\s+pts:\s*(-?\d+).*?\bchecksum:([0-9A-Fa-f]+)',line)
            if not match:continue
            i,t,digest=match.groups()
            t=max(0,int(t))
            if t>round(duration*1000)+1000:continue
            events[t]=(int(i)+1,digest)
    spans=[];last=None
    for t,(i,digest) in sorted(events.items()):
        if digest==last:continue
        if spans and spans[-1][1] is None:spans[-1][1]=t
        if int(digest,16):spans.append([t,None,i])
        last=digest
    if not spans:raise ValueError('No readable PGS display events. Check the selected track.')
    results=[];uncertain=0
    import job_control
    for n,(a,b,i) in enumerate(spans,1):
        job_control.checkpoint()
        if b is None:b=min(a+4000,round(duration*1000));uncertain+=1
        if b<=a:continue
        if n==1 or n%10==0 or n==len(spans):progress(f'OCR · {n} of {len(spans)}')
        frame=folder/f'frame-{i:06d}.png'
        result=subprocess.run([tess,str(frame),'stdout','-l',lang,'--psm','6'],capture_output=True,timeout=90,
                              env={**os.environ,'OMP_THREAD_LIMIT':'1'})
        if result.returncode:raise ValueError('Subtitle OCR failed. '+result.stderr.decode('utf8','replace')[-320:])
        txt='\n'.join(x.strip() for x in result.stdout.decode('utf8','replace').splitlines() if x.strip())
        if not txt:txt='[OCR REVIEW]';uncertain+=1
        results.append(f'{len(results)+1}\n{stamp(a)} --> {stamp(b)}\n{txt}\n')
    return '\n'.join(results),uncertain

def extract(c,src,index,progress=lambda msg:None,lang="eng"):
    track=next((x for x in tracks(c,src) if x['index']==index and x['supported']),None)
    if not track:raise ValueError('Choose a supported subtitle stream.')
    pgs=track['codec']=='hdmv_pgs_subtitle'
    with tempfile.TemporaryDirectory(prefix='cinema-subs-') as td:
        folder=Path(td);out=folder/('source.sup' if pgs else 'source.srt')
        progress('Extracting selected track')
        cmd=[cm.tool(c,'ffmpeg'),'-nostdin','-v','error','-i',src,'-map',f'0:{index}','-c:s','copy' if pgs else 'srt',out]
        cm.run_cmd(cmd,capture=True)
        if pgs:
            progress('Decoding PGS images')
            text,review=recognize(c,out,folder,float(cm.probe(c,src)['format']['duration']),progress,lang)
        else:text,review=out.read_text(encoding='utf-8-sig'),0
        count=len(timings(text))
        return dict(text=text,cues=count,ocr=pgs,review=review)

def stage(text,token,default=False,cleanup=True):
    STAGING.mkdir(exist_ok=True,parents=True)
    raw=text.encode('utf8')
    path=STAGING/(token+'.srt')
    with path.open('xb') as f:f.write(raw)
    return dict(token=token,digest=hashlib.sha256(raw).hexdigest(),default=default,cleanup=cleanup)

def staged(ticket):
    token=ticket['token']
    if not re.fullmatch('[a-f0-9]{12}',token):raise ValueError('Invalid upload ID')
    path=STAGING/(token+'.srt')
    if path.is_symlink() or hashlib.sha256(path.read_bytes()).hexdigest()!=ticket['digest']:
        raise ValueError('Staged SRT has changed. Check the upload.')
    return path

def cleanup(ticket):
    if ticket and ticket.get('cleanup') is True:
        try:staged(ticket).unlink()
        except (ValueError,OSError) as exc:cm.tell(f'[WARNING] Staged SRT retained or unavailable: {exc}')

def subtitles(data):
    return [s for s in data['streams'] if s['codec_type']=='subtitle']

def verify(c,src,dest,srt,default):
    old=subtitles(cm.probe(c,src));new=subtitles(cm.probe(c,dest))
    flags=lambda items:[bool(s.get('disposition',{}).get('default')) for s in items]
    wanted=([False]*len(old) if default else flags(old))+[default]
    if len(new)!=len(old)+1 or flags(new)!=wanted or new[-1].get('codec_name')!='subrip' or new[-1].get('tags',{}).get('language','').lower() not in cm.GREEK:
        raise ValueError('Greek stream or subtitle default flags did not verify. Upload retained.')
    actual=cm.run_cmd([cm.tool(c,'ffmpeg'),'-v','error','-nostdin','-i',dest,'-map',f'0:{new[-1]["index"]}','-c:s','copy','-f','srt','-'],capture=True)
    original=srt.read_text(encoding='utf-8-sig')
    a,b=timings(original),timings(actual)
    def dialogue(text):
        return [s.strip() for s in text.replace('\r','').splitlines() if s.strip() and not s.strip().isdigit() and '-->' not in s]
    if dialogue(original)!=dialogue(actual):
        raise ValueError('Embedded text does not match the upload. Upload retained.')
    if len(a)!=len(b) or any(max(abs(x-u),abs(y-v))>2 for (x,y),(u,v) in zip(a,b)) or not re.search('[\u0370-\u03ff\u1f00-\u1fff]',actual):
        raise ValueError('Embedded cue verification failed. Upload retained.')
