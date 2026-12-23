"""Portable feature playback contract. No device addresses, credentials or commands."""
from fractions import Fraction
from pathlib import Path
import re
import tempfile
import editions
import cinema as cm
from film_tools import require, publish

SCHEMA='chapel-cinema.playback'
VERSION=1


def normal(label):
    return re.sub('[^a-z0-9]','',str(label).lower())


def geometry(t):
    w,h=t['width'],t['height']
    label=normal(t.get('layout','2D'))
    signal=normal(t.get('signal',''))
    forms={normal(name):key for key,name in editions.FORMATS.items()}
    form=forms.get(label)
    issues=[]
    mode=None
    ew=eh=gap=None
    stereo=True
    experimental=True
    scaling='normal-size'
    aspect='default'
    profile=None
    fps=Fraction(t['fps'])
    require(w>0 and h>0 and fps>0,'Invalid video geometry or cadence')
    eye_fps=fps
    if form in editions.RASTERS:
        ew,eh,gap=editions.RASTERS[form]
        if (w,h)!=(ew,2*eh+gap):issues.append('Raster dimensions disagree with layout')
        layout='raster'
        mode='Frame Packing'
        profile=editions.FORMATS[form].lower()
        issues.append('Confirm custom active signal, no scaling and manual eye separation')
    elif form in ('half','titan','full','half_tb','plain_tb','full_tb'):
        tb=form.endswith('_tb')
        half=not form.startswith('full')
        ew,eh=(w,h//2) if tb else (w//2,h)
        if (h if tb else w)%2:issues.append('Uneven stereo split')
        gap=0
        layout=('half-' if half else 'full-')+('tb' if tb else 'sbs')
        mode='Top and Bottom' if tb else 'Side by Side'
        profile=layout+'-'+{3840:'4k',1920:'1080p',7680:'8k'}.get(w if half else ew,str(eh)+'p')
        experimental=not half or tb
        if half:
            scaling='fit'
            aspect='16:9'
        else:issues.append('Confirm full stacked display timing and unscaled playback')
    elif form and form.startswith('seq'):
        layout='sequential'
        ew,eh,gap=w,h,0
        eye_fps=fps/2
        profile='sequential-'+form[3:]
        issues.append('Requires verified alternating-eye playback. Do not select Frame Packing')
    elif label in ('2d','mono','flat','') and signal in ('','mono','2d'):
        layout='2d'
        stereo=experimental=False
        scaling='fit'
        mode='Disable 3D'
        profile='2d-'+{'SDR':'sdr','HDR PQ':'hdr10','DV':'dv','HLG':'hlg'}.get(t.get('colour'),'unknown')
    else:
        layout='mvc' if 'mvc' in label else 'unknown'
        issues.append('Confirm layout and compatible player before playback')
    order=None
    if stereo:
        if type(t.get('swap')) is bool:
            order='RL' if t['swap'] else 'LR'
        elif not form and signal in ('rightleft','bottomtop','leftright','topbottom'):
            order='RL' if signal in ('rightleft','bottomtop') else 'LR'
        if not order:issues.append('Eye order unconfirmed')
        if order=='RL':issues.append('Check reversed eye order before use')
    if not stereo and (w,h) in ((1920,2205),(3840,4410),(3840,4320),(7680,2160)):
        issues.append('Unlabelled stacked dimensions. Confirm layout manually')
    if t['colour'] not in ('HDR PQ','SDR'):issues.append('Check colour transfer and renderer support')
    packed=dict(enabled=stereo,layout=layout,form=form,eyeWidth=ew,eyeHeight=eh,
                separation=gap,eyeOrder=order,eyeFrameRate=str(eye_fps) if stereo else None)
    fallback='half-sbs-4k' if stereo and layout!='half-sbs' else None
    if t.get('fieldOrder') not in ('progressive','unknown',None):
        issues.append('Check interlaced output cadence')
    route=dict(preferredProfile=profile,fallbackProfile=fallback,requiresGlasses=stereo,
               experimental=experimental,review=issues,requiresReview=bool(issues or experimental),
               display=dict(width=w,height=h,refreshHz=str(fps),exactRaster=scaling=='normal-size',
                            transport='RGB-8bpc' if layout=='raster' else 'profile'),
               player=dict(fullscreen=True,scaling=scaling,aspectRatio=aspect,panScan='reset',smoothMotion=False),
               projector=dict(mode=mode,manualConfirmation=stereo,output='SDR' if stereo else 'profile'),
               hue='disable' if experimental else 'profile')
    return packed,route


def document(e):
    t=e['technical']
    packed,route=geometry(t)
    video={k:t.get(k) for k in ('width','height','codec','pixelFormat','colour','transfer','primaries',
                              'matrix','range','sampleAspectRatio','displayAspectRatio','fieldOrder','signal')}
    video.update(frameRate=str(Fraction(t['fps'])),hdrOrigin='none' if t['colour']=='SDR' else t.get('hdrOrigin','unknown'))
    return dict(schema=SCHEMA,schemaVersion=VERSION,movieId=e['movie'],editionId=e['id'],
                title=e['title'],year=e.get('year'),cut=e.get('cut'),edition=e.get('edition'),
                file=e['file'],sha256=e['sha256'],durationSeconds=t['duration'],video=video,
                stereo=packed,playback=route,audio=t['audio'],subtitles=t['subtitles'],
                chapters=t.get('chapters'),rating=e.get('rating'),profileHint=e.get('playback'),automationPreset=e.get('automation'))


def export_one(e,root):
    path=Path(e['path'])
    require(path.resolve().parent.parent==root.resolve() and path.name==e['file'] and
            path.suffix.lower()=='.mkv' and not path.is_symlink(),'Outside library')
    stat=path.stat()
    require([stat.st_size,stat.st_mtime_ns]==e['sig'],'Edition changed')
    target=path.with_suffix('.playback.json')
    require(not target.is_symlink(),'Unexpected link')
    doc=document(e)
    if target.exists():
        old=cm.read_json(target)
        require(old.get('schema')==SCHEMA and old.get('schemaVersion')==VERSION and
                old.get('editionId')==e['id'] and old.get('sha256')==e['sha256'],'Sidecar conflict')
        if old==doc:return 'unchanged'
        raise ValueError('Existing playback metadata differs. Review before replacing.')
    with tempfile.TemporaryDirectory(dir=root,prefix='_preshow-') as td:
        tmp=Path(td)/'feature.json'
        cm.write_json(tmp,doc)
        publish(tmp,target)
    return 'created'


def export_all(rows,root):
    result=dict(created=0,unchanged=0,skipped=[])
    for e in rows:
        try:result[export_one(e,root)]+=1
        except (OSError,ValueError,TypeError,KeyError,AttributeError,ArithmeticError) as err:
            result['skipped'].append(dict(file=e.get('file'),reason=str(err)))
    return result
