"""Non-destructive queue actions for a single source or two ordered MKV parts."""
import os, re, sys, tempfile, json
from pathlib import Path
import cinema as cm
import subtitle_manager as sm

def require(test,reason):
    if not test:raise ValueError(reason)

def publish(tmp,out):
    if out.exists():raise FileExistsError(out)
    if os.name=='nt':tmp.rename(out)
    else:os.link(tmp,out);tmp.unlink()

def validate_srt(path):
    count=cm.validate_srt(path)
    text=path.read_text(encoding='utf-8-sig').strip()
    require('\x00' not in text,'Invalid SRT data')
    blocks=re.split(r'\n[ \t]*\n+',text)
    for block in blocks:
        lines=block.strip().splitlines()
        if lines and lines[0].strip().isdigit():lines=lines[1:]
        require(len(lines)>1 and cm.SRT_TIMING.match(lines[0]) and
                not re.search(r':[6-9]\d',lines[0]) and any(x.strip() for x in lines[1:]),
                'Each cue needs a valid timestamp and subtitle text.')
    require(len(blocks)==count,'Separate SRT cues with blank lines.')
    return count

def layout(data):
    fields=('codec_type','codec_name','profile','width','height','pix_fmt','color_transfer',
            'color_primaries','color_space','sample_rate','channels','channel_layout')
    return [(tuple(s.get(k) for k in fields),s.get('tags',{}).get('language','und'))
            for s in data['streams'] if s['codec_type'] in ('audio','video','subtitle')]

def duration(d):
    seconds=float(d['format'].get('duration',0))
    require(seconds>0,'Missing media duration.')
    return seconds

def verify_picture(before,after):
    a,b=map(cm.video_track,(before,after))
    require(cm.fps_fraction(a)==cm.fps_fraction(b),'Frame rate changed.')
    require(cm.is_dv(before)==cm.is_dv(after),'Dolby Vision signalling changed.')

def join(c,src,second,token):
    require(not any(ch in str(p) for p in (src,second) for ch in '\r\n'),'Invalid part filename.')
    require(src.suffix.lower()==second.suffix.lower()=='.mkv' and not src.samefile(second),
            'Choose two different MKV sources.')
    a,b=[cm.inspect(c,x) for x in (src,second)]
    x,y=a['ffprobe'],b['ffprobe']
    require(a['mvc_detected']==b['mvc_detected'],'MVC type differs.')
    require(len(x['streams'])==len(y['streams']),'Track counts differ.')
    require(layout(x)==layout(y),'Track order, languages, codecs, channels or picture formats differ.')
    verify_picture(x,y)
    for s,t in zip(x['streams'],y['streams']):
        if s['codec_type'] in ('video','audio','subtitle'):
            if s['codec_type'] in ('audio','subtitle'):
                left,right=[z.get('tags',{}).get('title','').strip().casefold() for z in (s,t)]
                require(left==right,'Audio or subtitle track names differ. Check the track order.')
            require(s.get('disposition')==t.get('disposition'),'Track flags differ.')
    total=duration(x)+duration(y)
    dest=src.parent/f'{src.stem}__Joined-{token}.mkv'
    with tempfile.TemporaryDirectory(dir=src.parent,prefix='_Join-') as td:
        tmp=Path(td)/'joined.mkv'
        # Prefer Matroska append for chapters, PGS and lossless Blu-ray audio.
        if cm.tool(c,'mkvmerge',False):
            cm.run_cmd([cm.tool(c,'mkvmerge'),'-o',tmp,'--append-mode','file',src,'+',second])
        else:
            require(not any(z['hdr_detected'] or z['mvc_detected'] or z['ffprobe'].get('chapters')
                            or any(s['codec_type'] not in ('audio','video') for s in z['ffprobe']['streams'])
                            for z in (a,b)), 'Install MKVToolNix for this join.')
            listing=Path(td)/'parts.ffconcat'
            listing.write_text('ffconcat version 1.0\n'+''.join("file '"+p.resolve().as_posix().replace("'","'\\''")+"'\n" for p in (src,second)),encoding='utf8')
            cm.run_cmd([cm.tool(c,'ffmpeg'),'-nostdin','-v','error','-f','concat','-safe','0',
                        '-protocol_whitelist','file','-i',listing,'-map','0','-c','copy',tmp])
        z=cm.inspect(c,tmp)
        verify_picture(x,z['ffprobe'])
        require(layout(x)==layout(z['ffprobe']) and a['mvc_detected']==z['mvc_detected'],'Joined track verification failed.')
        require(abs(duration(z['ffprobe'])-total)<1.0,'Combined duration differs from sum of both parts.')
        require(len(z['ffprobe'].get('chapters',[]))>=sum(len(d.get('chapters',[])) for d in (x,y)),
                'Chapter count decreased.')
        publish(tmp,dest)
    print('Joined movie:',dest,flush=True)

def add_subs(c,src,manifest,srt,token,ticket=None):
    default=bool(ticket and ticket.get('default') is True)
    c=dict(c,_greek_default=default)
    if manifest:job=cm.read_json(manifest)
    else:
        info=cm.inspect(c,src)
        require(not info['greek_subtitles_in_source'],'Original already contains Greek subtitles.')
        job=dict(id='source',status='completed',source_analysis=info,greek={'status':'skipped_by_user'},outputs=[{'path':str(src)}])
    if job.get('kind')=='sbs' and not job.get('greek'):
        job['greek']={'status':'skipped_by_user'}
        job['source_analysis'].setdefault('mvc_detected',True)
        job['source_analysis'].setdefault('hdr_detected',False)
    info=job['source_analysis']
    require(info['source']==cm.file_descriptor(src),'Source file changed.')
    require(job['status']=='completed' and not job.get('sample') and
            job.get('greek',{}).get('status')=='skipped_by_user','Select a skipped full-film subtitle stage.')
    count=validate_srt(srt)
    root=src.parent/'_CinemaOutput'
    root.mkdir(exist_ok=True)
    inputs=job['outputs'] if not info['mvc_detected'] else ([o for o in job['outputs'] if o.get('playback')] or [{'path':str(src)}])
    require(inputs,'No completed video to remux.')
    outputs=[]
    with tempfile.TemporaryDirectory(dir=root,prefix='_Greek-') as td:
        pending=[]
        for i,item in enumerate(inputs):
            p=Path(item['path']).resolve()
            require(p==src.resolve() or (p.parent==root.resolve() and p.suffix.lower()=='.mkv'),'Unexpected input location.')
            require(not item.get('bytes') or p.stat().st_size==item['bytes'],'Master size changed.')
            old=cm.probe(c,p)
            if job.get('kind')=='sbs':
                require(not any(t[0][0]=='subtitle' and t[1].lower() in cm.GREEK for t in layout(old)),'This combined file already has Greek subtitles.')
            tmp=Path(td)/f'{i}.mkv'
            if ticket:
                import studio
                studio.stage({'id':token},f'Embed subtitles {i+1}/{len(inputs)}',file=str(tmp),bytes=p.stat().st_size)
            out=root/f'{p.stem}__Greek-{token}.mkv'
            if cm.tool(c,'mkvmerge',False):
                cm.mux_final(c,p,None,srt,tmp,Path(td)/'mux.log')
            else:
                require(not info['mvc_detected'] and not info['hdr_detected'] and not job.get('hdr_experiment'),
                        'Install MKVToolNix for protected video.')
                subs=sm.subtitles(old)
                args=[cm.tool(c,'ffmpeg'),'-v','error','-nostdin','-i',p,'-f','srt','-i',srt,'-map','0','-map','1:s:0','-c','copy']
                if default:
                    for k in range(len(subs)):args+=['-disposition:s:'+str(k),'-default']
                args+=['-metadata:s:s:'+str(len(subs)),'language=gre','-metadata:s:s:'+str(len(subs)),'title=Greek',
                       '-disposition:s:'+str(len(subs)),'default' if default else '0',tmp]
                cm.run_cmd(args)
                sm.verify(c,p,tmp,srt,default)
            if ticket:studio.stage({'id':token},'Verify subtitle remux')
            result=cm.check_output(c,src,tmp,duration=duration(old))
            new=cm.probe(c,tmp)
            verify_picture(old,new)
            tracks=layout(new)
            idx=next((k for k in reversed(range(len(tracks))) if tracks[k][0][:2]==('subtitle','subrip') and tracks[k][1] in cm.GREEK),None)
            require(idx is not None,'Missing Greek subtitle stream.')
            tracks.pop(idx)
            require(tracks==layout(old),'Original stream inventory changed.')
            require(len(new.get('chapters',[]))>=len(old.get('chapters',[])),'Chapter count decreased.')
            if item.get('playback'):
                require(cm.video_track(new).get('tags',{}).get('stereo_mode')==cm.video_track(old).get('tags',{}).get('stereo_mode'),'Stereo layout changed.')
                result.update(playback=True,stereo=item.get('stereo'),swap=item.get('swap'),hdrOrigin=item.get('hdrOrigin'))
            elif info['mvc_detected']:require(cm.inspect(c,tmp)['mvc_detected'],'MVC verification failed.')
            result.update(path=str(out),is_hdr=item.get('is_hdr',info['hdr_detected'] or job.get('hdr_experiment',False)))
            outputs.append(result);pending.append((tmp,out))
        parent=job['id']
        job.update(id='greek-'+token,parent_job=parent,kind='subtitle_remux',mode='Greek remux',
                   created_utc=cm.now(),updated_utc=cm.now(),outputs=outputs,
                   greek={'status':'external','cues':count,'default':default,'embedded':True},warning=None)
        meta=Path(td)/'manifest.json'
        cm.write_json(meta,job)
        pending.append((meta,root/(job['id']+'.manifest.json')))
        made=[]
        try:
            for tmp,out in pending:publish(tmp,out);made.append(out)
        except Exception:
            for out in made:out.unlink(missing_ok=True)
            raise
    sm.cleanup(ticket)
    print('Greek subtitles added:',[x['path'] for x in outputs],flush=True)

if __name__=='__main__':
    c=cm.config(cm.HERE/'config.json')
    action,token,source,*args=sys.argv[1:]
    require(re.fullmatch('[a-f0-9]{12}',token),'Invalid job ID')
    if action=='join':join(c,Path(source),Path(args[0]),token)
    elif action=='greek':
        ticket=json.loads(args[1])
        add_subs(c,Path(source),Path(args[0]) if args[0]!='-' else None,sm.staged(ticket),token,ticket)
    else:raise ValueError('Unknown action')
