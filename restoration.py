"""Source-first recipes. Only fixed filters with bounded numeric values reach FFmpeg."""
from pathlib import Path
import re, shutil
import cinema as cm

PRESETS={'Faithful':(0,0,0,0),'Modern Blu-ray':(0,1,0,0),'CGI animation':(0,1,1,1),
         'Hand-drawn animation':(1,1,0,0),'Film restoration':(0,1,0,0),
         'Heavily compressed SD':(3,2,1,0),'UHD':(0,0,0,0),'DVD':(2,2,1,1),'Compressed':(3,3,2,1),'Custom':(0,0,0,0)}
MODELS=('Conventional','Proteus','Iris','Starlight','Other Topaz')
PRE=('block','noise','band','detail')
POST=('sharp','grain','contrast','saturation')
FFV=['-c:v','ffv1','-level','3','-slicecrc','1']
def validate(raw):
    if not isinstance(raw,dict):raise ValueError('Invalid restoration recipe.')
    model=raw.get('model','Conventional');preset=raw.get('preset','Faithful')
    if model not in MODELS or preset not in PRESETS:raise ValueError('Unknown model or preset.')
    parent=raw.get('reuse','')
    if not isinstance(parent,str) or not re.fullmatch('[a-zA-Z0-9_-]{0,160}',parent):raise ValueError('Invalid master ID.')
    r=dict(model=model,preset=preset,reuse=parent,retain=raw.get('retain') is True or bool(parent))
    for k in PRE+POST:
        n=raw.get(k,dict(zip(PRE,PRESETS[preset])).get(k,0))
        if type(n)!=int or not ((-3 if k in ('contrast','saturation') else 0)<=n<=3):
            raise ValueError('Invalid strength for '+k)
        r[k]=n
    r['dering']=raw.get('dering',2 if preset=='Heavily compressed SD' else 0)
    if type(r['dering'])!=int or not 0<=r['dering']<=3:raise ValueError('Invalid deringing strength.')
    r['two_pass']=raw.get('two_pass',False)
    if type(r['two_pass'])!=bool:raise ValueError('Invalid scaling option.')
    if raw.get("staged") is True:
        import stages
        return stages.validate(raw,r)
    return r

def restore(r):
    f=[]
    b,n,d,s=[r[k] for k in PRE]
    if b:f.append('deblock=filter='+('strong' if b==3 else 'weak')+f':block=8:alpha={b*.035:.3f}:beta={b*.025:.3f}')
    # Smooth low-amplitude ripples while retaining large edge transitions.
    halo=r.get('dering',0)
    if halo:f.append(f'smartblur=lr=1.2:ls={halo*.2:.2f}:lt={halo*3}:cs=0')
    if n:f.append(f'hqdn3d={n}:{n*.75}:{n*1.5}:{n}')
    if d:f.append(f'deband=1thr={d*.006}:2thr={d*.006}:3thr={d*.006}:range=12')
    if s:f.append(f'cas=strength={s*.12:.2f}')
    return f

def finishing(r):
    f=['format=yuv420p10le']
    if r['sharp']:f.append(f"unsharp=5:5:{r['sharp']*.15:.2f}:3:3:0")
    c,s=r['contrast'],r['saturation']
    if c or s:
        f.append(f"lutyuv=y='clip((val-512)*{1+c*.03:.2f}+512,0,1023)':u='(val-512)*{1+s*.04:.2f}+512':v='(val-512)*{1+s*.04:.2f}+512'")
    if r['grain']:f.append(f"noise=c0s={r['grain']*2}:c0f=t+u:c0_seed=12345")
    return ','.join(f+['format=yuv420p10le'])

def filters(info,job,native=False):
    target='native' if native else job['resolution']
    vf,tags=cm.ff_filters(info,job['cadence'],target)
    steps=cm.geometry(vf,info,target).split(',')
    steps=[x for x in steps if not x.startswith('hqdn3d=')]
    i=next((i for i,v in enumerate(steps) if v.startswith(('scale=','format='))),len(steps))
    cleanup=restore(job['recipe'])
    if job['recipe'].get('two_pass') and not native:
        # No intermediate letterboxing. Preserve the final active aspect ratio.
        first=cm.geometry(cm.ff_filters(info,job['cadence'],'1080p')[0],info,'1080p')
        cleanup.append(next(x for x in first.split(',') if x.startswith('scale=')))
        cleanup.append('format=yuv420p10le')
    steps[i:i]=cleanup
    return ','.join(steps),tags

def cache_root(src):
    return src.parent/'_CinemaOutput'/'Restored'

def available(src,descs):
    try:
        root=cache_root(src)
        return bool(descs) and root.resolve()==src.parent.resolve()/'_CinemaOutput'/'Restored' and all(
            Path(d['path']).resolve().parent==root.resolve() and cm.file_descriptor(Path(d['path']))==d for d in descs)
    except (OSError,ValueError,TypeError,KeyError):return False

def reuse(job,src):
    ident=job['recipe']['reuse']
    old=cm.read_json(src.parent/'_CinemaOutput'/(ident+'.manifest.json'))
    descs=old.get('restored',[])
    if old['status']!='completed' or old['source_analysis']['source']!=cm.file_descriptor(src) or not available(src,descs):
        raise ValueError('Restored master missing or changed. Run Restore & Upscale again.')
    if any(old[k]!=job[k] for k in ('resolution','sample','sample_at','cadence','mode')) or any(
        old['recipe'].get(k,0)!=job['recipe'][k] for k in PRE+('model','preset','dering','two_pass')):
        raise ValueError('Source settings changed. Start a new restoration.')
    if len(descs)!=(2 if job['source_analysis']['mvc_detected'] else 1):raise ValueError('Incomplete master set.')
    job['restored']=descs
    cm.tell('[REUSE] Finishing from retained FFV1, bypassing restoration and Topaz.')
    return [Path(d['path']) for d in descs]

def store(src,paths,job,files,key='restore'):
    root=cache_root(src)
    if root.resolve()!=src.parent.resolve()/'_CinemaOutput'/'Restored':raise ValueError('Invalid cache location.')
    root.mkdir(exist_ok=True)
    records=[]
    for i,p in enumerate(files):
        target=root/(job['id']+f'-{key}-{i}.mkv')
        if target.exists() and not target.samefile(p):
            import filecmp
            if target.is_symlink() or not filecmp.cmp(target,p,shallow=False):
                raise ValueError('Retained master conflict.')
        if not target.exists():
            try:target.hardlink_to(p)
            except OSError:
                import tempfile
                from film_tools import publish
                with tempfile.TemporaryDirectory(dir=root) as td:
                    tmp=Path(td)/'copy.mkv'
                    with p.open('rb') as a,tmp.open('xb') as b:
                        while chunk:=a.read(4*1024*1024):
                            cm.control.checkpoint();b.write(chunk)
                    publish(tmp,target)
        if target.is_symlink() or target.stat().st_size!=p.stat().st_size:raise ValueError('Retained master conflict.')
        records.append(cm.file_descriptor(target))
    if key=='restore':job['restored']=records
    cm.save_job(job,paths)
    cm.tell('[RESTORED] '+str(root))
    return [Path(x['path']) for x in records]

def handoff(job,paths):
    r=job['recipe']
    w,h=cm.SIZES['1080p' if r.get('two_pass') else job['resolution']]
    note=paths['work']/'TOPAZ_HANDOFF.txt'
    text=note.read_text(encoding='utf-8').replace('3840x2160',f'{w}x{h}')
    note.write_text('Requested model: '+r['model']+' (select manually in Topaz).\nUse SDR FFV1, square pixels, same framing and timing. Disable extra grain and FPS conversion.\n'+text,encoding='utf-8')
    path=paths['work']/'topaz_settings.json'
    data=cm.read_json(path);data.update(model=r['model'],notes=f'SDR FFV1 {w}x{h}, preserve cadence')
    cm.write_json(path,data)

def process(c,src,info,paths,job,greek):
    import editions
    r=validate(job['recipe']);job['recipe']=r
    stereo=info['mvc_detected'];ai=job['mode']=='topaz'
    if info.get('hdr_detected') or info.get('dolby_vision_detected'):raise ValueError('Use passthrough for HDR/DV originals.')
    if r['two_pass'] and not r['reuse'] and (stereo or job['resolution'] not in ('4k','8k') or info['width']>=1920 or info['height']>=1080):
        raise ValueError('Two-pass scaling requires a sub-1080p 2D source and 4K or 8K target.')
    if ai!=(r['model']!='Conventional'):raise ValueError('Engine mismatch.')
    if stereo and job['cadence'] not in ('auto','progressive'):raise ValueError('MVC needs original timing.')
    keep=r['retain'] or r.get('staged')
    w,h=cm.SIZES.get(job['resolution'],(info['width'],info['height']))
    duration=job['sample'] or info['duration'] or None
    work=paths['work'];backend=cm.encoder_backend(c,job)
    files=[];pre='';tags=[]
    cm.tell('[RESTORE] '+str(r))
    if job.get('finish_handoff'):
        import stages
        return stages.run(c,src,info,paths,job,[],greek)
    if r['reuse']:
        import stages
        files=stages.restore_input(src,job) if r.get('staged') else reuse(job,src)
    elif ai:
        if not job.get('topaz_expected'):
            if stereo:cm.stereo_process(c,src,info,paths,job,True)
            else:cm.prepare_topaz_2d(c,info,src,paths,job)
            handoff(job,paths)
            return
        files=list(map(Path,job['topaz_expected']))
        if len(files)!=(2 if stereo else 1) or len(job['topaz_input'])!=len(files):raise ValueError('Incomplete Topaz handoff.')
        if not all(p.is_file() for p in files):
            cm.tell('[WAIT] Export Topaz files first.');return
        for inp,p in zip(job['topaz_input'],files):
            orig=cm.probe(c,Path(inp));v=cm.video_track(cm.probe(c,p))
            if v.get('codec_name')!='ffv1' or v.get('color_transfer') in ('smpte2084','arib-std-b67'):raise ValueError('Expected SDR FFV1 Topaz export.')
            tw,th=cm.SIZES['1080p'] if r['two_pass'] else (w,h)
            cm.check_output(c,src,p,width=tw,height=th,fps=cm.fps_fraction(cm.video_track(orig)),duration=duration)
            if editions.packet_count(c,Path(inp))!=editions.packet_count(c,p):raise ValueError('Topaz changed frame count.')
        if r['two_pass']:
            final=work/'topaz-scaled.mkv'
            tmp=work/'topaz-scaled.part.mkv';cm.control.partial(tmp)
            cm.run_cmd([cm.tool(c,'ffmpeg'),'-nostdin','-y','-v','warning','-i',files[0],'-map','0:v:0',
                '-vf',f'scale={w}:{h}:flags=lanczos,setsar=1,format=yuv420p10le',*FFV,tmp],paths['logs'])
            cm.check_output(c,src,tmp,width=w,height=h,duration=duration)
            if editions.packet_count(c,tmp)!=editions.packet_count(c,files[0]):raise ValueError('Second pass changed frame count.')
            tmp.replace(final);files=[final]
        job['topaz_settings']=cm.read_json(work/'topaz_settings.json')
    elif stereo:
        # Send source-resolution frames directly from the MVC decoder to the filter chain.
        return cm.stereo_process(c,src,info,paths,job,False)
    else:
        pre,tags=filters(info,job)
        if keep:
            p=work/'restored.mkv'
            if not p.exists():
                tmp=work/'restored.part.mkv';cm.control.partial(tmp)
                args=[cm.tool(c,'ffmpeg'),'-nostdin','-y','-v','warning','-progress','pipe:2']
                if job['sample']:args+=['-ss',str(job['sample_at']),'-t',str(job['sample'])]
                cm.run_cmd(args+['-i',src,'-map','0:v:0','-vf',pre,*tags,*FFV,tmp],paths['logs'])
                cm.check_output(c,src,tmp,width=w,height=h,duration=duration)
                tmp.replace(p)
            else:
                if p.is_symlink():raise ValueError('Unexpected restored file link.')
                cm.check_output(c,src,p,width=w,height=h,duration=duration)
                cm.tell(f'[REUSE] Verified restored dimensions and duration. Skipping restoration · {p}')
            files=[p]
    if stereo and files:cm.stereo_qc(c,*files,0)
    if ai and files:job["topaz_completed"]=True
    if r.get('staged'):
        import stages
        return stages.run(c,src,info,paths,job,files,greek)
    if files and keep and not r['reuse']:files=store(src,paths,job,files)
    if stereo:return finish_eyes(c,src,info,paths,job,files)
    vf=finishing(r) if files else pre+','+finishing(r)
    if job['hdr_experiment']:
        return cm.paired_2d(c,info,src,paths,job,greek,prepared=(files[0] if files else src,vf,bool(files)))
    out=work/'finished.mkv';part=work/'finished.part.mkv'
    cm.control.partial(part)
    args=[cm.tool(c,'ffmpeg'),'-nostdin','-y','-v','warning','-progress','pipe:2']
    if not files and job['sample']:args+=['-ss',str(job['sample_at']),'-t',str(job['sample'])]
    if backend=='nvenc':cm.nvenc_preflight(c,size=(w,h))
    cm.run_cmd(args+['-i',files[0] if files else src,'-map','0:v:0','-vf',vf,*cm.hevc_encode_args(c,backend),*tags,part],paths['logs'])
    cm.check_output(c,src,part,width=w,height=h,duration=duration)
    part.replace(out)
    return cm.video_and_mux(c,info,src,paths,job,out,greek)

def finish_eyes(c,src,info,paths,job,files):
    import editions
    from film_tools import publish
    w,h=cm.SIZES[job['resolution']]
    staged=job['recipe'].get('staged');hdr=bool(staged and job['hdr_experiment'])
    final=[];backend=cm.encoder_backend(c,job)
    if backend=='nvenc':cm.nvenc_preflight(c,size=(w,h))
    for side,p in zip(('left','right'),files):
        dest=paths['output']/f"{src.stem}__{job['resolution']}_{side}_eye_{job['id']}.mkv"
        if not dest.exists():
            tmp=dest.with_suffix('.part.mkv');cm.control.partial(tmp)
            cm.run_cmd([cm.tool(c,'ffmpeg'),'-nostdin','-y','-v','warning','-progress','pipe:2','-i',p,'-map','0:v:0',
                '-vf','null' if staged else finishing(job['recipe']),*cm.hevc_encode_args(c,backend,hdr=hdr),tmp],paths['logs'])
            cm.check_output(c,src,tmp,width=w,height=h,fps=cm.Fraction(job.get('picture_rate',info['fps'])))
            publish(tmp,dest)
        result=cm.check_output(c,src,dest,width=w,height=h,fps=cm.Fraction(job.get('picture_rate',info['fps'])),duration=job['sample'] or info['duration'] or None)
        if editions.packet_count(c,dest)!=editions.packet_count(c,p):raise ValueError('Eye frame count changed.')
        if hdr:cm.verify_hdr_eyes(c,[dest])
        result.update(eye=True,is_hdr=hdr);final.append(result)
    job['outputs']=final
    job['packing_inputs']=list(map(str,files))
    cm.maybe_companion_mvc(c,src,info,paths,job)
    cm.finish(job,paths,c)
