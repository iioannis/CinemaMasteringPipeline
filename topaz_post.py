#!/usr/bin/env python3
"""Optional POST-master Topaz GUI handoff, separate from the main cinema pipeline.

The input is an existing completed master. No MVC re-demux, original restoration,
or prior encode is repeated. Topaz itself is operated manually; this never calls an
unsupported Topaz CLI. Output is a NEW file with immutable provenance sidecar.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import uuid
import sys
from datetime import datetime, timezone

import cinema


def utc():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def post_root(src:Path)->Path:
    return src.parent/'_CinemaDashboard'/'Topaz'


def find_candidates(src:Path)->list[tuple[Path,dict]]:
    out=src.parent/'_CinemaOutput'
    candidates=[]
    for path in out.glob('*.manifest.json'):
        try:j=cinema.read_json(path)
        except (OSError,ValueError):continue
        original=j.get('source_analysis',{}).get('source',{}).get('path','')
        if Path(original)!=src or j.get('status')!='completed' or j.get('mode') not in ('free','passthrough'):
            continue
        files=[Path(o.get('path','')) for o in j.get('outputs',[]) if o.get('path')]
        # Never use the original MVC unchanged or video with unknown outputs.
        valid=[p for p in files if p.is_file() and p!=src and p.suffix.lower()=='.mkv'
               and p.stat().st_size>1024]
        if not valid:continue
        # 3D pair or 2D only. Refuse unverified single eye as a stereo master.
        if j.get('sample',0):continue  # Post-master batch processing defaults to complete films only.
        if j.get('source_analysis',{}).get('mvc_detected'):
            left=next((p for p in valid if '_left_eye_' in p.name.lower()),None)
            right=next((p for p in valid if '_right_eye_' in p.name.lower()),None)
            if not (left and right):continue
            j['_post_inputs']=[str(left),str(right)]
        else:
            if any('is_hdr' in o for o in j['outputs']):
                valid=[p for p in valid if any(o.get('path')==str(p) and o.get('is_hdr') is False for o in j['outputs'])]
                if not valid:continue
                j['hdr_experiment']=False
            j['_post_inputs']=[str(valid[0])]
        candidates.append((path,j))
    candidates.sort(key=lambda t:t[0].stat().st_mtime,reverse=True)
    return candidates


def prior_posts(src:Path):
    result=[]
    for f in post_root(src).glob('*/job.json'):
        try:
            d=cinema.read_json(f)
            if Path(d.get('source',''))==src:result.append((f,d))
        except (OSError, ValueError):pass
    return sorted(result,key=lambda x:x[0].stat().st_mtime,reverse=True)


def prepare(c:dict,src:Path,*,allow_hdr:bool=False,repeat:bool=False,manifest:str|None=None)->dict:
    src=cinema.resolve_source(src)
    existing=prior_posts(src)
    if existing and not repeat:
        for path,j in existing:
            if j.get('status') in ('await_topaz','completed'):
                cinema.tell(f'[EXISTS] Existing Topaz post job: {path} ({j.get("status")}). Use --repeat to create a new one.')
                return j
    choices=find_candidates(src)
    if manifest:
        target=Path(manifest).resolve()
        choices=[item for item in choices if item[0].resolve()==target]
    if not choices:raise cinema.PipelineError('No verified completed FREE master with usable files for Topaz postprocessing. First complete a free master (not original MVC/DV passthrough).')
    mpath,m=choices[0]
    if m['mode']=='passthrough':raise cinema.PipelineError('Topaz postprocessing of original HDR/DV passthrough is blocked. Create an SDR/high-quality working master first.')
    inputs=[Path(p) for p in m['_post_inputs']]
    hdr=bool((m.get('hdr_experiment') and not m.get('sdr_eyes')) or m.get('source_analysis',{}).get('hdr_detected'))
    if hdr and not allow_hdr:
        raise cinema.PipelineError('Input is experimental HDR/PQ. Topaz may alter luminance and HDR metadata. Re-run with --allow-hdr ONLY if you intend to verify HDR colour and transfer after export.')
    # Full content validation before recording a handoff, without generating giant intermediates.
    finfo=[]
    for p in inputs:
        pj=cinema.probe(c,p)
        v=cinema.video_track(pj)
        if hdr and (v.get('color_transfer')!='smpte2084' or v.get('color_primaries')!='bt2020'):
            raise cinema.PipelineError(f'HDR source metadata is inconsistent: {p}')
        finfo.append({'path':str(p),'width':int(v.get('width') or 0),'height':int(v.get('height') or 0),
                      'fps':str(cinema.fps_fraction(v)),
                      'duration':float(pj.get('format',{}).get('duration',0) or 0),
                      'hdr':hdr,'color_transfer':v.get('color_transfer','unknown'),
                      'color_primaries':v.get('color_primaries','unknown'),
                      'color_space':v.get('color_space','unknown'),
                      'bytes':p.stat().st_size})
    if len(finfo)==2 and any(finfo[0][k]!=finfo[1][k] for k in ('width','height','fps')):
        raise cinema.PipelineError('Left/right eye masters do not have matching resolution and FPS.')
    ident='topazpost-'+uuid.uuid4().hex[:12]
    root=post_root(src)/ident
    root.mkdir(parents=True,exist_ok=False)
    expected=[str(root/f'topaz_out_{eye}.mkv') for eye in (('left','right') if len(inputs)==2 else ('2d',))]
    job={'id':ident,'kind':'topaz_post','source':str(src),'source_manifest':str(mpath),
         'inputs':finfo,'expected_outputs':expected,'status':'await_topaz','hdr':hdr,
         'created_utc':utc(),'updated_utc':utc(),'encoder':c.get('encoder',{}).get('backend','x265'),
         'topaz_completed':False,'outputs':[],'logs':str(root/'process.log')}
    if len(inputs)==2:
        job.update(hdr_experiment=m.get('hdr_experiment',False),hdr_profile=m.get('hdr_profile','conservative'),
                   sdr_eyes=not hdr,sample=0)
    cinema.write_json(root/'job.json',job)
    lines=['TOPAZ — POST-MASTER HANDOFF','',
           'No source extraction, restoration or 4K rendering is repeated.',
           'Import the following EXISTING completed video(s) into the Topaz GUI:',*['  '+str(p) for p in inputs],
           '', 'Export using the SAME frame rate and frame count, no trimming. For 3D, identical model/settings for both eyes.',
           'Recommended export: FFV1 in MKV, matching input resolution (lossless Topaz output).',
           'Expected Topaz export filenames (use exactly these):', *['  '+p for p in expected],
           '', 'Return to Cinema Dashboard and click Finalise Topaz once exports have finished.',
           'Topaz is NOT launched or automated by this application.']
    if hdr:
        lines += ['', 'HDR WARNING: Input is a PQ HDR10 EXPERIMENT. Topaz must preserve PQ/BT.2020.',
                  'The pipeline refuses HDR outputs without proper PQ/BT.2020 signalling. Even properly tagged HDR must be visually checked.']
    (root/'TOPAZ_HANDOFF.txt').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    cinema.tell('[TOPAZ] Prepared a post-master GUI handoff: '+str(root/'TOPAZ_HANDOFF.txt'))
    cinema.tell('[TOPAZ] No preceding processing was repeated.')
    return job


def resume(c:dict,job_file:Path)->dict:
    path=job_file.resolve()
    if path.name!='job.json' or path.parent.parent.name!='Topaz':
        raise cinema.PipelineError('Not a dashboard Topaz postprocessing job')
    job=cinema.read_json(path)
    if job.get('kind')!='topaz_post':raise cinema.PipelineError('Not a post-Topaz job')
    if job['status']=='completed':
        cinema.tell('[SKIP] Topaz job already completed: '+job['id']);return job
    inputs=job['inputs']; exports=[Path(p) for p in job['expected_outputs']]
    if not all(p.is_file() and p.stat().st_size>1024 for p in exports):
        raise cinema.PipelineError('Topaz exports are missing or empty. Check TOPAZ_HANDOFF.txt. No previous stages were repeated.')
    src=Path(job['source'])
    if not src.is_file():raise cinema.PipelineError(f'Original source missing: {src}')
    for inp,p in zip(inputs,exports):
        pj=cinema.probe(c,p)
        v=cinema.video_track(pj)
        w,h=int(v.get('width') or 0),int(v.get('height') or 0)
        if (w,h)!=(inp['width'],inp['height']):
            raise cinema.PipelineError(f'Topaz changed geometry for {p.name}: {w}x{h}, expected {inp["width"]}x{inp["height"]}')
        if abs(float(cinema.fps_fraction(v))-float(cinema.Fraction(inp['fps'])))>.07:
            raise cinema.PipelineError(f'Topaz changed frame rate for {p.name}')
        duration=float(pj.get('format',{}).get('duration',0) or 0)
        if inp['duration'] and abs(duration-inp['duration'])>max(.7,inp['duration']*.002):
            raise cinema.PipelineError(f'Topaz changed duration for {p.name}')
        if job['hdr'] and not (v.get('color_transfer')=='smpte2084' and v.get('color_primaries')=='bt2020' and v.get('color_space')=='bt2020nc'):
            raise cinema.PipelineError('Topaz HDR output lacks verified PQ/BT.2020 signalling: '+str(p))
    prior=job.get('outputs',[])
    job['status']='encoding';job['updated_utc']=utc();cinema.write_json(path,job)
    root=path.parent; log=root/'process.log'
    outputs=[]
    for i,(inp,p) in enumerate(zip(inputs,exports)):
        suffix=('left_eye' if i==0 else 'right_eye') if len(exports)==2 else '2d'
        hdrpart='HDR10_experiment' if job['hdr'] else 'SDR'
        final=src.parent/'_CinemaOutput'/f'{src.stem}__Topaz-Post_{hdrpart}_{suffix}_{job["id"]}.mkv'
        temp=root/f'encoded_{suffix}.mkv'
        if final.exists():
            # Resume interrupted finalisation without re-encoding an already
            # validated earlier eye. Final names are unique per Topaz job.
            reuse=cinema.check_output(c,src,final,width=inp['width'],height=inp['height'],
                fps=cinema.Fraction(inp['fps']),duration=inp['duration'] or None)
            outputs.append(reuse)
            cinema.tell('[REUSE] Already finalised Topaz output: '+str(final))
            continue
        if temp.exists():
            cinema.check_output(c,src,temp,width=inp['width'],height=inp['height'],fps=cinema.Fraction(inp['fps']))
        else:
            args=[cinema.tool(c,'ffmpeg'),'-hide_banner','-nostdin','-y','-loglevel','warning','-i',str(p),'-map','0:v:0','-an','-sn']
            args+=cinema.hevc_encode_args(c,job['encoder'],hdr=job['hdr'])
            args+=['-f','matroska',str(temp)]
            cinema.control.partial(temp)
            cinema.run_cmd(args,log)
        cinema.check_output(c,src,temp,width=inp['width'],height=inp['height'],
                            fps=cinema.Fraction(inp['fps']),duration=inp['duration'] or None)
        if job['hdr']:
            o=cinema.video_track(cinema.probe(c,temp))
            if not (o.get('color_transfer')=='smpte2084' and o.get('color_primaries')=='bt2020'):
                raise cinema.PipelineError(f'Encoded HDR output lost PQ metadata: {temp}')
        # For a 2D full-length movie, restore ORIGINAL audio/subs/chapters with mkvmerge.
        # For stereoscopic archives, retain two independent video-only eyes: there is
        # no standard confirmed 4K HDR frame-packed playback container for the Titan.
        publish=temp
        if len(exports)==1:
            muxed=root/f'muxed_{suffix}.PART.mkv'
            if not muxed.exists():cinema.mux_final(c,src,temp,None,muxed,log)
            original=cinema.probe(c,src)
            n_audio=sum(x.get('codec_type')=='audio' for x in original.get('streams',[]))
            n_sub=sum(x.get('codec_type')=='subtitle' for x in original.get('streams',[]))
            cinema.check_output(c,src,muxed,width=inp['width'],height=inp['height'],
                 fps=cinema.Fraction(inp['fps']),duration=inp['duration'] or None,
                 expect_audio=n_audio,expect_subs=n_sub)
            publish=muxed
        result=cinema.check_output(c,src,publish,width=inp['width'],height=inp['height'],
                                   fps=cinema.Fraction(inp['fps']),duration=inp['duration'] or None)
        final.parent.mkdir(parents=True,exist_ok=True)
        publish.replace(final)
        result['path']=str(final);outputs.append(result)
        cinema.write_json(final.with_suffix('.cinema.json'),{'source':str(src),'topaz_ai':True,
            'stage':'post_master','topaz_job':job['id'],'hdr_experiment':job['hdr'],
            'input_path':inp['path'],'created_utc':utc(),'video_only':len(exports)>1,
            'warning':'Visual review required; no machine QC guarantees artistic quality.'})
    if len(outputs)==2:cinema.stereo_qc(c,Path(outputs[0]['path']),Path(outputs[1]['path']),0)
    job['outputs']=outputs+[o for o in prior if o.get('playback')]
    job['updated_utc']=utc()
    job['warning']=('Topaz applied to a PRIOR compressed master, not original lossless frames. '
                    + ('Outputs are video-only left/right eyes; original 3D MKV still needed for playback.' if len(exports)>1
                       else 'Original audio and subtitles were remuxed into this 2D master.'))
    if len(outputs)==2:
        import editions
        editions.automatic(c,src,job,lambda:cinema.write_json(path,job),exports)
    job.update(status='completed',topaz_completed=True,updated_utc=utc())
    cinema.write_json(path,job)
    if len(outputs)==2:
        editions.retention(c,src,job)
        cinema.write_json(path,job)
    cinema.write_json(src.parent/'_CinemaOutput'/(job['id']+'.manifest.json'),job)
    cinema.tell('[COMPLETE] Topaz post-master validated. Original and previous masters untouched.')
    # Keep exported intermediates for manual cleanup. Users can opt to delete once QC passes.
    return job


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--config',type=Path,default=cinema.HERE/'config.json')
    sp=ap.add_subparsers(dest='command',required=True)
    pr=sp.add_parser('prepare');pr.add_argument('--source',required=True)
    pr.add_argument('--allow-hdr',action='store_true');pr.add_argument('--repeat',action='store_true')
    pr.add_argument('--manifest')
    res=sp.add_parser('resume');res.add_argument('--job-file',required=True,type=Path)
    a=ap.parse_args()
    c=cinema.config(a.config)
    if a.command=='prepare':prepare(c,Path(a.source),allow_hdr=a.allow_hdr,repeat=a.repeat,manifest=a.manifest)
    else:resume(c,a.job_file)

if __name__=='__main__':
    try:main()
    except (cinema.PipelineError,OSError,ValueError) as e:
        print('[ERROR] '+str(e),file=sys.stderr);sys.exit(1)
