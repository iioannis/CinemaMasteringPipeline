"""Publish a side-by-side video or add one compatible soundtrack."""
from pathlib import Path
import tempfile,sys,json,os
import cinema as cm
import stereo_lab as lab
import media_labels as labels
from film_tools import require,publish,duration,layout,verify_picture

from contextlib import contextmanager
import hashlib,shutil

@contextmanager
def workdir(root,prefix):
    path=Path(tempfile.mkdtemp(dir=root,prefix=prefix))
    try:
        yield path
    except BaseException:
        if any(path.glob('*.mkv')):
            print('[RECOVERY] Unverified files retained in',path,flush=True)
        else:
            shutil.rmtree(path,ignore_errors=True)
        raise
    else:
        shutil.rmtree(path,ignore_errors=True)

def encode_checkpoint(args):
    out=Path(args[-1])
    inputs=[cm.file_descriptor(Path(args[i+1])) for i,x in enumerate(args) if x=='-i']
    key=hashlib.sha256(json.dumps([inputs,list(map(str,args[:-1]))],sort_keys=True).encode()).hexdigest()
    marker=out.parent/'encoded.json'
    for folder in out.parent.parent.glob('_Edition-*'):
        if folder==out.parent or folder.is_symlink() or folder.resolve().parent!=out.parent.parent.resolve():continue
        old=folder/out.name
        try:
            if old.is_symlink() or not old.is_file():continue
            record=json.loads((folder/'encoded.json').read_text(encoding='utf8'))
            if record!={'key':key,'file':cm.file_descriptor(old)}:continue
        except (ValueError,OSError):continue
        print('[RECOVERY] Rechecking completed encode without re-encoding:',old,flush=True)
        publish(old,out)
        break
    else:
        cm.run_cmd(args)
        require(inputs==[cm.file_descriptor(Path(args[i+1])) for i,x in enumerate(args) if x=='-i'],'Inputs changed during encoding')
    cm.write_json(marker,dict(key=key,file=cm.file_descriptor(out)))

def subtitle_options(data):
    args=[]
    for i,t in enumerate(s for s in data['streams'] if s.get('codec_type')=='subtitle'):
        tags={k.lower():v for k,v in t.get('tags',{}).items()}
        for name in ('language','title'):
            if tags.get(name):args.extend([f'-metadata:s:s:{i}',f'{name}={tags[name]}'])
        flags=[k for k in ('default','forced','hearing_impaired','visual_impaired','comment','original') if t.get('disposition',{}).get(k)]
        args.extend([f'-disposition:s:{i}','+'.join(flags) or '0'])
    return args

def subtitle_qc(source,output):
    def tracks(data):
        for s in data['streams']:
            if s.get('codec_type')!='subtitle':continue
            tags={k.lower():v for k,v in s.get('tags',{}).items()}
            lang=(tags.get('language') or 'und').strip().lower()
            yield dict(codec=s.get('codec_name'),language=lang,title=tags.get('title',''),
                       **{k:bool(s.get('disposition',{}).get(k)) for k in ('default','forced','hearing_impaired')})
    a,b=list(tracks(source)),list(tracks(output))
    errors=[]
    if len(a)!=len(b):errors.append(f'count {len(a)} -> {len(b)}')
    for i,(left,right) in enumerate(zip(a,b),1):
        for key in left:
            if left[key]!=right[key]:errors.append(f'track {i} {key} {left[key]!r} -> {right[key]!r}')
    require(not errors,'Subtitle inventory changed. '+'; '.join(errors))
    print(f'[Subtitle QC] {len(a)} tracks match.',flush=True)


def verify_subtitle_copy(c,src,out,source,pj):
    subtitle_qc(source,pj)
    def shapes(data):
        return [s for s in layout(data) if s[0][0]=='subtitle']
    if shapes(source)==shapes(pj):return
    print('[Subtitle QC] Probe metadata differs. Comparing copied packet payloads.',flush=True)
    def hashes(path,data):
        tracks={s['index']:[] for s in data['streams'] if s['codec_type']=='subtitle'}
        raw=cm.run_cmd([cm.tool(c,'ffprobe'),'-v','error','-select_streams','s','-show_packets',
            '-show_data_hash','sha256','-show_entries','packet=stream_index,data_hash','-of','json',path],capture=True)
        for packet in json.loads(raw)['packets']:
            tracks[packet['stream_index']].append(packet['data_hash'])
        return list(tracks.values())
    for i,(a,b) in enumerate(zip(hashes(src,source),hashes(out,pj)),1):
        require(a==b,f'Subtitle track {i} packet mismatch ({len(a)} vs {len(b)} packets)')

def eyes(job):
    files=[Path(o['path']) for o in job.get('outputs',[]) if o.get('path')]
    return [next((p for p in files if f'_{side}_eye' in p.name.lower()),None) for side in ('left','right')]

def packet_count(c,file):
    return int(cm.run_cmd([cm.tool(c,'ffprobe'),'-v','error','-select_streams','v:0','-count_packets',
        '-show_entries','stream=nb_read_packets','-of','csv=p=0',file],capture=True).strip().split(',')[0])

def muxed_layout(pj):
    return [item for item in layout(pj) if item[0][0]!='video']

FORMATS={'half':'Half-SBS','full':'Full-SBS','half_tb':'Half-TB','full_tb':'Full-TB'}
FORMATS.update(lab.NAMES)
RASTERS={'fp1080':(1920,1080,45),'fp4k':(3840,2160,90)}
FORMATS.update(titan='Titan-SBS',plain_tb='Plain-TB',fp1080='Raster-1080p',fp4k='Raster-4K')
PLAIN={'titan','plain_tb',*RASTERS}
def verify_plain(v,width,height):
    require(v.get('tags',{}).get('stereo_mode','mono')=='mono','Unexpected stereo flag')
    require(not any(x.get('side_data_type')=='Stereo 3D' and x.get('type')!='2D' for x in v.get('side_data_list',[])),'Residual stereo signalling')
    require(v.get('sample_aspect_ratio','1:1')=='1:1','Expected square pixels')
    require((v['width'],v['height'])==(width,height),'Raster dimensions changed')

def repair(c,src,opt,tmp):
    path=Path(opt['input']['path'])
    require(path.resolve().parent==(src.parent/'_CinemaOutput').resolve() and path.suffix.lower()=='.mkv' and cm.file_descriptor(path)==opt['input'],'Output changed')
    before=cm.probe(c,path);v=cm.video_track(before)
    require(v['width']*9==v['height']*16 and len([s for s in before['streams'] if s['codec_type']=='video'])==1,'Select a 16:9 half-layout MKV')
    require(v.get('tags',{}).get('stereo_mode') in ('left_right','top_bottom'),'Expected tagged Half SBS or Half TB')
    cm.run_cmd([cm.tool(c,'ffmpeg'),'-nostdin','-v','warning','-progress','pipe:2','-i',path,'-map','0','-c','copy','-map_chapters','0','-metadata:s:v:0','stereo_mode=mono','-aspect:v:0','16:9',tmp])
    after=cm.probe(c,tmp);verify_plain(cm.video_track(after),v['width'],v['height'])
    require(layout(before)==layout(after) and len(before['streams'])==len(after['streams']) and len(before.get('chapters',[]))==len(after.get('chapters',[])),'Stream or chapter inventory changed')
    require(packet_count(c,path)==packet_count(c,tmp),'Frame count changed')
    result=cm.check_output(c,src,tmp,duration=duration(before))
    result.update(playback=True,swap=opt.get('swap'),hdrOrigin=opt.get('hdrOrigin'),is_hdr=v.get('color_transfer')=='smpte2084',stereo=FORMATS[opt['form']].replace('-',' '))
    return result
DEFAULTS=dict(archive=False,auto=True,after_topaz=True,form='half',swap=False,keep_eyes=True,delete_after_topaz=False,
              clean_demux=True,replace=False)

def settings(c):
    opts={**DEFAULTS,**c.get('stereo',{})}
    require(opts['form'] in FORMATS and all(type(opts[k]) is bool for k in DEFAULTS if k!='form'),'Invalid 3D settings.')
    return opts

def geometry(w,h,form):
    require(form in FORMATS,'Unknown packing format.')
    if form in RASTERS:
        x,y,gap=RASTERS[form]
        return x,2*y+gap,''
    tb=form.endswith('_tb')
    full=form.startswith('full')
    require(w%4==0 and h%4==0,'Unsupported stereo dimensions.')
    width=w*2 if full and not tb else w
    height=h*2 if full and tb else h
    require(width<=8192 and height<=8192,'Use Half SBS or Half TB for 8K eyes.')
    return width,height,'top_bottom' if tb else 'left_right'

def clip_range(value):
    if not (isinstance(value,list) and len(value)==2 and all(type(n) is int for n in value)
            and value[0]>=0 and value[1]>0 and sum(value)<2**31):
        raise ValueError('Enter a nonnegative start and positive duration in whole seconds.')
    return value

def pack(c,src,job,out,form,backend,swap=False,expand=False,lossless=None,motion=False,topaz_rate=False,studio_rows=None,progress=None,clip=None):
    print('[3D] Checking source and eye files',flush=True)
    pair=eyes(job)
    if studio_rows is None and not (lossless and progress):require(all(p and p.is_file() and p.resolve().parent==(src.parent/'_CinemaOutput').resolve() for p in pair),'Missing eye files.')
    if topaz_rate:
        require(form in lab.RATES and not motion,'Choose one sequential conversion method.')
        pair=[p.with_suffix('.'+form+'.topaz.mkv') for p in pair]
        for p in pair:
            require(p.is_file() and not p.is_symlink(),'Export each eye in Topaz first. Missing '+str(p))
        original=cm.probe(c,eyes(job)[0])
    if lossless:pair=list(map(Path,lossless))
    if swap:pair.reverse()
    require(not pair[0].samefile(pair[1]),'Duplicate eye paths.')
    parent=job
    if job.get('kind')=='topaz_post':
        require(Path(job['source']).resolve()==src.resolve(),'Topaz source mismatch.')
        parent=cm.read_json(Path(job['source_manifest']))
    info=parent['source_analysis']
    require(info['source']==cm.file_descriptor(src),'Source file changed since rendering.')
    a,b=[cm.probe(c,p) for p in pair]
    v=cm.video_track(a)
    verify_picture(a,b)
    require(layout(a)==layout(b) and abs(duration(a)-duration(b))<.05,'Eye formats or durations differ.')
    w,h=v['width'],v['height']
    reduce_eyes=w>4096 and (form.startswith('full') or form in lab.RATES)
    if reduce_eyes:
        require((w,h)==(7680,4320),'This layout requires 4K or standard 8K UHD eyes.')
        w,h=3840,2160
        cm.tell('8K input reduced to 3840 × 2160 per eye for '+FORMATS[form])
    width,height,mode=geometry(w,h,form)
    tb=mode=='top_bottom'
    hdr=v.get('color_transfer')=='smpte2084'
    require(not (expand and hdr),'Refusing to expand an existing PQ stream.')
    if clip is not None:
        start,length=clip_range(clip)
        local=start-(parent.get('sample_at',0) if parent.get('sample') else 0)
        fps=cm.fps_fraction(v)
        first=round(local*fps)
        count=round(length*fps)
        require(local>=0 and first+count<=round(min(duration(a),duration(b))*fps),
                'Test range outside retained eyes. Shorten the clip or choose another pair.')
        seek=['-ss',f'{max(0,(first-.25)/float(fps)):.6f}','-t',str(length+1)]
        print(f'Test clip {start}–{start+length}s, {count} frames per eye',flush=True)
    else:
        seek=[]
        print('[3D] Counting eye frames',flush=True)
        count=packet_count(c,pair[0])
        require(count>0 and count==packet_count(c,pair[1]),'Eye frame counts differ.')
    companion=next((Path(o['path']) for o in parent.get('outputs',[]) if '__Original-MVC-with-Greek' in Path(o.get('path','')).name),None)
    if companion:
        require(companion.is_file() and companion.resolve().parent==(src.parent/'_CinemaOutput').resolve(),'Greek companion unavailable.')
        src=companion
    source=cm.probe(c,src)
    sample=bool(parent.get('sample')) or clip is not None
    audio_at,audio_len=(start,length) if clip is not None else (parent.get('sample_at',0),duration(a))
    if topaz_rate:
        require(abs(cm.fps_fraction(v)-lab.RATES[form]/2)<.001 and abs(duration(original)-duration(a))<.1,'Topaz export rate or duration mismatch.')
        require((w,h)==tuple(cm.video_track(original)[k] for k in ('width','height')),'Topaz changed dimensions.')
    if not sample:
        require(abs(duration(source)-duration(a))<=2 and (cm.Fraction(parent['picture_rate']) if parent.get('picture_rate') else cm.fps_fraction(cm.video_track(source)))==cm.fps_fraction(cm.video_track(original) if topaz_rate else v),
                'Eye timing does not match the movie.')
    args=[cm.tool(c,'ffmpeg'),'-nostdin','-v','warning','-progress','pipe:2']+seek+['-i',pair[0]]+seek+['-i',pair[1]]
    if sample:args+=['-ss',str(audio_at),'-t',str(audio_len)]
    args+=['-i',src]
    ew,eh=(width,height//2) if tb else (width//2,height)
    if form in RASTERS:
        ew,eh,gap=RASTERS[form]
        cm.tell(f'[LAB] {width}x{height} with {gap} blank rows. File only. No HDMI 3D signalling.')
        backend='x265'
    filters=''
    for i in (0,1):
        chain='setpts=PTS-STARTPTS'
        if expand:
            chain+=','+cm.pq_filter(dict(kind='sdr_2d',colour={'matrix':'bt709','primaries':'bt709','transfer':'bt709'}),job.get('hdr_profile','conservative'))
        chain+=f',scale={ew}:{eh}:flags=lanczos,setsar=1'
        if form in RASTERS:
            chain+=',format=yuv444p10le' if gap%2 else ',format=yuv420p10le'
            if i==0:chain+=f',pad=iw:ih+{gap}:0:0:black'
        filters+=f'[{i}:v:0]{chain}[e{i}];'
    filters+='[e0][e1]'+('vstack' if tb or form in RASTERS else 'hstack')+'=inputs=2:shortest=1'
    rate=cm.fps_fraction(v)
    sequential=form in lab.RATES
    if sequential:
        require(w<=3840 and h<=2160,'Sequential packing uses up to 4K per eye.')
        before='scale=3840:2160:flags=lanczos,' if reduce_eyes else ''
        if expand:before+=cm.pq_filter(dict(kind='sdr_2d',colour={'matrix':'bt709','primaries':'bt709','transfer':'bt709'}),job.get('hdr_profile','conservative'))+','
        filters,count=lab.interleave(form,rate,count,motion)
        for side in (0,1):filters=filters.replace(f'[{side}:v:0]',f'[{side}:v:0]'+before)
        rate=lab.RATES[form]
    if lossless and job.get('recipe') and not job['recipe'].get('staged'):
        import restoration
        for side in (0,1):
            tag=f'[{side}:v:0]'
            filters=filters.replace(tag,tag+restoration.finishing(job['recipe'])+',')
    if clip is not None:
        for side in (0,1):
            tag=f'[{side}:v:0]'
            filters=filters.replace(tag,tag+f'trim=end_frame={round(length*fps)},')
    filters+=',setparams=range=tv:color_primaries=bt2020:color_trc=smpte2084:colorspace=bt2020nc' if hdr or expand else ',setparams=range=tv:color_primaries=bt709:color_trc=bt709:colorspace=bt709'
    filters+='[stereo]'
    if progress:args[args.index('pipe:2')]=str(progress)
    if studio_rows is not None:
        import studio
        opts=studio.maps(args,studio_rows,src,2)
        args+=['-filter_complex',filters,'-map','[stereo]']+opts
    else:args+=['-filter_complex',filters,'-map','[stereo]','-map','2:a?','-c:a','copy']
    if studio_rows is not None:pass
    elif not sample:
        args+=subtitle_options(source)
        args+=['-map','2:s?','-map','2:t?','-map_chapters','2','-map_metadata','2','-c:s','copy','-c:t','copy']
    else:args+=['-map_chapters','-1','-map_metadata','-1']
    extra=parent.get('audio_edition')
    added=None
    if extra:
        p=Path(extra['path'])
        require(p.resolve().parent==(Path(info['source']['path']).parent/'_CinemaOutput').resolve() and cm.file_descriptor(p)==extra,'Selected audio edition changed.')
        extra_probe=cm.probe(c,p)
        tracks=labels.audio(extra_probe)
        require(len(tracks)==len(labels.audio(source))+1,'Wrong audio edition.')
        added=tracks[-1]
        pos=args.index('-filter_complex')
        args[pos:pos]=['-i',p]
        if sample:
            args[pos:pos]=['-ss',str(audio_at),'-t',str(audio_len)]
        args+=['-map',f"3:a:{added['number']}",'-disposition:a:'+str(added['number']),'0']
    if studio_rows is None:
        # Sample containers omit global metadata. Keep each stream's language
        # and title explicitly, including the final donor stream, in map order.
        audio=[t for t in source['streams'] if t.get('codec_type')=='audio']
        if extra:audio.append([t for t in extra_probe['streams'] if t.get('codec_type')=='audio'][-1])
        for i,stream in enumerate(audio):
            tags={k.lower():v for k,v in stream.get('tags',{}).items()}
            for field in ('language','title'):
                if tags.get(field):args.extend([f'-metadata:s:a:{i}',f'{field}={tags[field]}'])
    codec=cm.hevc_encode_args(c,backend,hdr=hdr or expand)
    if form=='fp1080':codec[codec.index('yuv420p10le')]='yuv444p10le'
    args+=codec
    if form in RASTERS:args+=['-aspect:v:0',f'{width}:{height}','-metadata:s:v:0','stereo_mode=mono']
    args+=['-r',str(rate),'-fps_mode','cfr']
    if sequential or form in RASTERS:args+=['-metadata:s:v:0','title='+FORMATS[form]]
    elif form in PLAIN:args+=['-metadata:s:v:0','stereo_mode=mono','-aspect:v:0',f'{width}:{height}']
    else:args+=['-metadata:s:v:0','stereo_mode='+mode]
    if clip is not None:args+=['-ss','0']
    args.append(out)
    print(f'[3D] Encoding {count} {float(rate):.9f}',flush=True)
    if out.name=='output.mkv' and out.parent.name.startswith('_Edition-') and not sample and studio_rows is None:
        encode_checkpoint(args)
    else:cm.run_cmd(args)
    print('[3D] Verifying MKV',flush=True)
    pj=cm.probe(c,out)
    result=cm.check_output(c,src,out,width=width,height=height,fps=rate,duration=audio_len if clip is not None else None)
    require(packet_count(c,out)==count,'3D frame count changed.')
    if form in PLAIN:verify_plain(cm.video_track(pj),width,height)
    elif not sequential:require(cm.video_track(pj).get('tags',{}).get('stereo_mode')==mode,'Missing 3D layout flag.')
    if hdr or expand:cm.verify_hdr_eyes(c,[out])
    aud=lambda data:[item for item in layout(data) if item[0][0]=='audio']
    expected=aud(source)+([aud(extra_probe)[-1]] if extra else [])
    if studio_rows is None:
        actual=aud(pj)
        require(len(expected)==len(actual),f'Audio track count changed: expected {len(expected)}, found {len(actual)}.')
        fields=('type','codec','profile','width','height','pixel format','transfer','primaries','colour','sample rate','channels','layout','language')
        mismatches=[f'track {i} {field}: {before!r} -> {after!r}'
                    for i,(a,b) in enumerate(zip(expected,actual),1)
                    for field,before,after in zip(fields,(*a[0],a[1]),(*b[0],b[1])) if before!=after]
        require(not mismatches,'Audio verification failed: '+'; '.join(mismatches))
        print(f'[Audio QC] {len(actual)} tracks match, including languages.',flush=True)
    if expected:
        packets=cm.run_cmd([cm.tool(c,'ffprobe'),'-v','error','-select_streams','a','-count_packets',
          '-show_entries','stream=nb_read_packets','-of','json',out],capture=True)
        require(all(int(t.get('nb_read_packets',0))>0 for t in json.loads(packets)['streams']),'Missing audio packets.')
    if not sample:
        if studio_rows is None:verify_subtitle_copy(c,src,out,source,pj)
        require(len(pj.get('chapters',[]))==len(source.get('chapters',[])),'Chapter count changed.')
        require(abs(duration(pj)-duration(source))<5,'Combined duration changed.')
    result.update(swap=bool(swap),hdrOrigin='artificial' if expand or (hdr and info.get('hdr_detected') is False) else 'unknown',is_hdr=hdr or expand,stereo=FORMATS[form].replace('-',' '),playback=True)
    if added:result['added_audio']=added['label']
    return result

def automatic(c,src,job,save,lossless=None):
    """Checkpoint both eyes before packing. Retry only missing playback outputs."""
    opts=settings(c)
    if job.get('recipe',{}).get('staged'):
        opts.update(auto=True,after_topaz=True,archive=False,form=job['recipe']['layout'],swap=job['recipe']['swap'])
    post=job.get('kind')=='topaz_post'
    ai=post or job.get('mode')=='topaz'
    pair=eyes(job)
    if not all(pair):raise ValueError('Both eyes must be present before automatic packaging.')
    if not (opts['after_topaz'] if ai else opts['auto']):
        job['warning']='Automatic packaging disabled. Eye files are video only. Use Create 3D MKV to add sound.'
        return
    root=src.parent/'_CinemaOutput'
    form=opts['form']
    is_hdr=cm.video_track(cm.probe(c,pair[0])).get('color_transfer')=='smpte2084'
    variants=[False,True] if job.get('hdr_experiment') and not is_hdr else [False]
    for output in job['outputs']:
        if Path(output['path']) in pair:output.update(is_hdr=is_hdr,eye=True)
    job['status']='packaging'
    job['stereo_format']=form
    save()
    forms=[form]
    if opts['archive'] and form!='full' and cm.video_track(cm.probe(c,pair[0]))['width']==3840:forms.append('full')
    for form,expand in ((f,e) for f in forms for e in variants):
        tag='HDR' if expand or is_hdr else 'SDR'
        job['packing_variant']=tag
        save()
        previous=next((o for o in job['outputs'] if o.get('playback') and o.get('stereo')==FORMATS[form].replace('-',' ') and o.get('is_hdr')==(expand or is_hdr)),None)
        if previous:
            prev=Path(previous['path'])
            require(prev.exists() and prev.stat().st_size==previous['bytes'],'Playback output changed during retry.')
            continue
        label='3D-'+FORMATS[form]+'-'+tag+('-Topaz' if ai else '')+('-SAMPLE' if job.get('sample') else '')
        out=root/f"{src.stem}__{label}-{job['id']}.mkv"
        require(not out.exists(),'Playback output already exists. Use a new revision.')
        cm.tell(f'[3D] {label} · encoding both views and copying audio into {out.name}')
        with workdir(root,'_Packing-') as td:
            tmp=Path(td)/'playback.mkv'
            result=pack(c,src,job,tmp,form,cm.encoder_backend(c,job),opts['swap'],expand,lossless)
            publish(tmp,out)
        result['path']=str(out)
        job['outputs'].append(result)
        save()
        cm.tell(f"[3D QC] Verified {result['audio_tracks']} audio tracks, {result['subtitle_tracks']} subtitles · {out}")
    job['outputs'].sort(key=lambda o:(not o.get('playback'),bool(o.get('is_hdr'))))
    job['warning']='Play the combined 3D MKV. Individual eye archives are silent.'
    if not job['outputs'][0].get('audio_tracks'):job['warning']='The source has no audio tracks.'
    job.pop('packing_variant',None)
    save()

def retention(c,src,job):
    opts=settings(c)
    root=(src.parent/'_CinemaOutput').resolve()
    playback=[o for o in job['outputs'] if o.get('playback')]
    if not playback:return
    ai=job.get('kind')=='topaz_post' or job.get('mode')=='topaz'
    if opts['replace'] and not job.get('sample'):
        # A replaceable library entry. Individual verified versions remain immutable.
        for o in playback:
            if o.get("stereo")!=FORMATS[job.get("stereo_format",opts["form"])].replace("-"," "):continue
            srcfile=Path(o['path'])
            alias=root/(src.stem+'__Current-3D-'+('HDR' if o['is_hdr'] else 'SDR')+'.mkv')
            side=alias.with_suffix('.link.json')
            try:
                if alias.exists():
                    known=Path(cm.read_json(side)['path'])
                    require(known.parent.resolve()==root and alias.samefile(known),'Unmanaged current file.')
                with workdir(root,'_Current-') as td:
                    link=Path(td)/'current.mkv'
                    os.link(srcfile,link)
                    link.replace(alias)
                    cm.write_json(side,dict(path=str(srcfile)))
            except (OSError,ValueError,KeyError) as e:cm.tell(f'[WARNING] Current link unchanged or unavailable: {e}')
    if opts['keep_eyes'] and not (ai and opts['delete_after_topaz']):return
    if not all(Path(o['path']).is_file() and Path(o['path']).stat().st_size==o['bytes'] for o in playback):return
    for o in job['outputs']:
        if not o.get('eye'):continue
        p=Path(o['path'])
        if p.parent.resolve()!=root or p.is_symlink() or not p.name.startswith(src.stem+'__') or '_eye_' not in p.name:continue
        if not p.name.endswith(job['id'].rsplit('-',1)[-1]+'.mkv'):continue
        if p.is_file() and p.stat().st_size==o.get('bytes'):
            try:p.unlink();o['removed']=True
            except OSError as exc:cm.tell(f'[WARNING] Retained {p.name}: {exc}')

def add_audio(c,target,donor,number,offset,out):
    require(not target.samefile(donor) and target.suffix.lower()==donor.suffix.lower()=='.mkv','Select two different MKVs.')
    a,b=[cm.inspect(c,x) for x in (target,donor)]
    x,y=a['ffprobe'],b['ffprobe']
    require(cm.fps_fraction(cm.video_track(x))==cm.fps_fraction(cm.video_track(y)),'Different frame rates. Align the editions first.')
    require(abs(duration(x)-duration(y))<=2,'Runtimes differ by over two seconds. Check the cuts.')
    require(abs(offset)<=2000,'Delay must be within ±2000 ms.')
    tracks=labels.audio(y,labels.supplement(c,donor))
    require(0<=number<len(tracks),'Unknown audio stream.')
    selected=tracks[number]
    if cm.tool(c,'mkvmerge',False):
        audio=[t for t in b['mkv_tracks'] if t.get('type')=='audio']
        require(len(audio)==len(tracks),'Ambiguous donor track map.')
        tid=str(audio[number]['id'])
        cm.run_cmd([cm.tool(c,'mkvmerge'),'-o',out,target,'--no-video','--no-subtitles','--no-chapters',
            '--no-attachments','--no-global-tags','--no-track-tags','--no-buttons','--audio-tracks',tid,
            '--default-track-flag',tid+':no','--sync',tid+':'+str(offset),donor])
    else:
        require(not a['mvc_detected'] and not a['hdr_detected'],'Install MKVToolNix for MVC and HDR targets.')
        cm.run_cmd([cm.tool(c,'ffmpeg'),'-nostdin','-v','error','-i',target,'-itsoffset',str(offset/1000),
            '-i',donor,'-map','0','-map','1:a:'+str(number),'-c','copy','-disposition:a:'+str(a['audio_tracks']),'0',out])
    z=cm.inspect(c,out)
    verify_picture(x,z['ffprobe'])
    require(a['mvc_detected']==z['mvc_detected'],'MVC signal was lost.')
    for typ in ('video','subtitle','audio'):
        streams=lambda p:[v for v in layout(p) if v[0][0]==typ]
        required=streams(x)+([streams(y)[number]] if typ=='audio' else [])
        require(streams(z['ffprobe'])==required,'Output differs from requested '+typ+' track layout.')
    require(len(z['ffprobe'].get('chapters',[]))==len(x.get('chapters',[])),'Chapter count changed.')
    result=cm.check_output(c,target,out)
    require(abs(duration(x)-duration(z['ffprobe']))<5,'Output duration changed.')
    copied=labels.audio(z['ffprobe'],labels.supplement(c,out))[-1]
    require(not copied['default'],'Extra audio unexpectedly marked as default.')
    result.update(is_hdr=a['hdr_detected'],added_audio=copied['label'])
    return result

def run(c,action,src,token,opt):
    root=src.parent/'_CinemaOutput';root.mkdir(exist_ok=True)
    job={'id':action+'-'+token,'kind':action,'mode':action,'status':'completed','source_analysis':{'source':cm.file_descriptor(src)},
         'created_utc':cm.now(),'options':opt}
    with workdir(root,'_Edition-') as td:
        tmp=Path(td)/'output.mkv'
        if action=='sbs':
            parent=cm.read_json(Path(opt['manifest']))
            require(parent['status']=='completed','Finish rendering both eyes first.')
            label='3D-'+FORMATS[opt['form']]
            result=pack(c,src,parent,tmp,opt['form'],opt['encoder'],opt['swap'],motion=opt.get('motion',False),topaz_rate=opt.get('topaz_rate',False),clip=opt.get('clip'))
            if parent.get('kind')=='topaz_post':parent=cm.read_json(Path(parent['source_manifest']))
            job.update(source_analysis=parent['source_analysis'],greek=parent.get('greek',{}))
            job.update(sample=parent.get('sample',0),sample_at=parent.get('sample_at',0),parent_job=opt.get('job_id') or parent['id'])
            if opt.get('clip') is not None:
                start,length=opt['clip']
                job.update(sample=length,sample_at=start,greek={})
                label+=f'-SAMPLE-{start}-{start+length}s'
        elif action=='repair':
            result=repair(c,src,opt,tmp)
            job.update(sample=opt['sample'],sample_at=opt['sample_at'],parent_job=opt['parent'])
            label='3D-'+FORMATS[opt['form']]+'-Copy'
        elif action=='audio':
            label='AddedAudio'
            result=add_audio(c,src,Path(opt['donor']),opt['number'],opt['offset'],tmp)
        else:raise ValueError('Unknown edition')
        dest=root/f'{src.stem}__{label}-{token}.mkv'
        result['path']=str(dest);job['outputs']=[result];job['updated_utc']=cm.now()
        meta=Path(td)/'done.json';cm.write_json(meta,job)
        publish(tmp,dest)
        try:publish(meta,root/(job['id']+'.manifest.json'))
        except Exception:publish(dest,tmp);raise
        print('Verified output:',dest,flush=True)

if __name__=='__main__':
    action,src,token,opt=sys.argv[1:]
    run(cm.config(cm.HERE/'config.json'),action,Path(src),token,json.loads(opt))
