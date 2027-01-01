"""Ordered picture transforms and validated, immutable branch inputs."""
from pathlib import Path
from fractions import Fraction
import cinema as cm
import restoration as rt

ORDER=('restore','finish','hdr','motion','encode')
RATES=('source','24000/1001','24','25','30000/1001','30','48','50','60000/1001','60')

def validate(raw,r):
    for k,options,default in [('start',ORDER,'restore'),('stop',ORDER,'encode'),
                              ('rate',RATES,'source'),('method',('repeat','interpolate'),'repeat'),
                              ('layout',('half','full','half_tb','full_tb','seq47952','seq48','seq5994','seq60','titan','plain_tb','fp1080','fp4k'),'half')]:
        r[k]=raw.get(k,default)
        if r[k] not in options:raise ValueError('Invalid '+k)
    if ORDER.index(r['start'])>ORDER.index(r['stop']) or bool(r['reuse'])!=(r['start']!='restore'):
        raise ValueError('Choose an available input and a later end stage.')
    r['both']=raw.get('both') is True
    if r['both'] and (r['stop']!='encode' or ORDER.index(r['start'])>2):
        raise ValueError('For two editions start at HDR or earlier and finish at Create MKV.')
    r['topaz_finish']=raw.get('topaz_finish') is True
    r.update(staged=True,retain=raw.get('retain') is True,swap=raw.get('swap') is True)
    return r

def restore_input(src,job):
    r=job['recipe'];idx=ORDER.index(r['start'])
    old=cm.read_json(src.parent/'_CinemaOutput'/(r['reuse']+'.manifest.json'))
    prior=old['recipe']
    if old['status']!='completed' or old['source_analysis']['source']!=cm.file_descriptor(src):
        raise ValueError('Source changed or incomplete branch.')
    locked=rt.PRE+('model','preset','dering','two_pass')+(rt.POST+('topaz_finish',) if idx>1 else ())+ (('rate','method') if idx>3 else ())
    if any(prior.get(k,0 if k in ("dering","two_pass") else None)!=r[k] for k in locked) or any(job.get(k)!=old.get(k) for k in
            ('resolution','mode','cadence')+(('hdr_experiment','hdr_profile') if idx>2 else ())):
        raise ValueError('Upstream settings changed. Restart at the changed stage.')
    delta=job['sample_at']-old['sample_at']
    if delta<0 or old['sample'] and (not job['sample'] or delta+job['sample']>old['sample']):
        raise ValueError('Test range exceeds saved input.')
    cache=old.get('checkpoints',{'restore':old.get('restored',[])})
    key=ORDER[idx-1];ds=cache.get(key,[])
    if not rt.available(src,ds) or len(ds)!=(2 if job['source_analysis']['mvc_detected'] else 1):
        raise ValueError('Saved input missing or changed. Restart upstream.')
    if delta==0 and job['sample']==old['sample']:
        job['checkpoints']={k:cache[k] for k in ORDER[:idx] if k in cache}
        if 'restore' in job['checkpoints']:job['restored']=cache['restore']
    else:job['trim_input']=[delta,job['sample']]
    cm.tell('[REUSE] '+key+' from '+old['id'])
    return [Path(d['path']) for d in ds]

def run(c,src,info,paths,job,files,greek=None):
    import editions
    r=job['recipe'];work=paths['work'];stereo=info['mvc_detected']
    begin=ORDER.index(r['start']);end=ORDER.index(r['stop'])
    cache=job.setdefault('checkpoints',{})
    def render(key,inputs,vf,hdr=False,rate=None,trim=None,encode=False):
        result=[]
        for i,p in enumerate(inputs):
            v=cm.video_track(cm.probe(c,p));fps=cm.fps_fraction(v)
            cm.tell(f'[QC] {key} input · counting video packets in {p.name}')
            n=editions.packet_count(c,p)
            if n<=0:raise ValueError('No video frames.')
            graph=vf
            if trim:
                first=round(trim[0]*fps);n=round(trim[1]*fps)
                graph=f'trim=start_frame={first}:end_frame={first+n},setpts=PTS-STARTPTS'
            if rate and rate!=fps:
                n=round(n*rate/fps)
                mode=f'minterpolate=fps={rate}:mi_mode=mci' if r['method']=='interpolate' and rate>fps else f'fps={rate}'
                graph=f'setpts=PTS-STARTPTS,tpad=stop_mode=clone:stop=6,{mode},trim=end_frame={n},format=yuv420p10le'
            space=cm.ssd.stage(work,key,[p],cm.ssd.estimate(v['width'],v['height'],n,encoded=encode))
            target=space/f'picture-{key}-{i}.mkv'
            tmp=target.with_suffix('.part.mkv');cm.control.partial(tmp)
            tags=['-color_primaries','bt2020','-color_trc','smpte2084','-colorspace','bt2020nc','-color_range','tv'] if hdr else []
            codec=cm.hevc_encode_args(c,cm.encoder_backend(c,job),hdr=hdr) if encode else rt.FFV
            # The motion filter owns cadence changes. Do not let the output
            # synchronizer independently drop or duplicate filtered frames.
            cm.tell(f'[QC] {key} · expecting {n} frames at {rate or fps} fps')
            cm.run_cmd([cm.tool(c,'ffmpeg'),'-nostdin','-v','warning','-xerror','-y','-progress','pipe:2','-i',p,
                        '-map','0:v:0','-vf',graph or 'null','-fps_mode:v','passthrough',*codec,*tags,tmp],paths['logs'])
            cm.check_output(c,src,tmp,width=v['width'],height=v['height'],fps=rate or fps)
            actual=editions.packet_count(c,tmp)
            cm.tell(f'[QC] {key} · expected {n}, counted {actual} video packets')
            if actual!=n:
                raise ValueError(f'{key} frame count mismatch. Expected {n}, counted {actual} '
                                 f'({actual-n:+d}) at {rate or fps} fps. Input {p}. Failed output {tmp}.')
            if hdr:cm.verify_hdr_eyes(c,[tmp])
            tmp.replace(target);result.append(target)
        if stereo:cm.stereo_qc(c,*result,0)
        return result
    hdr=bool(job['hdr_experiment'])
    both=r.get('both',False)
    if both and (not hdr or stereo):raise ValueError('Dual output requires 2D HDR expansion.')
    handoff=job.get('finish_handoff')
    if handoff:
        begin=1
        files=[]
        for i,d in enumerate(handoff):
            p=Path(d['path']);export=work/f'finish-export-{i}.mkv'
            if cm.file_descriptor(p)!=d:raise ValueError('Finishing input changed.')
            if not export.is_file():
                cm.set_status(job,paths,'await_topaz','Waiting for '+str(export));return
            v=cm.video_track(cm.probe(c,p));out=cm.video_track(cm.probe(c,export))
            if export.is_symlink() or out['codec_name']!='ffv1' or out.get('color_transfer') in ('smpte2084','arib-std-b67'):
                raise ValueError('Finishing requires an SDR FFV1 export.')
            cm.check_output(c,src,export,width=v['width'],height=v['height'],fps=cm.fps_fraction(v))
            if editions.packet_count(c,p)!=editions.packet_count(c,export):raise ValueError('Finishing changed frame count.')
            files.append(export)
        if stereo:cm.stereo_qc(c,*files,0)
        job['topaz_completed']=True
    elif job.get('trim_input'):
        files=render('range',files,'',begin>2 and hdr,trim=job['trim_input'])
    for pos in range(begin,min(end+1,4)):
        key=ORDER[pos];job['picture_stage']=key;cm.set_status(job,paths,'processing','Picture stage · '+key)
        if key=='finish' and r['topaz_finish'] and not handoff:
            job['finish_handoff']=[cm.file_descriptor(p) for p in files]
            job['topaz_input']=list(map(str,files))
            job['topaz_expected']=[str(work/f'finish-export-{i}.mkv') for i in range(len(files))]
            lines=['Topaz finishing at original dimensions. Use SDR FFV1, unchanged FPS and frame count.',
                   'Use identical enhancement settings for both eyes. Do not overwrite any input.']
            for i,p in enumerate(files):lines.extend(['Input '+str(p),'Export '+job['topaz_expected'][i]])
            (work/'TOPAZ_HANDOFF.txt').write_text('\n'.join(lines+['Then select Resume job.']),encoding='utf-8')
            cm.set_status(job,paths,'await_topaz','Export Topaz finishing pass, then Resume job.');return
        if key=='finish' and any(r[k] for k in rt.POST):
            files=render(key,files,rt.finishing(r))
        if key=='hdr' and hdr:
            colour=info if not stereo else dict(kind='sdr_2d',colour={'matrix':'bt709','primaries':'bt709','transfer':'bt709'})
            if both:sdr=list(files)
            files=render(key,files,cm.pq_filter(colour,job['hdr_profile']),True)
        if key=='motion' and r['rate']!='source':
            rate=Fraction(r['rate'])
            if rate!=cm.fps_fraction(cm.video_track(cm.probe(c,files[0]))):
                if both:sdr=render('motion-sdr',sdr,'',False,rate=rate)
                files=render(key,files,'',hdr,rate=rate)
        if r['retain'] or end==pos:
            prev=cache.get(ORDER[pos-1]) if pos else None
            if prev and [d['path'] for d in prev]==list(map(str,files)):cache[key]=prev
            else:
                files=rt.store(src,paths,job,files,key)
                cache[key]=[cm.file_descriptor(p) for p in files]
            cm.save_job(job,paths)
    if end<4:
        job['outputs']=[];job['picture_only']=True
        cm.set_status(job,paths,'completed','Saved '+r['stop']+' checkpoint. Select the next stage to continue.')
        cm.output_manifest(job,paths)
        cm.cleanup_work(job,paths,c,stereo)
        return
    job['picture_stage']='encode'
    cm.set_status(job,paths,'processing','Create MKV')
    if stereo:
        job['picture_rate']=str(cm.fps_fraction(cm.video_track(cm.probe(c,files[0]))))
        return rt.finish_eyes(c,src,info,paths,job,files)
    if cm.encoder_backend(c,job)=='nvenc':
        v=cm.video_track(cm.probe(c,files[0]));cm.nvenc_preflight(c,hdr=hdr,size=(v['width'],v['height']))
    out=render('encode',files,'',hdr,encode=True)[0]
    if both:
        matrix,primaries,trc,rng=cm.colour_2d(info)
        tags=f'setparams=range={rng}:color_primaries={primaries}:color_trc={trc}:colorspace={matrix}'
        plain=render('encode-sdr',sdr,tags,encode=True)[0]
        return cm.publish_grades(c,info,src,paths,job,greek,[plain,out],True)
    if job['sample']:
        mux=work/'clip-audio.mkv';cm.control.partial(mux)
        cm.run_cmd([cm.tool(c,'ffmpeg'),'-nostdin','-v','warning','-y','-i',out,
                    '-ss',str(job['sample_at']),'-t',str(job['sample']),'-i',src,
                    '-map','0:v:0','-map','1:a?','-map_chapters','-1','-c','copy',mux],paths['logs'])
        cm.check_output(c,src,mux,expect_audio=info['audio_tracks'],duration=job['sample'])
        if hdr:cm.verify_hdr_eyes(c,[mux])
        out=mux
    return cm.video_and_mux(c,info,src,paths,job,out,greek)
