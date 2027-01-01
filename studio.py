"""Edition plans. Each task has immutable input descriptors and one published MKV."""
from pathlib import Path
import sys, hashlib, re, tempfile, time, json, uuid, shutil
import cinema as cm, editions as ed, subtitle_manager as sm, job_control
from film_tools import require,publish,duration,verify_picture
DATA=cm.HERE/'dashboard-data'/'plans'
def digest(obj):
    return hashlib.sha256(json.dumps(obj,sort_keys=True).encode()).hexdigest()[:20]
def checked(desc):
    path=Path(desc['path'])
    require(cm.file_descriptor(path)==desc,'Input changed. Rescan and review '+path.name)
    return path
def streams(pj,kind):
    return [t for t in pj['streams'] if t['codec_type']==kind]
def inventory(c,path):
    pj=cm.probe(c,path)
    rows=[]
    for kind in ('audio','subtitle'):
        for index,t in enumerate(streams(pj,kind)):
            tags=t.get('tags',{});flags=t.get('disposition',{})
            rows.append(dict(kind=kind,index=index,codec=t['codec_name'],title=tags.get('title',''),
                lang=tags.get('language','und'),default=bool(flags.get('default')),forced=bool(flags.get('forced'))))
    return rows
def language(code):
    code=code.lower().strip()
    code={'el':'ell','gre':'ell','en':'eng','fr':'fra','de':'deu','it':'ita','es':'spa','pt':'por','ja':'jpn'}.get(code,code)
    require(re.fullmatch('[a-z]{3}',code),'Use a three-letter ISO language code, e.g. ell, eng or fra.')
    return code
def save_sub(movie,text,reference=None):
    text=text.lstrip('\ufeff').replace('\r','').strip()+'\n'
    cues=sm.timings(text)
    require(cues and any(s.strip() for s in text.splitlines()),'Empty subtitles.')
    for block in re.split(r'\n[ \t]*\n+',text.strip()):
        require(block.strip().splitlines()[-1].strip() and '-->' not in block.splitlines()[-1],'A subtitle has no dialogue.')
    if reference:require(cues==sm.timings(reference),'Reference and translation timestamps must match.')
    length=movie['meta'].get('duration_seconds')
    if length:require(max(b for a,b in cues)<=length*1000+1000,'Subtitles extend beyond the movie.')
    folder=DATA/'assets'/digest(movie['path'])
    folder.mkdir(exist_ok=True,parents=True)
    key=hashlib.sha256(text.encode()).hexdigest()
    p=folder/(key+'.srt')
    if not p.exists():p.write_text(text,encoding='utf8')
    return dict(asset=key,cues=len(cues))
def target(movie,key):
    if not key:return Path(movie['path'])
    p=next((Path(o['path']) for o in movie['outputs'] if o['name']==key and o['verified'] and not o.get('sample') and not o.get('is_stereo_eye') and not o.get('video_only')),None)
    require(p and p.resolve().parent==(Path(movie['path']).parent/'_CinemaOutput').resolve(),'Choose a verified full playback MKV.')
    return p
def check_colour(v,expected):
    pq=v.get('color_transfer')=='smpte2084'
    if pq or expected or v.get('color_space')=='bt2020nc' or v.get('color_primaries')=='bt2020' or v.get('color_transfer')=='arib-std-b67':
        require(pq and v.get('color_primaries')=='bt2020' and v.get('color_space')=='bt2020nc','Eye HDR metadata is missing or inconsistent. Check PQ / BT.2020 signalling before assembly.')
    return pq

def plan(app,data):
    movie=app.movie(data['movie_id']);src=Path(movie['path'])
    base=target(movie,data.get('base'))
    c=cm.config(app.cfg_path)
    rows=[];used=set()
    items=data['tracks']
    require(isinstance(items,list) and len(items)<=200,'Too many tracks.')
    sources={str(base):inventory(c,base)}
    for t in items:
        kind=t['kind'];require(kind in ('audio','subtitle'),'Invalid track type')
        default=t.get('default') is True
        if default:require(kind not in used,'Choose one default per track type.');used.add(kind)
        row=dict(kind=kind,title=str(t.get('title',''))[:180],lang=language(t['lang']),default=default,forced=t.get('forced') is True)
        require('\x00' not in row['title'],'Invalid title')
        if t.get('asset'):
            key=t['asset']
            require(kind=='subtitle' and re.fullmatch('[0-9a-f]{64}',key),'Invalid subtitle asset.')
            p=DATA/'assets'/digest(movie['path'])/(key+'.srt')
            require(hashlib.sha256(p.read_text(encoding='utf8').encode()).hexdigest()==key,'Changed SRT.')
            row.update(asset=key,file=cm.file_descriptor(p),index=0,codec='subrip',stereo=t.get('stereo') is True)
        else:
            p=base
            if t.get('donor'):
                require(data.get('same_cut') is True,'Confirm that both releases use the same cut.')
                p=Path(app.movie(t['donor'])['path'])
                require(p!=base,'Pick a different donor.')
                offset=int(t.get('offset',0));require(abs(offset)<=2000,'Maximum offset is 2000 ms.')
                row.update(donor=True,offset=offset,auto_sync=t.get('auto_sync') is True,anchor=int(t.get('anchor',0)),guide=int(t.get('guide',t['index'] if kind=='audio' else 0)))
            if str(p) not in sources:sources[str(p)]=inventory(c,p)
            orig=next((r for r in sources[str(p)] if r['kind']==kind and r['index']==t['index']),None)
            require(orig,'Track selection changed. Reopen the planner.')
            row.update(index=orig['index'],codec=orig['codec'],file=cm.file_descriptor(p))
        rows.append(row)
    require(any(r['kind']=='audio' for r in rows) or not any(t['kind']=='audio' for t in sources[str(base)]),'Select at least one audio track.')
    common=dict(source=cm.file_descriptor(src),base=cm.file_descriptor(base),tracks=rows)
    jobs=[];seen=set()
    require(0<len(data['branches'])<=32,'Select between 1 and 32 editions.')
    for idx,b in enumerate(data['branches']):
        size=b['size'];form=b['form'];enc=b['encoder'];hdr=b.get('hdr') is True;ai=b.get('ai') is True
        require(size in ('native','1080p','4k','8k') and enc in ('nvenc','x265') and form in ed.FORMATS,'Unknown branch settings.')
        require(not data.get('base') or size=='native','Existing movies support remux only.')
        require(size!='native' or not (ai or hdr or b.get('pair')),'Original resolution uses stream copy.')
        require(not (movie.get('source_hdr') or movie.get('is_dv')) or size=='native','Only remux protected HDR and Dolby Vision sources.')
        profile=b.get('profile','conservative');require(profile in cm.HDR_PEAKS,'Unknown HDR profile.')
        o=dict(**common,size=size,form=form,encoder=enc,hdr=hdr,ai=ai,profile=profile,swap=b.get('swap') is True)
        o['tracks']=[r for r,t in zip(rows,items) if idx not in t.get('exclude',[])]
        require(any(r['kind']=='audio' for r in o['tracks']) or not any(t['kind']=='audio' for t in sources[str(base)]),'Each branch needs a soundtrack.')
        if b.get('pair'):
            j=next((j for j in movie['jobs'] if j['id']==b['pair'] and j['has_pair'] and not j['sample'] and j['status']=='completed'),None)
            require(j and not ai,'Choose a completed pair without another Topaz pass.')
            pair=ed.eyes(j)
            require(all(p.resolve().parent==(src.parent/'_CinemaOutput').resolve() for p in pair),'Invalid pair.')
            original=cm.read_json(Path(j['job_file']))
            if original.get('source_manifest'):original=cm.read_json(Path(original['source_manifest']))
            require(original['source_analysis']['source']==common['source'],'Pair belongs to a different source revision.')
            for p in pair:
                recorded=next(t for t in j['outputs'] if Path(t['path'])==p)
                require(not recorded.get('bytes') or recorded['bytes']==p.stat().st_size,'Retained eye size changed. Check the original render.')
            o['pair']=[cm.file_descriptor(p) for p in pair]
            v=cm.video_track(cm.probe(c,pair[0]))
            require((v['width'],v['height'])==cm.SIZES[size],'Match the selected eye resolution.')
            expected=j.get('hdr_experiment') and not j.get('sdr_eyes')
            o['pq']=check_colour(v,expected)
            require(check_colour(cm.video_track(cm.probe(c,pair[1])),expected)==o['pq'],'The eye colour profiles do not match.')
            require(not (o['pq'] and hdr),'These eyes are already HDR. Disable expansion.')
        if size!='native' and not o.get('pair') and movie['meta'].get('stereo') in ('SBS 3D','Top/bottom 3D'):
            raise ValueError('Packed sources support track remux. Select an MVC source or retained eyes to render a 3D branch.')
        if size!='native' and (o.get('pair') or movie['meta'].get('stereo')):
            ed.geometry(*cm.SIZES['4k' if size=='8k' and form.startswith('full') else size],form)

        stereo=bool(o.get('pair') or movie.get('source_3d'))
        o['view']=b.get('view') or ('stereo' if stereo else 'flat')
        require(o['view'] in (('stereo','left','right') if stereo and size!='native' else (('stereo',) if stereo else ('flat',))),'Unsupported 2D/3D picture selection.')
        if b.get('reference'):
            require(stereo and size=='4k' and o['view']=='stereo' and not o.get('pq') and data.get('same_cut') is True,'Reference processing needs 4K SDR eyes and matching cuts.')
            path=Path(app.movie(b['reference'])['path'])
            require(path!=src,'Choose a separate UHD reference.')
            o.update(reference=cm.file_descriptor(path),reference_ms=int(b.get('reference_ms',0)),preview=b.get('preview') is True,preview_start=float(b.get('preview_start',0)))
            require(abs(o['reference_ms'])<=2000 and 0<=o['preview_start']<=86400,'Check reference offset or sample time.')
            if o['preview']:
                require(o.get('pair') and not ai,'Preview uses an existing 4K SDR pair. Select it under Picture input.')
                o['tracks']=[] 
        require(digest(o) not in seen,'Duplicate branch.');seen.add(digest(o))
        ident=uuid.uuid4().hex[:12]
        label='Remux' if size=='native' else size.upper()+(' Topaz' if ai else '')+(' HDR' if hdr or o.get('pq') else ' SDR')
        if size!='native' and not o.get('pair') and movie['meta'].get('stereo') in ('SBS 3D','Top/bottom 3D'):
            raise ValueError('Packed sources support track remux. Select an MVC source or retained eyes to render a 3D branch.')
        original_output=next((x for x in movie.get('outputs',[]) if x.get('name')==data.get('base')),None) if data.get('base') else None
        if original_output and original_output.get('stereo'):
            o['preserve_layout']=original_output['stereo']
            o['preserve_swap']=original_output.get('swap')
            o['preserve_origin']=original_output.get('hdrOrigin')
            label+=' 3D '+str(o['preserve_layout'])
        elif o['view']=='stereo':
            label+=' 3D'
            if size!='native':label+=' '+ed.FORMATS[form]
        else:label+=' 2D'+(' '+o['view'] if stereo else '')
        if size=='8k' and (form.startswith('full') or form in ed.lab.RATES):label=label.replace('8K','8K-input-4K-per-eye')
        if o.get('reference'):label+=' UHD-detail'+(' preview' if o['preview'] else '')
        o.update(label=label,id=ident,expect_stereo=bool(movie.get('source_3d')))
        jobs.append(o)
    return movie,jobs

def ass(path,dest,mode,w,h):
    # At zero disparity, duplicate the subtitle at the same local coordinates in each view.
    s=path.read_text(encoding='utf8')
    tb=mode=='top_bottom'
    ew,eh=(w,h//2) if tb else (w//2,h)
    head=f"""[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}
ScaledBorderAndShadow: yes
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Stereo,Arial,{round(eh*.045)},&H00EFEFEF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,{round(100*ew/eh*9/16)},100,0,0,1,{max(1,round(eh/480))},0,2,0,0,0,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    def stamp(ms):
        n=ms//10
        return f'{n//360000}:{n//6000%60:02}:{n//100%60:02}.{n%100:02}'
    with dest.open('w',encoding='utf8') as f:
        f.write(head)
        for block,(a,b) in zip(re.split(r'\n[ \t]*\n+',s.strip()),sm.timings(s)):
            text=block.split('-->',1)[1].split('\n',1)[1]
            text=re.sub('<[^>]+>','',text).replace('{','(').replace('}',')').replace('\\','').replace('\n',r'\N')
            for i in range(2):
                x=ew//2+(0 if tb else i*ew);y=int(eh*.91)+(i*eh if tb else 0)
                f.write(f'Dialogue: 0,{stamp(a)},{stamp(b)},Stereo,,0,0,0,,{{\\an2\\pos({x},{y})\\q2}}{text}\n')

def stage(o,name,**extra):
    item=dict(stage=name,started=time.time(),**extra)
    cm.write_json(DATA/(o['id']+'.progress'),item)
    cm.tell('[BRANCH] '+name)
def progress(ident):
    try:
        p=cm.read_json(DATA/(ident+'.progress'))
        elapsed=max(.1,time.time()-p['started'])
        pct=p.get('pct');speed=''
        if p.get('file') and Path(p['file']).is_file():
            size=Path(p['file']).stat().st_size
            speed=f'{size/1048576/elapsed:.1f} MiB/s'
            if p.get('bytes'):pct=min(99,size*100/p['bytes'])
        if p.get('log') and Path(p['log']).exists():
            with Path(p['log']).open('rb') as f:
                f.seek(max(0,f.seek(0,2)-8000));s=f.read().decode(errors='ignore')
            times=re.findall(r'out_time_us=(\d+)',s);frames=re.findall(r'(?:Frame|frame)\s+(\d+)\s*/\s*(\d+)',s)
            if times and p.get('duration'):pct=min(99,int(times[-1])/10000/p['duration'])
            elif frames:pct=min(99,100*int(frames[-1][0])/max(1,int(frames[-1][1])))
        return dict(stage=p['stage'],speed=speed,overall_percent=round(pct,1) if pct!=None else None,eta_seconds=round(elapsed*(100-pct)/pct) if pct else None)
    except (OSError,ValueError,KeyError):return {}
def check_donors(c,o):
    base=checked(o['base']);pj=cm.probe(c,base)
    for t in o['tracks']:
        p=checked(t['file'])
        if t.get('donor'):
            if t.get('auto_sync'):
                import alignment
                report=alignment.analyze(c,base,p,t['anchor'],t['guide'],lambda name:stage(o,name))
                cm.tell('[SYNC] '+json.dumps(report))
                require(report['auto'],'Unsafe fixed offset. '+report['status']+'. See sync report in log.')
                t['offset']=report['offset'];t['sync_report']=report
            donor=cm.probe(c,p)
            require(abs(duration(donor)-duration(pj))<=2 and cm.fps_fraction(cm.video_track(pj))==cm.fps_fraction(cm.video_track(donor)),'Donor frame rate or runtime mismatch.')
def prepare(c,o,tmp,mode,w,h):
    rows=[]
    for t in o['tracks']:
        p=checked(t['file'])
        rows.append(dict(t,path=p))
        if t.get('stereo') and mode in ('left_right','top_bottom'):
            sub=tmp/f'stereo-{len(rows)}.ass'
            ass(p,sub,mode,w,h)
            rows.append(dict(t,path=sub,title=(t['title'] or t['lang'])+' · Stereo',default=False,forced=False,codec='ass'))
    return rows
def maps(args,rows,base,index):
    count={'audio':0,'subtitle':0};opts=[]
    for r in rows:
        kind=r['kind'];k=kind[0];idx=index
        if r['path']!=base:
            idx=args.count('-i')
            if r.get('offset'):args+=['-itsoffset',str(r['offset']/1000)]
            args+=['-i',r['path']]
        spec=f'{k}:{count[kind]}';count[kind]+=1
        flags='+'.join(f for f in ('default','forced') if r[f]) or '0'
        opts+=['-map',f"{idx}:{k}:{r['index']}",'-metadata:s:'+spec,'language='+r['lang'],'-metadata:s:'+spec,'title='+r['title'],'-disposition:'+spec,flags]
    return opts+['-map',f'{index}:t?','-map_chapters',str(index),'-map_metadata',str(index),'-c:a','copy','-c:s','copy','-c:t','copy']
def verify(rows,pj):
    for kind in ('audio','subtitle'):
        actual=streams(pj,kind);wanted=[t for t in rows if t['kind']==kind]
        require(len(actual)==len(wanted),'Unexpected '+kind+' track count.')
        for s,t in zip(actual,wanted):
            tags=s.get('tags',{})
            norm=lambda x:{'gre':'ell','fre':'fra','ger':'deu','dut':'nld','chi':'zho','cze':'ces','rum':'ron','wel':'cym','alb':'sqi','arm':'hye','baq':'eus','bur':'mya','geo':'kat','ice':'isl','mac':'mkd','mao':'mri','may':'msa','per':'fas','slo':'slk','tib':'bod'}.get(x,x)
            require(s['codec_name']==t['codec'] and norm(tags.get('language','und'))==norm(t['lang']),'Unexpected codec or language for '+t['title'])
            require(all(bool(s.get('disposition',{}).get(k))==t[k] for k in ('default','forced')),'Default/forced flag mismatch.')
            if t['title']:require(tags.get('title')==t['title'],'Track name mismatch.')
def protected_mux(c,base,rows,out):
    cmd=[cm.tool(c,'mkvmerge'),'-o',out,'-A','-S',base]
    for r in rows:
        kind=r['kind'];p=r['path']
        tracks=[t for t in cm.identify(c,p)['tracks'] if t['type']==('audio' if kind=='audio' else 'subtitles')]
        tid=str(tracks[r['index']]['id'])
        cmd+=['--no-video','--no-chapters','--no-attachments','--no-global-tags','--no-track-tags','--no-buttons']
        cmd+=['-S','-a',tid] if kind=='audio' else ['-A','-s',tid]
        for k,v in [('language',r['lang']),('track-name',r['title']),('default-track-flag',int(r['default'])),('forced-display-flag',int(r['forced'])),('sync',r.get('offset',0))]:
            cmd+=['--'+k,tid+':'+str(v)]
        cmd+=[p]
    cm.run_cmd(cmd,ok=(0,1))
def video(c,o,info,work):
    src=checked(o['source']);size=cm.SIZES.get(o['size'])
    mvc=info['mvc_detected']
    if o.get('pair'):
        inputs=[checked(p) for p in o['pair']]
        stage(o,'Check retained eyes')
        cm.stereo_qc(c,*inputs,0)
        return inputs
    if o['size']=='native':return [src]
    key=digest([info['source'],o['size'],o['encoder'],o['ai'],c.get('encoder')])
    folder=work/key;folder.mkdir(exist_ok=True)
    inputs=[src]
    if mvc:
        require(shutil.disk_usage(work).free>10*1024**3,'Under 10 GiB available for MVC work. Check available disk space.')
        target='native' if o['ai'] else key
        pair=[work/f'{target}_{side}_eye.mkv' for side in ('left','right')]
        receipt=work/(target+'.json')
        if receipt.exists():
            require([cm.file_descriptor(p) for p in pair]==cm.read_json(receipt),'Cached eyes changed.')
            cm.tell('[REUSE] Verified MVC pair')
        else:
            stage(o,'MVC extraction and stereo inspection')
            script,dims=cm.stereo_verified_script(c,src,info,work,work/'process.log',round(float(cm.Fraction(info['fps']))*300))
            for i,p in enumerate(pair):
                stage(o,'Left eye' if not i else 'Right eye',log=str(work/f'stereo_eye{i}.log'))
                cm.render_stereo_eye(c,info,script,i,p,work,dims[2],0,0,o['ai'],backend=o['encoder'],size=size)
                require(ed.packet_count(c,p)==dims[2],'Incomplete cached eye.')
            cm.stereo_qc(c,*pair,dims[2])
            cm.write_json(receipt,[cm.file_descriptor(p) for p in pair])
        inputs=pair
    if o['ai']:
        exports=[folder/('topaz_'+name+'.mkv') for name in (['left','right'] if mvc else ['2d'])]
        text='Import each input in Topaz. Export SDR FFV1, same FPS and duration, identical settings, '+str(size)+'.\n'+'\n'.join(str(p)+' -> '+str(q) for p,q in zip(inputs,exports))
        if not all(p.is_file() for p in exports):
            (folder/'TOPAZ_HANDOFF.txt').write_text(text,encoding='utf8')
            stage(o,'Waiting for Topaz',handoff=text);cm.tell(text);return []
        for p,q in zip(inputs,exports):
            cm.check_output(c,src,q,width=size[0],height=size[1],fps=cm.Fraction(info['fps']),duration=info['duration'])
            v=cm.video_track(cm.probe(c,q))
            require(v['codec_name']=='ffv1' and v.get('color_transfer') not in ('smpte2084','arib-std-b67') and ed.packet_count(c,p)==ed.packet_count(c,q),'Check SDR FFV1 export and frame count.')
        if mvc:cm.stereo_qc(c,*exports,0)
        inputs=exports
    return inputs
def run(c,o):
    stage(o,'Inspect source')
    src=checked(o['source']);base=checked(o['base'])
    info=cm.inspect(c,base)
    native=o['size']=='native'
    require(native or (src==base and not info['hdr_detected'] and not info['dolby_vision_detected']),'Protected source. Choose original remux.')
    root=src.parent/'_CinemaOutput';root.mkdir(exist_ok=True)
    work=Path(c.get('scratch_root') or src.parent/'_MasteringWork')/('shared-'+digest(o['source']))
    key='edition-'+o['id']
    old=cm.ssd.get(key)
    if old or (not native and not o.get('pair') and cm.ssd.policy()['enabled'] and not work.exists()):
        job=dict(id=key,mode='free',recipe={'staged':True},source_analysis=info)
        paths={'work':work}
        with cm.ssd.session(src,job,paths,cm.SIZES[o['size']],new=not old):
            result=_assemble(c,o,src,base,info,native,root,paths['work'])
            if result==0:job.update(cm.read_json(root/(key+'.manifest.json')))
            return result
    return _assemble(c,o,src,base,info,native,root,work)

def _assemble(c,o,src,base,info,native,root,work):
    work.mkdir(parents=True,exist_ok=True)
    if not native and not o.get('pair') and not info['mvc_detected'] and o.get('expect_stereo'):
        raise ValueError('No verified MVC stream. Choose an existing pair or remux the original.')
    check_donors(c,o)
    if o.get('reference'):
        import alignment
        alignment.numpy()
        ref=cm.probe(c,checked(o['reference']))
        v=cm.video_track(ref)
        require((v['width'],v['height'])==(3840,2160) and cm.fps_fraction(v)==cm.fps_fraction(cm.video_track(info['ffprobe'])) and abs(duration(ref)-duration(info['ffprobe']))<=2,'Choose a matching 3840 × 2160 reference with identical frame rate and runtime within two seconds.')
    inputs=video(c,o,info,work)
    if not inputs:return 42
    if len(inputs)==2:
        for path in inputs:check_colour(cm.video_track(cm.probe(c,path)),o.get('pq',False))
    if o.get('view') in ('left','right'):
        require(len(inputs)==2,'No eye pair for 2D extraction.')
        inputs=[inputs[int(o['view']=='right')]]
    pair=len(inputs)==2
    mode=cm.video_track(info['ffprobe']).get('tags',{}).get('stereo_mode','')
    if not native and not pair:mode=''
    w,h=(info['width'],info['height']) if native else cm.SIZES[o['size']]
    if pair:
        if w>4096 and (o['form'].startswith('full') or o['form'] in ed.lab.RATES):w,h=3840,2160
        w,h,mode=ed.geometry(w,h,o['form'])
        if o['form'] in ed.lab.RATES or o['form'] in ed.PLAIN:mode=''
    tmpid='edition-'+o['id']
    dest=root/(src.stem+'__'+o['label'].replace(' ','-')+'-'+o['id']+'.mkv')
    with ed.workdir(root,'_Edition-') as td:
        tmp=Path(td);out=tmp/'final.mkv';log=tmp/'progress'
        if o.get('reference'):
            import reconstruction
            require(pair,'No stereo pair available for UHD detail transfer.')
            def update(i,n):
                if not i:stage(o,'UHD detail transfer')
                else:
                    file=DATA/(o['id']+'.progress')
                    rec=cm.read_json(file);rec['pct']=100*i/n;cm.write_json(file,rec)
            inputs,o['reference_stats']=reconstruction.reconstruct(c,o,inputs,checked(o['reference']),tmp,update,o['preview_start'] if o['preview'] else 0,10 if o['preview'] else 0)
            checked(o['reference'])
        rows=prepare(c,o,tmp,mode,w,h)
        stage(o,'Remux tracks' if native else 'Encode and assemble',file=str(out),bytes=base.stat().st_size if native else 0,log=str(log),duration=info['duration'])
        if pair:
            job=dict(outputs=[],source_analysis=info,hdr_profile=o['profile'],sample=10 if o.get('preview') else 0,sample_at=o.get('preview_start',0))
            result=ed.pack(c,src,job,out,o['form'],o['encoder'],o['swap'],o['hdr'],lossless=inputs,studio_rows=rows if not o.get('preview') else None,progress=log)
        else:
            if native and (info['mvc_detected'] or info['hdr_detected'] or info['dolby_vision_detected']):
                protected_mux(c,base,rows,out)
            else:
                cmd=[cm.tool(c,'ffmpeg'),'-nostdin','-v','error','-progress',log,'-i',base]
                if inputs[0]!=base:cmd+=['-i',inputs[0]]
                opts=maps(cmd,rows,base,0)
                cmd+=['-map','0:v' if native else ('1:v:0' if inputs[0]!=base else '0:v:0')]+opts
                if native or (o.get('view') in ('left','right') and not o['hdr'] and not o['ai']):cmd+=['-c:v','copy']
                else:
                    vf=cm.geometry(cm.ff_filters(info,'auto',o['size'])[0],info,o['size']) if not o['ai'] and o.get('view') not in ('left','right') else 'format=yuv420p10le'
                    if o['hdr']:vf+=','+cm.pq_filter(info,o['profile'])
                    cmd+=['-vf',vf]+cm.hevc_encode_args(c,o['encoder'],hdr=o['hdr'])
                cm.run_cmd(cmd+[out])
            result=cm.check_output(c,base,out,width=w,height=h,fps=cm.Fraction(info['fps']),duration=info['duration'])
            result.update(playback=True,swap=o.get('preserve_swap'),hdrOrigin=o.get('preserve_origin'),is_hdr=bool(o['hdr'] or o.get('pq') or info['hdr_detected']),stereo=o.get('preserve_layout') or mode)
        stage(o,'Verify playback MKV')
        final=cm.probe(c,out)
        if not o.get('preview'):verify(rows,final)
        if native:
            require(ed.packet_count(c,base)==ed.packet_count(c,out),'Remux changed the number of video packets.')
            verify_picture(info['ffprobe'],final)
            if info['mvc_detected']:require(cm.inspect(c,out)['mvc_detected'],'MVC view lost.')
            if mode:require(cm.video_track(final).get('tags',{}).get('stereo_mode')==mode,'Stereo flag changed.')
        if o['hdr']:cm.verify_hdr_eyes(c,[out])
        if not o.get('preview'):require(len(final.get('chapters',[]))==len(info['ffprobe'].get('chapters',[])),'Chapter count mismatch.')
        if not o.get('preview'):require(len(streams(final,'attachment'))==len(streams(info['ffprobe'],'attachment')),'Attachment count mismatch.')
        packets=json.loads(cm.run_cmd([cm.tool(c,'ffprobe'),'-v','error','-count_packets','-show_entries','stream=codec_type,nb_read_packets','-of','json',out],capture=True))
        require(all(int(t.get('nb_read_packets',0))>0 for t in packets['streams'] if t['codec_type'] in ('audio','subtitle','video')),'An output track has no packets.')
        result.update(path=str(dest),languages=[r['lang'] for r in rows if r['kind']=='subtitle'])
        result['is_dv']=bool(native and info['dolby_vision_detected'])
        if native and src!=base:info=cm.inspect(c,src)
        checked(o['source']);checked(o['base'])
        for t in o['tracks']:checked(t['file'])
        job=dict(id=tmpid,sample=10 if o.get('preview') else 0,sample_at=o.get('preview_start',0),kind='edition',mode=o['label'],status='completed',source_analysis=info,outputs=[result],resolution=o['size'],encoder=o['encoder'],topaz_completed=o['ai'],hdr_experiment=o['hdr'],created_utc=cm.now(),updated_utc=cm.now(),plan=o)
        job_control.checkpoint()
        publish(out,dest)
        try:cm.write_json(root/(tmpid+'.manifest.json'),job)
        except Exception:publish(dest,out);raise
        stage(o,'Verified');cm.tell('[VERIFIED] '+str(dest))
    return 0
if __name__=='__main__':
    sys.exit(run(cm.config(cm.HERE/'config.json'),cm.read_json(Path(sys.argv[1]))))
