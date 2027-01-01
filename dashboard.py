#!/usr/bin/env python3
"""Cinema Mastering Studio — local, dependency-free library/queue/dashboard.

Starts the EXISTING cinema.py command-line engine as a child process. Observes older
v0.4/0.5 jobs read-only. Does not attach to, terminate, or alter existing jobs.
Only binds loopback by default. No Topaz API, no paid/cloud services.
"""
from __future__ import annotations
import argparse
import output_history
import restoration
import source_review
import contextlib
from datetime import datetime, timezone
import math
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import threading
import time
from typing import Any
from urllib.parse import urlparse, parse_qs
import uuid
import webbrowser

import cinema
import studio, projects, catalogue
import topaz_post
import film_tools
import media_labels
import editions
import subtitle_manager as sm

HERE=Path(__file__).resolve().parent
APP_DIR=HERE/'dashboard-data'
APP_DIR.mkdir(parents=True,exist_ok=True)
QUEUE_PATH=APP_DIR/'queue.json'
CACHE_PATH=APP_DIR/'metadata_cache.json'
ASSET_DIR=HERE/'ui'
VIDEO_EXTS={'.mkv','.mp4','.avi','.mov','.m4v','.vob','.mpg','.mpeg'}
EXCLUDED_DIRS={'_MasteringWork','_CinemaWork','_CinemaOutput','_CinemaCache','_CinemaDashboard','_Subtitles',
               'topaz_input','topaz_output','$RECYCLE.BIN','System Volume Information'}
FRAME_RE=re.compile(r'Frame:\s*(\d+)\s*/\s*(\d+)\s*\(\s*([\d.]+)\s*fps\s*\)',re.I)
FFMPEG_FRAME=re.compile(r'frame=\s*(\d+).*?fps=\s*([\d.]+)',re.I)
ALLOWED_PRESETS={'ultrafast','superfast','veryfast','faster','fast','medium','slow','slower','veryslow'}


def utc():return datetime.now(timezone.utc).isoformat(timespec='seconds')
def uid(path):return hashlib.sha256(str(path).casefold().encode('utf-8')).hexdigest()[:16]
def safe_json(path,default):
    try:return json.loads(path.read_text(encoding='utf-8'))
    except (OSError,ValueError,TypeError):return default

def tail(path:Path,max_bytes=120_000,max_lines=200):
    if not path.is_file():return []
    try:
        with path.open('rb') as f:
            f.seek(0,2);size=f.tell();f.seek(max(0,size-max_bytes))
            b=f.read()
        rows=b.decode('utf-8',errors='replace').replace('\r','\n').splitlines()
        return rows[-max_lines:]
    except OSError:return []

def compact_job(job:dict,root:Path|None=None)->dict:
    info=job.get('source_analysis',{})
    pair=editions.eyes(job)
    if any(o.get('removed') for o in job.get('outputs',[])):pair=[None,None]
    playback=any(o.get('playback') for o in job.get('outputs',[]))
    plan=job.get('plan',{})
    checkpoints={key:ds for key,ds in job.get('checkpoints',{}).items() if restoration.available(Path(info.get('source',{}).get('path','')),ds)}
    return {'picture_stage':job.get('picture_stage','restore'),'checkpoints':checkpoints,'picture_only':job.get('picture_only',False),'recipe':job.get('recipe'),'retained':restoration.available(Path(info.get('source',{}).get('path','')),job.get('restored',[])),
            'master_gib':round(sum(d['size'] for d in job.get('restored',[]))/1024**3,2),
            'source_manifest':job.get('source_manifest'),'parent':job.get('parent_job'),'form':plan.get('form') if plan.get('view')=='stereo' and plan.get('size')!='native' else job.get('options',{}).get('form',job.get('stereo_format')),
            'pair_manifest':job.get('options',{}).get('manifest') if job.get('kind')=='sbs' else None,
            'view':plan.get('view'),'base_path':plan.get('base',{}).get('path'),
            'pair_paths':[x['path'] for x in plan.get('pair',[])],
            'branch':job.get('plan',{}).get('label'),'has_playback':playback,'sdr_eyes':job.get('sdr_eyes',False),'stereo_format':job.get('stereo_format'),
            'packing_variant':job.get('packing_variant'),'eye_width':next((o.get('width') for o in job.get('outputs',[]) if '_left_eye' in Path(o.get('path','')).name.lower()),None) if all(pair) else None,'has_pair':all(pair),'id':job.get('id',''),'kind':job.get('kind','pipeline'),
            'mode':job.get('mode','topaz' if job.get('kind')=='topaz_post' else 'unknown'),
            'status':job.get('status','unknown'),'encoder':job.get('encoder',''),
            'resolution':job.get('resolution',''),'hdr_experiment':bool(job.get('hdr_experiment') or job.get('hdr')),
            'hdr_only':job.get('hdr_only',False),'hdr_profile':job.get('hdr_profile','conservative'),'extra_audio':bool(job.get('audio_edition')),'revision':job.get('revision',''),'sample_at':job.get('sample_at',0),'sample':job.get('sample',0), 'created_utc':job.get('created_utc'),
            'updated_utc':job.get('updated_utc'),
            'topaz_completed':bool(job.get('topaz_completed')),
            'mvc_detected':bool(info.get('mvc_detected')),
            'skip_greek':job.get('skip_greek',False),'cadence':job.get('cadence','auto'),
            'source_kind':info.get('kind'),'greek_status':job.get('greek',{}).get('status','skipped_by_user' if job.get('kind')=='sbs' and playback else None),'greek_default':job.get('greek',{}).get('default'),
            'topaz_input':job.get('topaz_input') or [i.get('path') for i in job.get('inputs',[])],
            'topaz_expected':job.get('topaz_expected') or job.get('expected_outputs',[]),
            'warning':job.get('warning'),
            'notes':job.get('notes',[])[-2:] if isinstance(job.get('notes'),list) else [],
            'job_file':str(root) if root else '',
            'outputs':job.get('outputs',[])}


def collect_jobs(src:Path,scratch=None)->list[dict]:
    import scratch as ssd
    files=list(ssd.job_files(src))
    paths=[src.parent/'_MasteringWork',src.parent/'_CinemaOutput',topaz_post.post_root(src)]
    for root in paths:
        if root.name=='_MasteringWork': files.extend(root.glob('*/job.json'))
        elif root.name=='_CinemaOutput':files.extend(root.glob('*.manifest.json'))
        else:files.extend(root.glob('*/job.json'))
    if scratch:
        prefix=hashlib.sha256(str(src.resolve()).encode('utf-8')).hexdigest()[:9]
        files.extend(Path(scratch).glob(prefix+'-*/job.json'))
    chosen={}
    for file in files:
        try:j=cinema.read_json(file)
        except (OSError,ValueError):continue
        original=j.get('source_analysis',{}).get('source',{}).get('path') or j.get('source','')
        if not original or str(Path(original)).casefold()!=str(src).casefold():continue
        id_=j.get('id')
        if not id_:continue
        old=chosen.get(id_)
        score=(2 if j.get('status')=='completed' else 1, file.stat().st_mtime)
        if old is None or score>old[0]:chosen[id_]=(score,compact_job(j,file))
    return sorted((v[1] for v in chosen.values()),key=lambda j:(j.get('updated_utc') or j.get('created_utc') or ''),reverse=True)


def classify_output(p:Path,j:dict)->dict:
    nm=p.name.lower()
    generated_post=j.get('kind')=='topaz_post'
    post2d=generated_post and len(j.get('topaz_input') or [])==1 and j.get('status')=='completed'
    matching=next((v for v in j.get('outputs',[]) if v.get('path')==str(p)),{})
    has_8k=int(matching.get('width') or 0)>=7680 and int(matching.get('height') or 0)>=4320
    has_4k=not has_8k and (int(matching.get('width') or 0)>=3840 if matching.get('width') is not None else '4k' in nm)
    passthrough=(j.get('mode')=='passthrough' and not generated_post)
    source_info=j.get('source_analysis',{})
    hdr=bool(j.get('hdr_experiment') or (generated_post and j.get('hdr')) or
             (passthrough and source_info.get('hdr_detected')))
    hdr=matching.get('is_hdr',hdr)
    topaz=(j.get('topaz_completed') or generated_post or j.get('mode')=='topaz') and j.get('status')=='completed'
    dv=bool(matching.get('is_dv') or (passthrough and source_info.get('dolby_vision_detected')))
    return {'width':matching.get('width'),'height':matching.get('height'),'subtitle_count':matching.get('subtitle_tracks'),'languages':matching.get('languages',[]),'embedded_greek':bool(any(code in cinema.GREEK for code in matching.get('languages',[])) or j.get('kind')=='subtitle_remux' or (j.get('greek_status')=='external' and matching.get('subtitle_tracks') and not j.get('sample'))),'playback':post2d or matching.get('playback',False),'audio_count':matching.get('audio_tracks'),'revision':j.get('revision',''),'sample':j.get('sample',0),'sample_at':j.get('sample_at',0),'name':p.name,'path':str(p),'bytes':p.stat().st_size,'size_gb':round(p.stat().st_size/1024**3,2),
            'is_8k':has_8k,'stereo':matching.get('stereo'),'swap':matching.get('swap',j.get('options',{}).get('swap')),'hdrOrigin':matching.get('hdrOrigin'),'added_audio':matching.get('added_audio'),'is_4k':has_4k,'is_hdr':hdr,'hdr_kind':('SDR→HDR experiment' if hdr and j.get('hdr_experiment') else
                                                'Original HDR preserved' if passthrough and hdr else
                                                'Topaz HDR experiment' if generated_post and hdr else None),
            'is_dv':dv,'is_topaz':topaz,'is_stereo_eye':'_eye_' in nm,
            'video_only':(not post2d and 'audio_tracks' in next((o for o in j.get('outputs',[]) if o.get('path')==str(p)),{}) and
                            next((o.get('audio_tracks') for o in j.get('outputs',[]) if o.get('path')==str(p)),0)==0)
                           or '_eye_' in nm,'verified':True,'job_id':j.get('id')}


def source_summary(src:Path,meta:dict|None,scanning:bool=False,scratch=None)->dict:
    jobs=collect_jobs(src,scratch)
    verified=[];seen=set();history=[];records=output_history.read(src);tracked=set()
    for job in jobs:
        if job['status']!='completed':continue
        for o in job.get('outputs',[]):
            path=Path(o.get('path',''))
            if path not in tracked:
                row=output_history.inspect(src,job,o,records)
                if row:
                    tracked.add(path);history.append(row)
                    if row['is_stereo_eye'] and row['missing']:job['has_pair']=False
            if path==src or path in seen or not path.is_file() or path.suffix.lower() not in VIDEO_EXTS or path.stat().st_size<1024:continue
            if o.get('bytes') and path.stat().st_size!=o['bytes']:continue
            seen.add(path);verified.append(classify_output(path,job))
    # Discover untracked outputs, label UNVERIFIED instead of incorrectly saying processed.
    raw=[]
    for p in (src.parent/'_CinemaOutput').glob('*.mkv'):
        if p in seen or p.stat().st_size<1024:continue
        # When several different source MKVs share a folder, only match this stem.
        if not p.name.lower().startswith(src.stem.lower()):continue
        nm=p.name.lower()
        raw.append({'name':p.name,'path':str(p),'bytes':p.stat().st_size,
                    'size_gb':round(p.stat().st_size/1024**3,2),'is_4k':'4k' in nm,
                    'is_hdr':'hdr' in nm,'hdr_kind':'Unverified filename hint' if 'hdr' in nm else None,
                    'is_dv':False,'is_topaz':False,'is_stereo_eye':'_eye_' in nm,
                    'video_only':'_eye_' in nm,'verified':False,'job_id':None})
    owners={str(o['path']).casefold():o['job_id'] for o in history+verified}
    for j in jobs:
        upstream=j['pair_paths'] or ([j['base_path']] if j['base_path'] else [])
        if upstream and not j.get('parent'):
            parents={owners.get(path.casefold()) for path in upstream}
            if len(parents)==1 and None not in parents:j['parent']=parents.pop()
    outputs=sorted(verified+raw,key=lambda o:not o.get('playback'))
    playable=any(not o.get('sample') and not o.get('video_only') and not o.get('is_stereo_eye') and (o.get('playback') or not any(j['id']==o['job_id'] and j.get('mvc_detected') and j['mode']!='passthrough' for j in jobs)) for o in verified)
    processed=playable or any(j["status"]=="completed" and j["kind"]=="pipeline" and not j.get("picture_only") and not j.get("sample") for j in jobs)
    topaz_done=any(o.get('is_topaz') and o.get('verified') for o in verified)
    awaiting_topaz=any(j['status']=='await_topaz' for j in jobs)
    awaiting_greek=any(j['status']=='await_greek' for j in jobs)
    running_external=any(j['status'] not in ('completed','await_topaz','await_greek') for j in jobs)
    srcm=meta or {}
    return {'id':uid(src),'title':src.stem,'folder':str(src.parent),'path':str(src),
            'ext':src.suffix.lower(),'size_gb':round(src.stat().st_size/1024**3,2),
            'assessment':source_review.assess(srcm),'meta':srcm,'meta_pending':not bool(meta),'jobs':jobs,'outputs':outputs,'history':history,
            'processed':processed,'playable':playable,'topaz_done':topaz_done,'awaiting_topaz':awaiting_topaz,
            'awaiting_greek':awaiting_greek,'has_jobs_in_progress':running_external,
            'is_8k':any(o.get('is_8k') and o['verified'] for o in outputs),
            'is_4k':any(o['is_4k'] and o['verified'] for o in outputs),
            'is_hdr':any(o['is_hdr'] and o['verified'] for o in outputs),
            'is_dv':bool(srcm.get('dolby_vision_detected')),
            'source_hdr':bool(srcm.get('hdr_detected')),
            'source_3d':bool(srcm.get('stereo') or srcm.get('mvc_detected')) or any(j.get('mvc_detected') for j in jobs)
               or ('3d' in src.stem.lower() and not srcm),
            'source_type':srcm.get('source_type','pending')}


def subtitle_inventory(pj):
    result=[]
    for st in pj.get('streams',[]):
        if st.get('codec_type')!='subtitle':continue
        tags=st.get('tags',{})
        code=tags.get('language','und').lower().replace('_','-').split('-')[0]
        if code in cinema.GREEK:code='el'
        elif code=='eng':code='en'
        result.append(dict(code=code,title=tags.get('title',''),codec=st.get('codec_name',''),forced=bool(st.get('disposition',{}).get('forced'))))
    return result

def media_meta(c:dict,src:Path)->dict:
    pj=cinema.probe(c,src)
    v=cinema.video_track(pj)
    transfer=v.get('color_transfer','unknown')
    dv=cinema.is_dv(pj)
    extra=media_labels.supplement(c,src)
    stereo=media_labels.stereo(c,src,pj,extra)
    return {'subs':subtitle_inventory(pj),'audio':media_labels.audio(pj,extra),'stereo':stereo,'width':int(v.get('width') or 0),'height':int(v.get('height') or 0),
            'fps':v.get('avg_frame_rate') or v.get('r_frame_rate'),
            'codec':v.get('codec_name','unknown'),'pix_fmt':v.get('pix_fmt','unknown'),
            'duration_seconds':float(pj.get('format',{}).get('duration',0) or 0),
            'audio_tracks':sum(x.get('codec_type')=='audio' for x in pj.get('streams',[])),
            'subtitle_tracks':sum(x.get('codec_type')=='subtitle' for x in pj.get('streams',[])),
            'dolby_vision_detected':dv,'hdr_detected':transfer in ('smpte2084','arib-std-b67') or dv,
            'colour_transfer':transfer,'colour_primaries':v.get('color_primaries','unknown'),
            'source_type':('8K' if int(v.get('width') or 0)>=7680 and int(v.get('height') or 0)>=4320 else 'UHD' if int(v.get('width') or 0)>=3840 else
                           'DVD / SD' if int(v.get('width') or 0)<=1024 else 'HD / Blu-ray'),
            'mvc_detected':stereo=='MVC 3D',
            'error':None}


def read_eye_progress(work:Path)->dict:
    details=[]
    for eye in (0,1):
        p=work/f'stereo_eye{eye}.log'
        if not p.exists():continue
        t=tail(p,96_000,300)
        progress=None
        for line in reversed(t):
            m=FRAME_RE.search(line)
            if m:
                progress={'current':int(m.group(1)),'total':int(m.group(2)),
                          'fps':float(m.group(3)),'eye':eye,'mtime':p.stat().st_mtime}
                break
        if progress:details.append(progress)
    if not details:return {}
    result={'eyes':details}
    # right-eye processing is only meaningful after right log has begun.
    current=max(details,key=lambda a:a['eye'])
    n=current['total']; done=max(0,min(current['current'],n));speed=current['fps']
    base=20.0 if current['eye']==0 else 57.0
    portion=37.0*(done/n) if n else 0
    result['overall_percent']=round(min(96.0,base+portion),1)
    result['stage']='left' if current['eye']==0 else 'right'
    result['frame']=done;result['frames_total']=n;result['fps']=speed
    if speed>0:
        remaining=(n-done)+(n if current['eye']==0 else 0)
        result['eta_seconds']=int(remaining/speed)
        result['eta_is_estimate']=True
    result['last_progress_utc']=datetime.fromtimestamp(current['mtime'],timezone.utc).isoformat()
    result['stalled_warning']=time.time()-current['mtime']>600
    return result


def packing_progress(task,line,metrics):
    """Update the active packing task from complete FFmpeg progress blocks."""
    line=line.strip()
    if line.startswith('[3D] '):
        stage=line[5:]
        if stage.startswith('Encoding '):
            _,frames,rate=stage.split()
            metrics.update(total=int(frames),rate=float(rate))
            stage='Encoding 3D MKV'
        task.update(message=stage,packing={'stage':stage})
        return
    if not metrics.get('total'):return
    key,_,value=line.partition('=')
    if key in ('frame','fps','speed'):
        try:n=float(value.strip().rstrip('x'))
        except ValueError:n=0
        metrics[key]=n if math.isfinite(n) and n>0 else 0
    if key!='progress':return
    if value=='end':
        task.update(message='Finalising MKV',packing={'stage':'Finalising MKV'})
        metrics.clear()
        return
    frames=metrics.get('frame',0)
    total=metrics['total']
    speed=metrics.get('speed',0)
    fps=metrics.get('fps',0)
    rate=metrics['rate']
    p=dict(stage='Encoding 3D MKV',frame=int(frames),total=total,fps=fps,
           overall_percent=min(99.9,round(100*frames/total,1)),
           speed=f'{speed:g}×' if speed else '')
    if frames and (fps or speed):
        p['eta_seconds']=math.ceil(max(0,total-frames)/(fps or speed*rate))
    task['packing']=p

def read_ffmpeg_progress(work:Path,duration_seconds:float)->dict:
    """Best-effort 2D FFmpeg progress from -progress pipe:2, never invented."""
    lines=tail(work/'process.log',130000,500)
    t=None;speed=None
    for line in reversed(lines):
        if line.startswith('out_time=') and t is None:
            raw=line.split('=',1)[1]
            parts=raw.split(':')
            try:t=float(parts[0])*3600+float(parts[1])*60+float(parts[2])
            except (ValueError,IndexError):pass
        if line.startswith('speed=') and speed is None:
            try:speed=float(line.split('=',1)[1].rstrip('x'))
            except ValueError:pass
        if t is not None and speed is not None:break
    if t is None or not duration_seconds or duration_seconds<=0:return {}
    result={'stage':'video','overall_percent':round(12+min(1.0,t/duration_seconds)*78,1),
            'processed_video_seconds':round(t,1),'video_duration_seconds':round(duration_seconds,1),
            'speed_x':speed}
    if speed and speed>0:result['eta_seconds']=int(max(0,duration_seconds-t)/speed)
    return result

def active_status(movie:dict,job:dict|None=None)->dict:
    job=job or (movie['jobs'][0] if movie['jobs'] else None)
    if not job:return {'stage':'not_started','overall_percent':0,'status':'not_started'}
    status=job.get('status','unknown')
    if status=='completed':return {'stage':'complete','overall_percent':100,'status':status}
    if status=='packaging':return {'stage':'3D MKV','status':'packaging','overall_percent':None,'eta_seconds':None}
    if status=='await_topaz':return {'stage':'topaz','overall_percent':65,'status':status,'eta_seconds':None}
    if status=='await_greek':return {'stage':'subtitles','overall_percent':8,'status':status,'eta_seconds':None}
    root=Path(job.get('job_file','')).parent
    progress={} if job.get('picture_stage','restore')!='restore' else read_eye_progress(root)
    if progress:return {'status':status,**progress}
    if job.get('kind')!='topaz_post':
        total=float((movie.get('meta') or {}).get('duration_seconds') or 0)
        sample=float(job.get('sample') or 0)
        if sample:total=sample
        progress=read_ffmpeg_progress(root,total)
        if progress:return {'status':status,**progress}
    # When no progress metrics exist, report unknown rather than inventing a percent.
    return {'stage':'running_unmeasured','overall_percent':None,'status':status,'eta_seconds':None}


def stage_flow(movie:dict,job:dict|None=None)->list[dict]:
    job=job or (movie['jobs'][0] if movie['jobs'] else None)
    if job and (job.get('recipe') or {}).get('staged'):
        import stages
        r=job['recipe'];order=stages.ORDER
        active=order.index(job.get('picture_stage','restore'))
        end=order.index(r['stop']);done=job['status']=='completed'
        labels=['Restore & Upscale','Finishing','HDR processing','Motion processing','Create 3D MKV' if job.get('mvc_detected') else 'Create 2D MKV']
        rows=[dict(id='probe',label='Decode & analyse',tool='Source',state='done')]
        for i,k in enumerate(order):
            state='pending' if i>end else 'done' if done or i<active else 'pending' if i>active else 'waiting' if job['status']=='await_topaz' else 'active'
            if state=='done' and (k=='finish' and not r.get('topaz_finish') and not any(r[t] for t in restoration.POST) or k=='hdr' and not job['hdr_experiment'] or k=='motion' and r['rate']=='source'):state='skipped'
            rows.append(dict(id=k,label=labels[i],state=state,tool=r['model'] if not i else 'Picture'))
        for k,name in [('mux','Audio & mux'),('qc','Verify'),('subs','Subtitles')]:
            rows.append(dict(id=k,label=name,tool='Output',state='done' if done and end==4 and k!='subs' else 'pending'))
        return rows
    if not job and not movie.get('source_3d'):
        return [dict(id=k,label=l,tool=t,state='pending') for k,l,t in [
            ('source','Source','Original file'),('probe','Inspect','FFprobe'),
            ('restore','Prepare / upscale','FFmpeg'),('mux','Create MKV','Audio & mux'),
            ('qc','Validate','FFprobe'),('subs','Subtitles','Optional')]]
    if not job:
        return [{'id':k,'label':l,'tool':t,'state':'pending'} for k,l,t in [
          ('source','Source','Python'),('probe','Inspect','FFprobe'),('subs','Subtitles','MKVToolNix'),
          ('demux','MVC / cadence','tsMuxeR'),('stereo','Stereo QC','VapourSynth'),
          ('left','Left eye','FFmpeg'),('right','Right eye','FFmpeg'),('hdr','HDR / colour','libplacebo'),
          ('topaz','Topaz AI','Optional'),('qc','Validate','FFprobe')]]
    status=job['status']
    if job.get('kind')=='edition':
        return [dict(id=k,label=l,tool=t,state='done',action='plan') for k,l,t in [('source','Source','Verified'),('render',job['mode'],job['encoder']),('tracks','Audio + subtitles','Track selection'),('mux','Assembly','Matroska'),('qc','Playback verified','FFprobe')]]
    if job.get('kind') in ('sbs','audio','repair'):
        if job['kind']=='sbs' and not job.get('sample') and job.get('greek_status')=='skipped_by_user':
            return [dict(id='mux',label='Create 3D MKV',state='done',tool='FFmpeg'),dict(id='subs',label='Subtitles',tool='MKVToolNix',state='skipped',action='greek'),dict(id='qc',label='Validate',state='done',tool='FFprobe')]
        label='Create 3D MKV' if job['kind']=='sbs' else 'Add soundtrack'
        return [dict(id=k,label=l,tool=t,state='done') for k,l,t in [('source','Source','Original MKV'),('mux',label,'FFmpeg / MKVToolNix'),('qc','Validate','FFprobe')]]
    if job.get('kind')=='subtitle_remux':
        return [dict(id=k,label=l,tool=t,state='done') for k,l,t in [
            ('source','Existing film','Validated input'),('subs','Subtitles','SRT'),
            ('mux','Remux','Stream copy'),('qc','Validate','FFprobe')]]
    if job.get('kind')=='topaz_post':
        stages=[('source','Master input','Validated master'),('handoff','Topaz handoff','File-based'),
                ('topaz','Topaz GUI','Manual export'),('encode','Final HEVC','FFmpeg'),('qc','QC & provenance','FFprobe')]
        if status=='completed':states=['done']*len(stages)
        elif status=='await_topaz':states=['done','done','waiting','pending','pending']
        elif status=='encoding':states=['done','done','done','active','pending']
        else:states=['done','done','waiting','pending','pending']
        if status=='packaging':states=['done']*4+['pending']
        items=[{'id':a,'label':b,'tool':c,'state':states[i]} for i,(a,b,c) in enumerate(stages)]
        if job.get('has_pair') or len(job.get('topaz_expected',[]))==2:
            items.insert(-1,dict(id='hdr',label='HDR expansion',tool='After Topaz',state='skipped' if not job.get('hdr_experiment') else 'done' if status=='completed' else 'active' if job.get('packing_variant')=='HDR' else 'pending'))
            items.insert(-1,dict(id='sbs',label='3D MKV + audio',tool='FFmpeg',state='done' if job.get('has_playback') and status=='completed' else 'active' if status=='packaging' else 'skipped' if status=='completed' else 'pending'))
        else:
            state='done' if status=='completed' else 'pending'
            items.insert(-1,dict(id='mux',label='Audio & mux',tool='MKVToolNix',state=state))
            items.append(dict(id='subs',label='Subtitles',tool='Edit verified MKV',state=state if any(o.get('subtitle_tracks') for o in job.get('outputs',[])) else 'skipped' if status=='completed' else 'pending'))
        return items
    stereo=job.get('mvc_detected',movie.get('source_3d'))
    if stereo:
        res=job.get('resolution','4k').upper()
        stages=[('source','Source','Original MKV'),('probe','Inspect','FFprobe / tsMuxeR'),
                ('subs','Subtitles','MKVToolNix / manual'),('demux','MVC cache','tsMuxeR'),
                ('stereo','Stereo QC','VapourSynth'),('left',f'Left {res} eye','VSPipe → FFmpeg'),
                ('right',f'Right {res} eye','VSPipe → FFmpeg'),('hdr','HDR per eye','During each render'),
                ('topaz','Topaz AI','Optional GUI'),('qc','Verify outputs','FFprobe / hashes')]
        p=active_status(movie,job)
        name=p.get('stage')
        states=['pending']*len(stages)
        states[0]=states[1]='done'
        if job.get('skip_greek'):states[2]='skipped'
        elif status=='await_greek':states[2]='waiting'
        else:states[2]='done'
        if job['mode']=='passthrough':
            for i in (3,4,5,6,7,8):states[i]='skipped'
            states[-1]='done' if status=='completed' else 'active'
        elif status=='completed':
            for i in (3,4,5,6,9):states[i]='done'
            states[7]='done' if job.get('hdr_experiment') else 'skipped'
            states[8]='done' if job['mode']=='topaz' else 'skipped'
        else:
            if name in ('left','right'):
                for i in (3,4):states[i]='done'
                states[5]='done' if name=='right' else 'active'
                states[6]='active' if name=='right' else 'pending'
                states[7]='active' if job.get('hdr_experiment') and name in ('left','right') else 'skipped'
                states[8]='pending' if job['mode']=='topaz' else 'skipped'
            elif status=='await_topaz':
                for i in (3,4,5,6):states[i]='done'
                states[7]='skipped';states[8]='waiting'
            else:
                states[3]='active' if status not in ('await_greek',) else 'pending'
                states[7]='pending' if job.get('hdr_experiment') else 'skipped'
                states[8]='pending' if job['mode']=='topaz' else 'skipped'
    else:
        stages=[('source','Source','Original file'),('probe','Inspect','FFprobe'),('subs','Subtitles','MKVToolNix'),
                ('restore','Prepare / upscale','FFmpeg / VapourSynth'),('topaz','Topaz AI','Optional GUI'),
                ('mux','Audio & mux','MKVToolNix'),('qc','Validate','FFprobe')]
        if status=='completed':states=['done','done','done','done' if job['mode']=='free' else 'skipped',
           'done' if job['mode']=='topaz' else 'skipped','done','done']
        elif status=='await_topaz':states=['done','done','done','done','waiting','pending','pending']
        elif status=='await_greek':states=['done','done','waiting','pending','skipped','pending','pending']
        else:states=['done','done','done','active','pending' if job['mode']=='topaz' else 'skipped','pending','pending']
        if job.get('hdr_experiment'):
            stages.insert(4,('hdr','HDR only' if job.get('hdr_only') else 'SDR + HDR pair','FFmpeg / zscale'))
            states.insert(4,'done' if status in ('completed','mux_pair') else 'active' if status=='encoding_pair' else 'pending')
            if status=='mux_pair':states[3]='done';states[6]='active'
            if job.get('sample'):states[6]='skipped'
    greek=job.get('greek_status') or job.get('greek',{}).get('status')
    sample=bool(job.get('sample'))
    waiting=status=='await_greek'
    done=status=='completed'
    passthrough=job.get('mode')=='passthrough'
    native=(not stereo and not sample and job.get('mode')=='free' and job.get('source_kind')=='sdr_2d'
            and job.get('resolution')=='native' and job.get('cadence','auto') in ('auto','progressive') and not job.get('hdr_experiment'))
    if not stereo and not job.get('hdr_experiment'):
        stages.insert(4,('hdr','HDR expansion','FFmpeg / zscale'))
        states.insert(4,'skipped')
    result=[]
    for i,(k,label,tool) in enumerate(stages):
        state=states[i];action=None;reason=''
        if k=='subs':
            if sample:state='skipped';reason='Video-only sample. Choose a full film for subtitles.'
            elif waiting:state='waiting';reason='Upload a timed Greek SRT to resume.';action='greek'
            elif greek in ('present_in_source','external'):
                state='done';reason='Already embedded in the original.' if greek=='present_in_source' else 'External Greek subtitles supplied.'
            elif greek=='skipped_by_user' or job.get('skip_greek'):
                state='skipped';reason='Greek translation checkpoint skipped.'
                if done and greek=='skipped_by_user':action='greek';reason+=' Upload SRT to create a new copy.'
                elif not done:reason+=' Upload becomes available after completion.'
            elif not greek and not done:state='pending'
        elif k=='topaz' and job.get('mode')!='topaz':
            state='skipped';reason='Optional AI processing was not selected.'
            if done and not sample and not passthrough and not native:
                action='topaz';reason+=' Prepare a manual Topaz handoff.'
        elif k=='hdr' and not job.get('hdr_experiment'):
            state='skipped';reason='SDR to HDR was not selected.'
            if movie.get('source_hdr') or movie.get('is_dv') or job.get('source_kind')=='hdr_2d':
                reason='Original HDR or Dolby Vision is protected.'
            elif done:action='hdr';reason+=' Configure a new render from the original.'
        elif k=='restore' and (passthrough or native):
            state='skipped';reason='Source video retained without encoding.'
        elif k=='mux' and (sample or ((passthrough or native) and greek!='external')):
            state='skipped';reason='Video-only sample.' if sample else 'Original container retained.'
        elif state=='skipped':reason='Stage does not apply to this processing mode.'
        if waiting and i>2 and state!='skipped':state='pending'
        if status=='failed' and state=='active':state='failed'
        result.append(dict(id=k,label=label,tool=tool,state=state,reason=reason,action=action))
    if stereo and not passthrough:
        action='sbs' if done and job.get('has_pair') else None
        packing=status=='packaging'
        by={x['id']:x for x in result}
        if packing:
            for k in ('demux','stereo','left','right'):by[k]['state']='done'
            by['qc']['state']='pending'
            if job['mode']=='topaz':by['topaz']['state']='done'
        if job.get('sdr_eyes'):
            by['hdr'].update(label='HDR expansion',tool='After Topaz')
            if job.get('hdr_experiment'):
                by['hdr']['state']='done' if done and job.get('has_playback') else 'skipped' if done else 'active' if job.get('packing_variant')=='HDR' else 'pending'
        result=[by[k] for k in ('source','probe','subs','demux','left','right','topaz','hdr','stereo')]
        packed=done and job.get('has_playback')
        state='done' if packed else 'active' if packing else 'skipped' if done else 'pending'
        result.append(dict(id='sbs',label='Create 3D MKV',state=state,tool=editions.FORMATS.get(job.get('stereo_format'),'Automatic'),
            reason='Creates a combined playback file. Click after completion for another layout.',action=action))
        result.append(dict(id='sound',label='Audio & mux',tool='Copy original tracks',state=state,
            reason='Audio is copied during final packaging. Eye intermediates are silent.'))
        if done and not packed:
            by['qc'].update(label='Playback verification',state='skipped',reason='Only the eye intermediates were verified.')
            by['stereo'].update(label='Verified eyes',state='done',action=None,tool='Ready for assembly',reason='Both eyes passed stereo QC. Choose a format to assemble a playback file.')
        result.append(by['qc'])
    if not waiting and any(x['id']=='subs' for x in result):
        sub=next(x for x in result if x['id']=='subs')
        result.remove(sub)
        pos=next((i for i,x in enumerate(result) if x['id'] in ('sound','mux','qc')),len(result))
        result.insert(pos,sub)
    return result

def sample_plan(movie,opt):
    kind=opt.get('scope','full')
    if kind=='full':return [opt.copy()]
    total=float((movie.get('meta') or {}).get('duration_seconds') or 0)
    length=opt['sample']
    if not math.isfinite(total) or total<=0:
        raise ValueError('Wait for the duration scan or rescan '+movie['title'])
    if length>=total:raise ValueError('Choose a clip shorter than '+movie['title'])
    if kind=='multi':
        if total<3*length:raise ValueError('Reduce clip duration to fit three separate samples.')
        starts=[int(max(i*length,min(total-(3-i)*length,total*f-length/2))) for i,f in enumerate((.15,.5,.85))]
        starts[1]=max(starts[1],starts[0]+length)
        starts[2]=max(starts[2],starts[1]+length)
    elif kind=='quick':starts=[int(min(300,total*.1,total-length))]
    else:starts=[opt['sample_at']]
    if any(t+length>total for t in starts):
        raise ValueError('Clip extends beyond '+movie['title']+'. Choose an earlier start or shorter duration.')
    return [dict(opt,sample_at=t,skip_greek=True) for t in starts]

def play_sample(movie,job_id,name):
    item=next((o for o in movie['outputs'] if o.get('verified') and (o.get('sample') or o.get('playback'))
               and o['job_id']==job_id and o['name']==name),None)
    if not item:raise ValueError('Select a completed sample.')
    file=Path(item['path']).resolve()
    root=Path(movie['path']).resolve().parent/'_CinemaOutput'
    if file.parent!=root or file.suffix.lower()!='.mkv' or not file.is_file():
        raise ValueError('Sample is unavailable in the movie output folder.')
    if os.name!='nt':raise ValueError('Open this sample with your Windows dashboard.')
    with catalogue.db() as c:
        routing=catalogue.read(c,'routing',{'profile':'legacy'})
    if routing['profile']=='legacy':
        os.startfile(str(file))
        return 'Opened in Windows.'
    return catalogue.playback.launch(routing,file,item.get('stereo'),[])

class Dashboard:
    def __init__(self):
        self.project_path=APP_DIR/'projects.json'
        self.projects=safe_json(self.project_path,[])
        self.operations={}
        self.stop_scan=threading.Event()
        self.lab_lock=threading.Lock()
        self.subtitle_lock=threading.Lock()
        self.subtitle_progress=''
        self.lock=threading.RLock()
        self.cv=threading.Condition(self.lock)
        self.cfg_path=HERE/'config.json'
        self.cfg=safe_json(self.cfg_path,{})
        self.root=Path(self.cfg.get('library_root','K:/Movies'))
        self.cache=safe_json(CACHE_PATH,{})
        self.movies={}
        self.scan={'running':False,'total':0,'done':0,'error':None,'last_scan_utc':None}
        state=safe_json(QUEUE_PATH,{})
        self.queue=state.get('queue',[])
        for job in self.queue:
            if job.get('status')=='running':
                job['status']='interrupted';job['message']='Dashboard exited while job was active. Inspect subprocess/output before retrying.'
        self.paused=state.get('paused',False)
        self.pause_on_error=state.get('pause_on_error',True)
        self.cancel_flag=None
        self.worker_current=None
        self.proc=None
        self._stop=False
        self._save_queue()
        self.rescan()
        threading.Thread(target=self.worker_loop,name='cinema-worker',daemon=True).start()

    def _save_queue(self):
        cinema.write_json(QUEUE_PATH,{'queue':self.queue,'paused':self.paused,'pause_on_error':self.pause_on_error})

    def rescan(self):
        with self.lock:
            if self.scan['running']:return
            self.stop_scan.clear()
            self.scan={'running':True,'total':0,'done':0,'error':None,'last_scan_utc':self.scan.get('last_scan_utc')}
        threading.Thread(target=self.scan_loop,name='movie-library-scan',daemon=True).start()

    def scan_loop(self):
        try:
            root=self.root
            if not root.is_dir():raise FileNotFoundError(f'Library not accessible: {root}')
            sources=[]
            for where,dirs,names in os.walk(root):
                if self.stop_scan.is_set():raise ValueError('Scan cancelled.')
                dirs[:]=[d for d in dirs if d not in EXCLUDED_DIRS and not d.startswith('.') and not d.startswith('_')]
                for n in names:
                    p=Path(where)/n
                    if not n.lower().endswith('-trailer.mp4') and p.suffix.lower() in VIDEO_EXTS and not n.startswith('_') and '__Topaz' not in n:
                        sources.append(p)
            sources.sort(key=lambda p:str(p).casefold())
            with self.lock:
                self.scan['total']=len(sources)
                self.movies={uid(p):{'path':str(p),'meta':None} for p in sources}
            c=cinema.config(self.cfg_path)
            for p in sources:
                if self.stop_scan.is_set():raise ValueError('Scan cancelled.')
                fid=uid(p)
                try:
                    st=p.stat();fingerprint=f'{st.st_size}:{st.st_mtime_ns}'
                    scanner=str(c.get('tools',{}).get('mediainfo'))+'|'+str(cinema.tool(c,'tsmuxer',False))+'|'+str(cinema.tool(c,'mkvmerge',False))
                    cached=self.cache.get(str(p),{})
                    if cached.get('fingerprint')==fingerprint and isinstance(cached.get('meta'),dict) and 'subs' in cached['meta'] and cached.get('scanner')==scanner:
                        meta=cached['meta']
                    else:
                        meta=media_meta(c,p)
                        self.cache[str(p)]={'scanner':scanner,'fingerprint':fingerprint,'meta':meta}
                    with self.lock:
                        self.movies[fid]={'path':str(p),'meta':meta}
                        self.scan['done']+=1
                except Exception as e:
                    with self.lock:
                        self.movies[fid]={'path':str(p),'meta':{'error':str(e)}}
                        self.scan['done']+=1
            cinema.write_json(CACHE_PATH,self.cache)
            with self.lock:self.scan['last_scan_utc']=utc()
        except Exception as e:
            with self.lock:self.scan['error']=str(e)
        finally:
            with self.lock:self.scan['running']=False

    def movie(self,id_:str)->dict:
        with self.lock: item=self.movies.get(id_)
        if item is None:raise ValueError('Selected movie is not in the current library scan')
        p=Path(item['path'])
        if not p.is_file():raise ValueError('Movie no longer exists on disk')
        return source_summary(p,item.get('meta'),scratch=self.cfg.get('scratch_root'))

    def movie_list(self):
        with self.lock:entries=list(self.movies.values())
        res=[]
        for e in entries:
            p=Path(e['path'])
            if p.is_file():
                try:res.append(source_summary(p,e.get('meta'),scratch=self.cfg.get('scratch_root')))
                except OSError:pass
        return res

    def job_detail(self,movie_id:str,job_id:str|None=None):
        m=self.movie(movie_id)
        if job_id:
            found=next((x for x in m['jobs'] if x['id']==job_id),None)
        else:found=m['jobs'][0] if m['jobs'] else None
        if not found:raise ValueError('No job found for this movie')
        p=active_status(m,found)
        root=Path(found.get('job_file','')).parent
        logs=[]
        for f,label in [(root/'process.log','FFmpeg / tsMuxeR'),(root/'stereo_eye0.log','Left eye'),(root/'stereo_eye1.log','Right eye')]:
            rows=tail(f,100000,120)
            logs.extend({'level':log_level(v),'message':v,'stream':label} for v in rows if v.strip())
        # Prefer dashboard-spooled stdout for stages reported by cinema.py.
        for entry in self.queue:
            if entry.get('source_id')==movie_id and entry.get('log'):
                path=Path(entry['log'])
                for v in tail(path,100000,160):
                    if v.strip():logs.append({'level':log_level(v),'message':v,'stream':'Pipeline'})
        # Keep log history bounded; consumers poll at 2-3s intervals.
        return {'movie':m,'job':found,'progress':p,'stages':stage_flow(m,found),'logs':logs[-300:],
                'handoff':str(root/'TOPAZ_HANDOFF.txt') if (root/'TOPAZ_HANDOFF.txt').exists() else None}

    def _settings_for(self,opt:dict)->dict:
        mode=opt.get('mode','free');resolution=opt.get('resolution','4k');enc=opt.get('encoder','x265')
        cadence=opt.get('cadence','auto')
        if mode not in ('free','passthrough','topaz'):raise ValueError('Invalid processing mode')
        recipe=restoration.validate(opt['recipe']) if opt.get('recipe') else None
        if recipe and (mode=='passthrough' or (mode=='topaz')!=(recipe['model']!='Conventional')):raise ValueError('Engine mismatch.')
        if recipe and mode=='topaz' and resolution=='native':raise ValueError('Choose a target resolution for Topaz.')
        if not recipe and mode=='topaz' and resolution=='8k':raise ValueError('Topaz-first processing requires 4K')
        if resolution not in ('native','4k','8k'):raise ValueError('Invalid resolution')
        if enc not in ('x265','nvenc'):raise ValueError('Invalid encoder')
        if cadence not in ('auto','progressive','ivtc','deinterlace'):raise ValueError('Invalid cadence')
        sample=float(opt.get('sample') or 0)
        scope=opt.get('scope','single' if sample else 'full')
        if scope not in ('full','single','multi','quick'):raise ValueError('Invalid sample mode')
        if scope=='quick':sample=30.0
        if not math.isfinite(sample) or (scope=='full' and sample!=0):raise ValueError('Invalid length for mode')
        if scope!='full' and ((mode!='free' and not recipe) or sample<1 or not sample.is_integer()):
            raise ValueError('Samples require Free processing and a positive whole number of seconds.')
        if sample<0 or sample>3600:raise ValueError('Sample length must be 0–3600 seconds')
        at=0.0 if scope=='full' else float(opt.get('sample_at',0))
        if not math.isfinite(at) or at<0:raise ValueError('Sample start cannot be negative')
        hdr=bool(opt.get('hdr_experiment',False))
        profile=opt.get('hdr_profile','conservative')
        if profile not in cinema.HDR_PEAKS:raise ValueError('Invalid HDR profile')
        if hdr and mode=='passthrough':raise ValueError('HDR experiment requires free mode')
        if mode=='passthrough':resolution='native'
        if recipe and recipe.get('both') and not hdr:raise ValueError('Enable HDR expansion for paired outputs.')
        return {'recipe':recipe,'hdr_only':hdr and not recipe and opt.get('hdr_only') is True,'extra_audio':bool(opt.get('extra_audio',False)),'mode':mode,'resolution':resolution,'encoder':enc,'cadence':cadence,
                'scope':scope,'hdr_profile':profile,'sample':sample,'sample_at':at,'hdr_experiment':hdr,
                'skip_greek':bool(opt.get('skip_greek',True))}

    def subtitle_api(self,data):
        action=data.get('action')
        if action=='progress':return dict(message=next((x['message'] for x in projects.status(self) if x['kind']=='ocr'),self.subtitle_progress))
        movie=self.movie(data['movie_id']);src=Path(movie['path'])
        c=cinema.config(self.cfg_path)
        if action=='tracks':return dict(tracks=sm.tracks(c,src),ocr=bool(cinema.tool(c,'tesseract',False)))
        if action=='check':return sm.validate(data.get('srt'),data.get('english'),(movie.get('meta') or {}).get('duration_seconds',0))
        if action!='extract':raise ValueError('Unknown subtitle command.')
        if not self.subtitle_lock.acquire(False):raise ValueError('Another track is being extracted.')
        try:
            self.subtitle_progress='Reading movie'
            return projects.auxiliary(self,'ocr',movie['id'],path=str(src),index=int(data['index']),lang=studio.language(data.get('ocr_lang','eng')))
        finally:
            self.subtitle_progress=''
            self.subtitle_lock.release()

    def utility(self,data):
        action=data.get('action')
        ids=data.get('movie_ids')
        if action not in ('greek','join','sbs','audio','repair') or not isinstance(ids,list) or len(ids)!=(2 if action in ('join','audio') else 1):
            raise ValueError('Select the required movies.')
        with self.cv:
            movies=[self.movie(mid) for mid in ids]
            if any(set(ids).intersection(t.get('inputs',[t['source_id']])) and t['status'] in ('running','pending') for t in self.queue):
                raise ValueError('Wait for queued work on the selected films.')
            m=movies[0];src=Path(m['path']);qid=uuid.uuid4().hex[:12]
            if action=='sbs':
                j=next((x for x in m['jobs'] if x['id']==data.get('job_id') and x.get('has_pair') and x['status']=='completed'),None)
                if not j:raise ValueError('Choose a completed eye pair.')
                form=data.get('form','half');enc=data.get('encoder','x265')
                if form not in editions.FORMATS or enc not in ('nvenc','x265'):raise ValueError('Invalid stereo settings')

                opts=dict(job_id=j['id'],manifest=j['job_file'],form=form,encoder=enc,swap=data.get('swap') is True,motion=data.get('motion') is True,topaz_rate=data.get('topaz_rate') is True)
                title=m['title']+' · '+editions.FORMATS[form]
                if data.get('clip') is not None:
                    start,length=editions.clip_range(data['clip'])
                    opts['clip']=[start,length]
                    title+=f' · SAMPLE {start}–{start+length}s'
            elif action=='repair':
                o=next((x for x in m['outputs'] if x['verified'] and x['name']==data.get('name') and x['job_id']==data.get('job_id')),None)
                if not o or o.get('stereo') not in ('Half SBS','Half TB'):raise ValueError('Choose a verified half-layout output.')
                j=next(x for x in m['jobs'] if x['id']==o['job_id'])
                opts=dict(input=cinema.file_descriptor(Path(o['path'])),swap=o.get('swap'),hdrOrigin=o.get('hdrOrigin'),sample=o['sample'],sample_at=o['sample_at'],
                          parent=j.get('parent') or j['id'],form='titan' if o['stereo']=='Half SBS' else 'plain_tb')
                title=m['title']+' · 16:9 copy without re-encoding'
            elif action=='audio':
                donor=movies[1];num=int(data['number']);offset=int(data.get('offset',0))
                if ids[0]==ids[1] or not 0<=num<len(donor['meta'].get('audio',[])) or abs(offset)>2000:raise ValueError('Check donor track and delay.')
                opts=dict(donor=donor['path'],number=num,offset=offset)
                title=m['title']+' · '+donor['meta']['audio'][num]['label']
            elif action=='join':
                second=Path(movies[1]['path'])
                if src.samefile(second) or any(Path(x['path']).suffix.lower()!='.mkv' for x in movies):
                    raise ValueError('Choose two different MKV files.')
                opts={'second':str(second)}
                title=m['title']+' + '+movies[1]['title']
            else:
                job=next((x for x in m['jobs'] if x['id']==data.get('job_id')),None)
                source=data.get('job_id')=='original'
                if not source and (not job or not any(x.get('action')=='greek' for x in stage_flow(m,job))):
                    raise ValueError('Select an eligible full movie subtitle stage.')
                text=data.get('srt')
                sm.validate(text,data.get('english'),(m.get('meta') or {}).get('duration_seconds',0))
                ticket=sm.stage(text,qid,data.get('default') is True,data.get('cleanup',True) is True)
                opts={'job_id':data['job_id'],'manifest':'-' if source else job['job_file'],'ticket':ticket}
                if not source and job['status']=='await_greek':action='resume'
                title=m['title']+' · Greek subtitles'
            task=dict(id=qid,source=str(src),source_id=m['id'],inputs=ids,title=title,action=action,
                      options=opts,status='pending',created_utc=utc(),message='Queued',log=str(APP_DIR/'logs'/f'{qid}.log'))
            self.queue.append(task);self._save_queue();self.cv.notify_all()
            return task

    def enqueue(self,ids:list[str],action:str,options:dict,confirm:bool=False,allow_hdr:bool=False)->list:
        if action not in ('run','topaz_prepare','resume','topaz_finish'):raise ValueError('Unknown job action')
        if not ids or len(ids)>200:raise ValueError('Select between 1 and 200 movies')
        if action=='run':options=self._settings_for(options)
        result=[];conflicts=[]
        with self.lock:
            movies=[self.movie(mid) for mid in ids]
            if action=='run' and options['hdr_experiment']:
                protected=[m['title'] for m in movies if m.get('source_hdr') or m.get('is_dv')]
                if protected:raise ValueError('Deselect HDR/DV originals before conversion: '+', '.join(protected))
            for m in movies:
                same_queued=any(m['id'] in x.get('inputs',[x.get('source_id')]) and x.get('status') in ('running','pending') for x in self.queue)
                if same_queued:
                    conflicts.append(m['title']+': already in queue');continue
                if action=='run':
                    if options.get('recipe'):
                        if m.get('source_hdr') or m.get('is_dv'):raise ValueError('Use remux for HDR/DV originals.')
                        if m.get('meta',{}).get('stereo') in ('SBS 3D','Top/bottom 3D'):raise ValueError('Use the original MVC file for restoration.')
                        recipe=options['recipe']
                        if recipe.get('both') and m.get('source_3d'):raise ValueError('Choose one grade per 3D branch.')
                        if recipe.get('two_pass') and (m.get('source_3d') or options['resolution'] not in ('4k','8k')):
                            raise ValueError('Two-pass scaling is for low-resolution 2D sources going to 4K or 8K.')
                        parent=options['recipe']['reuse']
                        if parent and not any(j['id']==parent and (j.get('retained') or j.get('checkpoints')) for j in m['jobs']):raise ValueError('Retained master unavailable.')
                    if options.get('extra_audio') and not any(o.get('added_audio') and o.get('verified') and not o.get('stereo') for o in m['outputs']):
                        raise ValueError('Use Add audio first or untick Include added soundtrack for '+m['title'])
                    if m['processed'] and not options['sample'] and not confirm:conflicts.append(m['title']+': pipeline already completed; repeat creates a NEW output')
                    if m['has_jobs_in_progress'] and not confirm:conflicts.append(m['title']+': existing unfinished job; use Resume or explicitly create a new revision')
                elif action=='topaz_prepare':
                    if m['topaz_done'] and not confirm:conflicts.append(m['title']+': Topaz already completed; repeat?')
                    if m['awaiting_topaz'] and not confirm:conflicts.append(m['title']+': Topaz handoff already waiting')
                    if not m['processed']:conflicts.append(m['title']+': no completed master for post-Topaz')
                    if m['is_dv'] and not m['is_4k']:conflicts.append(m['title']+': original Dolby Vision has no enhanced SDR/HDR master')
                    if m['is_hdr'] and not allow_hdr and not any(j.get('sdr_eyes') and j.get('has_pair') and (not options.get('job_id') or j['id']==options['job_id']) for j in m['jobs']):conflicts.append(m['title']+': HDR master requires explicit HDR-risk approval')
                elif action in ('resume','topaz_finish'):
                    expect='topaz_post' if action=='topaz_finish' else 'pipeline'
                    ident=options.get('job_id')
                    job=next((j for j in m['jobs'] if j['id']==ident and j['kind']==expect),None)
                    if not job:conflicts.append(m['title']+': selected resumable job no longer available')
                    elif job['status']=='completed':conflicts.append(m['title']+': job already completed')
                    elif action=='resume' and not confirm:
                        logs=Path(job['job_file']).parent
                        recent=[p.stat().st_mtime for p in (logs/'stereo_eye0.log',logs/'stereo_eye1.log',logs/'process.log') if p.is_file()]
                        if recent and time.time()-max(recent)<600:
                            conflicts.append(m['title']+': log updated in the last ten minutes. The old job MAY STILL BE RUNNING. Check Windows processes before resuming.')
            if conflicts:raise Conflict(conflicts)
            plans=[(m,o) for m in movies for o in (sample_plan(m,options) if action=='run' else [options])]
            for m,settings in plans:
                qid=uuid.uuid4().hex[:12]
                task={'id':qid,'source':m['path'],'source_id':m['id'],'title':m['title'],
                      'action':action,'options':settings.copy(),'confirm':confirm,'allow_hdr':allow_hdr,
                      'status':'pending','created_utc':utc(), 'message':'Queued',
                      'log':str(APP_DIR/'logs'/f'{qid}.log')}
                if action=='run' and settings.get('recipe',{} ) and settings['recipe'].get('staged'):
                    recipe=settings['recipe']
                    task['title']+=' · '+recipe['start'].title()+' → '+recipe['stop'].title()
                if action=='run' and settings.get('extra_audio'):
                    task['options']['audio_edition']=next(o['path'] for o in m['outputs'] if o.get('added_audio') and o.get('verified') and not o.get('stereo'))
                self.queue.append(task);result.append(task)
            self._save_queue();self.cv.notify_all()
        return result

    def editions_api(self,data):
        action=data['action']
        movie=self.movie(data['movie_id'])
        if action=='sync':
            donor=self.movie(data['donor'])
            return projects.auxiliary(self,'sync',movie['id'],base=str(studio.target(movie,data.get('base'))),donor=donor['path'],a=int(data['a']),b=int(data['b']))
        if action=='asset':return studio.save_sub(movie,data['text'],data.get('reference'))
        if action=='inventory':
            base=studio.target(movie,data.get('base'))
            return dict(tracks=studio.inventory(cinema.config(self.cfg_path),base))
        if action!='queue':raise ValueError('Unknown edition action.')
        m,plans=studio.plan(self,data)
        project=projects.group(self,m['id'])
        batches=[(m,plans)]
        for mid in dict.fromkeys(data.get('remux_members',[])):
            if not project or mid==m['id'] or mid not in project['members']:raise ValueError('Check project sources.')
            member=self.movie(mid)
            inventory=studio.inventory(cinema.config(self.cfg_path),Path(member['path']))
            batches.append(studio.plan(self,dict(movie_id=mid,tracks=inventory,branches=[dict(size='native',form='half',encoder='x265')])))
        pending=[]
        with self.cv:
            for m,o in [(film,p) for film,group in batches for p in group]:
                key=o['id']
                if project:o['project']=project['id']
                cinema.write_json(studio.DATA/(key+'.json'),o)
                pending.append(dict(id=key,source=m['path'],source_id=m['id'],title=(project['name']+' / ' if project else '')+m['title']+' · '+o['label'],action='edition',project=project['id'] if project else None,
                    options=dict(encoder=o['encoder'],resolution=o['size'],label=o['label'],form=o.get('form'),view=o.get('view'),pair_paths=[x['path'] for x in o.get('pair',[])],base_path=o['base']['path']),created_utc=utc(),
                    status='pending',message='Tracks ready',log=str(APP_DIR/'logs'/(key+'.log'))))
            self.queue.extend(pending)
            self._save_queue();self.cv.notify_all()
        return dict(count=len(pending))

    def _command(self,task:dict)->list[str]:
        if task['action']=='publish':
            return [sys.executable,'-u',str(HERE/'catalogue.py'),str(APP_DIR/'publications'/(task['id']+'.json'))]
        if task['action']=='edition':
            return [sys.executable,'-u',str(HERE/'studio.py'),str(studio.DATA/(task['id']+'.json'))]
        if task['action'] in ('sbs','audio','repair'):
            return [sys.executable,'-u',str(HERE/'editions.py'),task['action'],task['source'],task['id'],json.dumps(task['options'])]
        if task['action'] in ('greek','join'):
            o=task['options']
            args=[o['second']] if task['action']=='join' else [o['manifest'],json.dumps(o['ticket'])]
            return [sys.executable,'-u',str(HERE/'film_tools.py'),task['action'],task['id'],task['source'],*args]
        if task['action']=='run':
            o=task['options'];cmd=[sys.executable,'-u',str(HERE/'cinema.py'),'run','--source',task['source'],
                '--mode',o['mode'],'--resolution',o['resolution'],'--cadence',o['cadence'],
                '--encoder',o['encoder'],'--sample',str(o['sample']),'--sample-at',str(o['sample_at'])]
            if o.get('recipe'):cmd+=['--recipe',json.dumps(o['recipe'])]
            cmd+=['--subtitle-manager']
            if o.get('audio_edition'):cmd+=['--audio-edition',o['audio_edition']]
            if o['skip_greek']:cmd+=['--skip-greek']
            if o.get('hdr_only'):cmd+=['--hdr-only']
            if o['hdr_experiment']:
                cmd+=['--hdr-experiment','--hdr-profile',o.get('hdr_profile','conservative')]
                if not o['sample']:cmd+=['--allow-full-hdr-experiment']
            if task['confirm'] or o['sample'] or o.get('recipe'):cmd+=['--revision','gui-'+task['id']]
            return cmd
        if task['action']=='topaz_prepare':
            cmd=[sys.executable,'-u',str(HERE/'topaz_post.py'),'prepare','--source',task['source']]
            if task['options'].get('job_id'):
                manifest=next((path for path,j in topaz_post.find_candidates(Path(task['source'])) if j['id']==task['options']['job_id']),None)
                if not manifest:raise ValueError('Selected master is unavailable for Topaz.')
                cmd+=['--manifest',str(manifest)]
            if task['allow_hdr']:cmd+=['--allow-hdr']
            if task['confirm']:cmd+=['--repeat']
            return cmd
        movie=self.movie(task['source_id'])
        jid=task['options'].get('job_id')
        job=next((j for j in movie['jobs'] if j['id']==jid),None)
        if not job:raise ValueError('Job not found at execution time')
        if task['action']=='resume':return [sys.executable,'-u',str(HERE/'cinema.py'),'resume',
                                            '--source',task['source'],'--job-id',jid]+(
                ['--subtitle-ticket',json.dumps(task['options']['ticket'])] if task['options'].get('ticket') else [])
        if task['action']=='topaz_finish':return [sys.executable,'-u',str(HERE/'topaz_post.py'),'resume',
                                                  '--job-file',job['job_file']]
        raise ValueError('Unsupported action')

    def worker_loop(self):
        while True:
            with self.cv:
                self.cv.wait_for(lambda:self._stop or (not self.paused and any(x['status']=='pending' for x in self.queue)))
                if self._stop:return
                task=next(x for x in self.queue if x['status']=='pending')
                task['status']='running';task['started_utc']=utc();task['message']='Starting subprocess'
                self.cancel_flag=APP_DIR/('cancel-'+uuid.uuid4().hex)
                self.worker_current=task['id'];self._save_queue()
            try:
                previous=catalogue.auto_start(self,task)
                cmd=self._command(task)
                cmd=cmd[:2]+[str(HERE/'job_control.py'),str(self.cancel_flag)]+cmd[2:]
                outfile=Path(task['log']);outfile.parent.mkdir(parents=True,exist_ok=True)
                with outfile.open('a',encoding='utf-8') as output:
                    output.write('>>> '+subprocess.list2cmdline(cmd)+'\n');output.flush()
                    flags=getattr(subprocess,'CREATE_NO_WINDOW',0)
                    proc=subprocess.Popen(cmd,cwd=HERE,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                                          text=True,bufsize=1,encoding='utf-8',errors='replace',
                                          creationflags=flags)
                    with self.lock:self.proc=proc
                    assert proc.stdout is not None
                    metrics={}
                    for line in iter(proc.stdout.readline,''):
                        if task['action']=='sbs':
                            with self.lock:packing_progress(task,line,metrics)
                        if task['action']=='publish' and line.startswith('LIBRARY_PROGRESS '):
                            with self.lock:task['transfer']=json.loads(line.split(' ',1)[1])
                        output.write(line);output.flush()
                    code=proc.wait()
                    proc.stdout.close()
                if code in (125,126) and task.get('cancel_requested'):
                    task.update(status='cancelled',message='Stopped. Queue paused. '+('Check log for cleanup warnings.' if code==126 else 'Completed files retained.'))
                    if task['action']=='greek':
                        try:sm.cleanup(task['options'].get('ticket'))
                        except OSError:task['message']+=' Temporary subtitle upload could not be removed.'
                elif task['action']=='publish' and code==0:
                    task.update(status='completed',message='Library task complete. See log for details.')
                elif task['action']=='edition' and code==42:
                    task.update(status='waiting',message=cinema.read_json(studio.DATA/(task['id']+'.progress'))['handoff'])
                elif task['action']=='edition' and code==0:
                    task.update(status='completed',message='Playback MKV verified')
                elif code:
                    task['status']='failed';task['message']=f'Process exited with code {code}. See log.'
                else:
                    movie=self.movie(task['source_id'])
                    if task['action'] in ('topaz_prepare','run','resume'):
                        latest=movie['jobs'][0] if movie['jobs'] else None
                        if latest and latest['status'] in ('await_greek','await_topaz'):
                            task['status']='waiting';task['message']=latest['status'].replace('_',' ').title()
                        elif latest and latest.get('picture_only'):task.update(status='completed',message='Saved '+latest['recipe']['stop']+' checkpoint. Continue in Movie Inspector.')
                        else:task['status']='completed';task['message']='Subprocess finished. Inspect output and QC.'
                    elif task['action'] in ('sbs','audio','repair'):
                        task['status']='completed';task['message']='Verified new MKV in _CinemaOutput'
                    elif task['action'] in ('greek','join'):
                        task['status']='completed'
                        task['message']='New subtitled copies in _CinemaOutput' if task['action']=='greek' else 'Joined MKV beside part 1. Select it in Movie library.'
                    else:task['status']='completed';task['message']='Topaz postprocessing finalised.'
                if task['status']=='completed' and previous is not None:
                    try:catalogue.auto_finish(self,task,previous)
                    except Exception as exc:task['message']+=' Publication skipped. '+str(exc)
            except Exception as e:
                task['status']='failed';task['message']=str(e)
                try:
                    Path(task['log']).parent.mkdir(exist_ok=True,parents=True)
                    with Path(task['log']).open('a',encoding='utf-8') as f:f.write('[DASHBOARD ERROR] '+str(e)+'\n')
                except OSError:pass
            finally:
                with self.cv:
                    task['finished_utc']=utc()
                    if task.pop('cancel_requested',False):
                        if task['status']=='waiting':task.update(status='cancelled',message='Workflow cancelled.')
                        self.paused=True
                        if task['status']=='completed':task['message']+=' Finished before cancellation.'
                    with contextlib.suppress(OSError):self.cancel_flag.unlink(missing_ok=True)
                    self.cancel_flag=None
                    self.proc=None;self.worker_current=None
                    if task['status']=='failed' and self.pause_on_error:
                        self.paused=True
                        task['message']+=' Queue paused for inspection.'
                    self._save_queue();self.cv.notify_all()
                # Trigger metadata refresh to expose new outputs/jobs.
                if not getattr(self,'stop_scan',None) or not self.stop_scan.is_set():self.rescan()

    def queue_snapshot(self):
        with self.lock:
            return {'items':list(self.queue),'paused':self.paused,'pause_on_error':self.pause_on_error,
                    'current_id':self.worker_current}

    def queue_control(self,action:str,id_:str|None=None,enabled:bool|None=None):
        with self.cv:
            if action in ('cancel_workflow','cancel_all','cancel_operation','cancel_scan'):projects.stop(self,action,id_)
            elif action=='pause':self.paused=True
            elif action=='cancel':
                task=next((t for t in self.queue if t['id']==id_ and t['status']=='running'),None)
                if not task or self.worker_current!=id_ or not self.cancel_flag:
                    raise ValueError('This job is no longer running.')
                self.cancel_flag.touch()
                self.paused=True
                task.update(cancel_requested=True,message='Stopping tools and cleaning up…')
            elif action=='resume':
                if any(t.get('cancel_requested') and t['status']=='running' for t in self.queue):
                    raise ValueError('Wait for cancellation to finish.')
                self.paused=False
            elif action=='retry_edition':
                t=next((x for x in self.queue if x['id']==id_ and x['action']=='edition' and x['status'] in ('waiting','failed','cancelled','interrupted')),None)
                if not t:raise ValueError('Choose a stopped or waiting edition.')
                t.update(status='pending',message='Queued again')
                for k in ('cancel_requested','finished_utc','started_utc'):t.pop(k,None)
                (studio.DATA/(id_+'.progress')).unlink(missing_ok=True)
            elif action=='remove':
                before=len(self.queue)
                self.queue=[x for x in self.queue if not (x['id']==id_ and x['status']=='pending')]
                if len(self.queue)==before:raise ValueError('Only pending queue entries can be removed')
            elif action=='clear':
                self.queue=[x for x in self.queue if x['status'] in ('pending','running','waiting')]
            elif action=='pause_on_error':self.pause_on_error=bool(enabled)
            else:raise ValueError('Unknown queue control')
            self._save_queue();self.cv.notify_all()

    def get_settings(self):
        c=safe_json(self.cfg_path,{})
        return {'stereo':editions.settings(c),'library_root':c.get('library_root','K:/Movies'),
                'scratch_root':c.get('scratch_root'),
                'cleanup_after_success':c.get('cleanup_after_success',False),
                'encoder':c.get('encoder',{}), 'gpu':c.get('gpu',{}),
                'tools':{'mediainfo':'','tesseract':'',**c.get('tools',{})},'pause_on_error':self.pause_on_error}

    def save_settings(self,data:dict):
        if self.worker_current:raise ValueError('Configuration cannot change while a dashboard-launched job is running')
        c=safe_json(self.cfg_path,{})
        root=Path(str(data.get('library_root',c['library_root'])).strip())
        if not root.is_dir():raise ValueError('Library folder does not exist: '+str(root))
        c['library_root']=str(root)
        if 'stereo' in data:c['stereo']=editions.settings(data)
        scratch=data.get('scratch_root')
        if scratch:
            p=Path(str(scratch));
            if not p.is_dir():raise ValueError('Scratch root does not exist')
            c['scratch_root']=str(p)
        else:c['scratch_root']=None
        c['cleanup_after_success']=bool(data.get('cleanup_after_success',False))
        enc=data.get('encoder',{})
        backend=enc.get('backend','x265')
        if backend not in ('x265','nvenc'):raise ValueError('Unsupported encoder')
        xp=enc.get('x265',{})
        np=enc.get('nvenc',{})
        x_preset=xp.get('preset','slow');crf=int(xp.get('crf',16))
        n_preset=np.get('preset','p6');cq=int(np.get('cq',16))
        if x_preset not in ALLOWED_PRESETS or not 0<=crf<=40:raise ValueError('Invalid x265 quality setting')
        if n_preset not in ('p1','p2','p3','p4','p5','p6','p7') or not 0<=cq<=40:
            raise ValueError('Invalid NVIDIA quality setting')
        c['encoder']={'backend':backend,'x265':{'preset':x_preset,'crf':crf},
                      'nvenc':{'preset':n_preset,'cq':cq}}
        idx=int(data.get('gpu',{}).get('vulkan_device_index',0))
        if not 0<=idx<=16:raise ValueError('Invalid Vulkan GPU index')
        c['gpu']={'vulkan_device_index':idx}
        cin= data.get('tools',{})
        c['tools'].setdefault('mediainfo','')
        c['tools'].setdefault('tesseract','')
        for key in c.get('tools',{}):
            if key in cin:
                val=str(cin[key]).strip()
                if val and not Path(val).is_file() and val!=c['tools'][key]:raise ValueError(f'Tool path does not exist: {key}: {val}')
                c['tools'][key]=val
        cinema.write_json(self.cfg_path,c)
        self.cfg=c
        if root!=self.root:
            self.root=root;self.rescan()
        if 'pause_on_error' in data:self.pause_on_error=bool(data['pause_on_error'])
        self._save_queue()

class Conflict(Exception):
    def __init__(self,items):self.items=items;super().__init__('; '.join(items))


def log_level(line:str)->str:
    l=line.lower()
    if any(w in l for w in ('[error]','error:', 'failed', 'exception','traceback','fatal')):return 'error'
    if any(w in l for w in ('[warning]', 'warning:', '[paused]','[handoff]')):return 'warning'
    if '[cmd]' in l or 'frame:' in l or re.search(r'\bframe=\s*\d+',l):return 'debug'
    return 'info'


class Handler(BaseHTTPRequestHandler):
    server_version='CinemaMasteringStudio/1.10.0'
    def log_message(self,fmt,*args):
        # Avoid noisy request access logs; errors still appear.
        if self.path.startswith('/api/'):return
        super().log_message(fmt,*args)

    @property
    def app(self)->Dashboard:return self.server.app

    def reject_request(self):
        host=self.headers.get('Host','').split(':',1)[0].lower()
        if host not in ('localhost','127.0.0.1'):
            self.respond({'error':'Loopback-only host header required'},403);return True
        origin=self.headers.get('Origin')
        if origin and origin!='http://'+self.headers.get('Host',''):
            self.respond({'error':'Cross-origin requests are forbidden'},403);return True
        return False

    def respond(self,payload,status=200):
        body=json.dumps(payload,ensure_ascii=False,default=str).encode('utf-8')
        self.send_response(status);self.send_header('Content-Type','application/json; charset=utf-8')
        self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)

    def do_GET(self):
        if self.reject_request():return
        url=urlparse(self.path);q=parse_qs(url.query)
        try:
            if url.path=='/api/instance':
                import hashlib
                return self.respond(dict(identity=hashlib.sha256(self.server.ticket.encode()).hexdigest()))
            if url.path.startswith('/family/'):return catalogue.kiosk(self,url.path)
            if url.path=='/api/child-feed':return self.respond(catalogue.childfeed(self.app))
            if url.path=='/children.m3u':
                lines=['#EXTM3U']
                for e in catalogue.childfeed(self.app):lines.extend(['#EXTINF:-1,'+' '.join(e['title'].splitlines()),e['file']])
                body=('\n'.join(lines)+'\n').encode()
                self.send_response(200);self.send_header('Content-Type','audio/x-mpegurl');self.send_header('Cache-Control','no-store');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body);return
            if url.path=='/watch':return self.static('watch.html','text/html')
            if url.path.startswith('/api/') and not catalogue.granted(self.headers.get('X-Cinema','')):return self.respond({'error':'Parent PIN required'},403)
            if url.path=='/api/state':
                with self.app.lock:scan=dict(self.app.scan)
                snap=self.app.queue_snapshot()
                task=next((x for x in snap['items'] if x.get('id')==snap['current_id']),None)
                active_progress=None
                if task and task['action']=='sbs':
                    active_progress=task.get('packing',{'stage':'Preparing 3D MKV'})
                elif task and task['action']=='publish':
                    active_progress=task.get('transfer',{'stage':'Preparing library files'})
                elif task:
                    try:
                        movie=self.app.movie(task['source_id'])
                        current=movie['jobs'][0] if movie['jobs'] else None
                        if current:active_progress=active_status(movie,current)
                    except (OSError,ValueError):pass
                if task and task['action'] in ('edition','greek'):active_progress=studio.progress(task['id'])
                self.respond({'projects':self.app.projects,'operations':projects.status(self.app),'queue':snap,'active_progress':active_progress,'scan':scan,
                              'library_root':str(self.app.root),'server_time':utc()});return
            if url.path=='/api/movies':self.respond({'movies':catalogue.annotate(self.app,self.app.movie_list())});return
            if url.path=='/api/settings':self.respond(self.app.get_settings());return
            if url.path=='/api/job':
                movie_id=q.get('movie_id',[''])[0]
                job_id=q.get('job_id',[None])[0]
                self.respond(self.app.job_detail(movie_id,job_id));return
            if url.path=='/api/queue-log':
                task_id=q.get('id',[''])[0]
                entry=next((x for x in self.app.queue_snapshot()['items'] if x['id']==task_id),None)
                if not entry:raise ValueError('Unknown queue task')
                self.respond({'lines':[{'message':s,'level':log_level(s),'stream':'Pipeline'}
                                       for s in tail(Path(entry['log']),150000,280)]});return
            if url.path in ('/','/index.html'):
                self.static('index.html','text/html');return
            if url.path in ('/app.js','/styles.css'):
                name=url.path.lstrip('/')
                self.static(name,'application/javascript' if name.endswith('.js') else 'text/css');return
            self.respond({'error':'Not found'},404)
        except (OSError,ValueError,KeyError,cinema.PipelineError,subprocess.TimeoutExpired) as e:self.respond({'error':str(e)},400)

    def static(self,name,ctype):
        p=ASSET_DIR/name
        b=p.read_bytes()
        self.send_response(200)
        self.send_header('Content-Type',ctype+'; charset=utf-8')
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Content-Length',str(len(b)));self.end_headers();self.wfile.write(b)

    def do_POST(self):
        if self.reject_request():return
        if getattr(self.server,'draining',False):
            return self.respond({'error':'Deploying an update. Reconnect shortly.'},503)
        try:
            length=int(self.headers.get('Content-Length','0'))
            if length<0 or length>16*1024*1024 or 'application/json' not in self.headers.get('Content-Type',''):
                raise ValueError('JSON request must be at most 16 MiB')
            data=json.loads(self.rfile.read(length) or b'{}')
            if not isinstance(data,dict):raise ValueError('Expected JSON object')
            url=urlparse(self.path).path
            token=self.headers.get('X-Cinema','')
            if url=='/api/unlock':return self.respond(catalogue.login(str(data.get('pin',''))))
            if url=='/api/lock':
                catalogue.sessions.clear()
                return self.respond({})
            if url=='/api/viewer':
                result=catalogue.viewer(self.app,data,token)
                if isinstance(result,bytes):
                    self.send_response(200);self.send_header('Content-Type','image/jpeg');self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff');self.send_header('Content-Length',str(len(result)));self.end_headers();self.wfile.write(result);return
                return self.respond(result)
            if not catalogue.granted(token):return self.respond({'error':'Parent PIN required'},403)
            if url=='/api/scratch':
                import scratch as ssd
                action=data.get('action')
                if action!='status':
                    with self.app.cv:
                        if self.app.worker_current:raise ValueError('Wait for the running job to finish.')
                        if action=='save':ssd.configure(data['settings'])
                        elif action=='discard':ssd.clean(data['id'],data.get('confirmed') is True)
                        elif action=='clean':
                            for j in ssd.records():
                                if j['state'] in ('verified','cleanup pending'):ssd.clean(j['id'])
                        else:raise ValueError('Unknown storage action')
                return self.respond(ssd.report())
            if url=='/api/source-review':return self.respond(source_review.preview(self.app.cfg,self.app.movie(data['id']),data))
            if url=='/api/output-history':return self.respond(output_history.change(self.app,data))
            if url=='/api/catalogue':return self.respond(catalogue.admin(self.app,data))
            if url=='/api/projects':self.respond(projects.save(self.app,data));return
            if url=='/api/display-lab':
                if os.name!='nt':raise ValueError('The display lab requires Windows.')
                with self.app.cv:
                    proc=getattr(self.app,'display_proc',None)
                    if proc and proc.poll() is None:raise ValueError('Display lab is already open.')
                    if self.server.draining:raise ValueError('Dashboard closing.')
                    self.app.display_proc=subprocess.Popen([sys.executable,str(HERE/'display_lab.py')],cwd=HERE,creationflags=subprocess.CREATE_NO_WINDOW)
                return self.respond({'ok':True})
            if url=='/api/diagnostic':
                import stereo_lab
                if not self.app.lab_lock.acquire(False):raise ValueError('A test is already running.')
                try:
                    self.respond(projects.auxiliary(self.app,'test',None,rate=data.get('rate','24'),form=data['form'],swap=data.get('swap') is True))
                except subprocess.CalledProcessError as e:raise ValueError('Pattern generation failed. Check FFmpeg drawtext, fonts and libx264.')
                finally:self.app.lab_lock.release()
                return
            if url=='/api/rescan':self.app.rescan();self.respond({'ok':True});return
            if url=='/api/settings':
                self.app.save_settings(data);self.respond({'ok':True,'settings':self.app.get_settings()});return
            if url=='/api/editions':self.respond(self.app.editions_api(data));return
            if url=='/api/subtitles':
                self.respond(self.app.subtitle_api(data));return
            if url=='/api/utility':
                self.respond({'ok':True,'task':self.app.utility(data)});return
            if url=='/api/play-sample':
                message=play_sample(self.app.movie(data['movie_id']),data['job_id'],data['name'])
                self.respond({'ok':True,'message':message});return
            if url=='/api/enqueue':
                jobs=self.app.enqueue(data.get('movie_ids',[]),data.get('action','run'),data.get('options',{}),
                                     bool(data.get('confirm',False)),bool(data.get('allow_hdr',False)))
                self.respond({'ok':True,'tasks':jobs});return
            if url=='/api/queue':
                self.app.queue_control(data.get('action',''),data.get('id'),data.get('enabled'))
                self.respond({'ok':True,'queue':self.app.queue_snapshot()});return
            self.respond({'error':'Not found'},404)
        except Conflict as e:self.respond({'error':'Confirmation required','conflicts':e.items},409)
        except (OSError,ValueError,KeyError,cinema.PipelineError,subprocess.TimeoutExpired) as e:self.respond({'error':str(e)},400)


@contextlib.contextmanager
def exclusive_gui_lock():
    """Prevent a second dashboard instance from running a competing queue."""
    lock=APP_DIR/'dashboard.lock'
    with lock.open('a+b') as handle:
        handle.seek(0);handle.write(b'1');handle.flush();handle.seek(0)
        if os.name=='nt':
            import msvcrt
            try:msvcrt.locking(handle.fileno(),msvcrt.LK_NBLCK,1)
            except OSError as e:raise SystemExit('Dashboard is starting or busy. Try opening it again shortly.') from e
            try:yield
            finally:
                handle.seek(0);msvcrt.locking(handle.fileno(),msvcrt.LK_UNLCK,1)
        else:
            import fcntl
            try:fcntl.flock(handle.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
            except OSError as e:raise SystemExit('Dashboard is starting or busy. Try opening it again shortly.') from e
            try:yield
            finally:fcntl.flock(handle.fileno(),fcntl.LOCK_UN)


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--port',type=int,default=8766)
    ap.add_argument('--no-browser',action='store_true')
    a=ap.parse_args()
    import manage, hashlib, http.client
    existing=manage.instance(HERE)
    if existing and manage.listening(existing['port']):
        port=existing['port']
        conn=http.client.HTTPConnection('127.0.0.1',port,timeout=2)
        try:
            conn.request('GET','/api/instance')
            identity=json.loads(conn.getresponse().read(512))['identity']
            if identity!=hashlib.sha256(existing['ticket'].encode()).hexdigest():
                raise ValueError('Identity mismatch')
        except (OSError,http.client.HTTPException,KeyError,ValueError,TypeError):
            raise SystemExit('Cannot verify the running dashboard. Check the server log.')
        finally:conn.close()
        link=f'http://127.0.0.1:{port}'
        print('Reusing dashboard at '+link)
        if not a.no_browser:webbrowser.open(link)
        return
    with exclusive_gui_lock():
        html=(ASSET_DIR/'index.html').read_text(encoding='utf8')
        js=(ASSET_DIR/'app.js').read_text(encoding='utf8')
        if 'data-version="1.10.0"' not in html or 'class="fork"' not in js or 'filmGraph' not in js or '.graph122' not in (ASSET_DIR/'styles.css').read_text(encoding='utf8'):
            raise SystemExit('Mixed dashboard files. Extract v1.10.0 into a new folder.')
        from lifecycle import ManagedServer
        class Server(ManagedServer,ThreadingHTTPServer):daemon_threads=True
        try:server=Server(('127.0.0.1',a.port),Handler)
        except OSError as exc:raise SystemExit(f'Cannot open port {a.port}. Close the other dashboard first. {exc}')
        app=Dashboard()
        server.app=app
        link=f'http://127.0.0.1:{server.server_port}'
        print('Cinema Mastering Studio v1.10.0 running: '+link,flush=True)
        print('LOCAL ONLY. Existing command-line jobs are not interrupted.',flush=True)
        if not a.no_browser:threading.Timer(0.6,lambda:webbrowser.open(link)).start()
        try:
            with server.register(APP_DIR):
                server.serve_forever(poll_interval=0.25)
        except KeyboardInterrupt:print('\nDashboard stopped. External CLI jobs are unaffected.')
        finally:server.server_close()

if __name__=='__main__':main()
