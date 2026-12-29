"""Read-only source measurements and matched SDR frame previews."""
from pathlib import Path
import base64, math, re, subprocess, threading
import cinema as cm
import restoration as rt

_lock=threading.BoundedSemaphore(1)

def assess(meta):
    w,h=meta.get('width') or 0,meta.get('height') or 0
    if not (w and h):return {}
    if w<=640 or h<=320:preset='Heavily compressed SD'
    elif w<=1024:preset='DVD'
    elif w<3840:preset='Modern Blu-ray'
    else:preset='UHD'
    return dict(preset=preset,low=w<1920 and h<1080,width=w,height=h)

def preview(c,m,data):
    if not _lock.acquire(False):raise ValueError('A comparison is running. Try again shortly.')
    try:return frames(c,m,data)
    finally:_lock.release()

def frames(c,m,data):
    src=Path(m['path'])
    at=float(data.get('at',0))
    if not math.isfinite(at) or not 0<=at<=86400:raise ValueError('Invalid frame time.')
    info=cm.inspect(c,src)
    if info['mvc_detected'] or info['hdr_detected'] or m.get('source_3d'):
        raise ValueError('Select a 2D SDR source for this comparison.')
    if info['duration'] and at>=info['duration']:raise ValueError('Choose a time inside the film.')
    target=data.get('resolution','4k')
    if target not in ('native','4k','8k','1080p'):raise ValueError('Invalid preview size.')
    r=rt.validate(data['recipe'])
    cadence=data.get('cadence','auto')
    job=dict(resolution=target,recipe=r,cadence=cadence)
    control=dict(job,recipe=rt.validate({}))
    before=rt.filters(info,control)[0]
    after=rt.filters(info,job)[0]+','+rt.finishing(r)
    label='Conventional restoration · SDR before encoding'
    if r['model']!='Conventional' or r.get('topaz_finish'):label='Conventional simulation only · Topaz requires an export'
    selected=data.get('output')
    other=src
    offset=at
    if selected:
        item=next((x for x in m['outputs'] if x['name']==selected and x.get('verified') and not any(x.get(k) for k in ('is_stereo_eye','is_hdr','is_dv','stereo'))),None)
        if not item:raise ValueError('Choose a verified 2D SDR output.')
        other=Path(item['path'])
        if other.is_symlink() or other.resolve().parent!=(src.parent/'_CinemaOutput').resolve():raise ValueError('Unexpected output path.')
        if item.get('sample'):offset-=item.get('sample_at',0)
        if offset<0 or item.get('sample') and offset>=item['sample']:raise ValueError('Choose a time inside the selected sample.')
        video=cm.video_track(cm.probe(c,other))
        if video.get('color_transfer') in ('smpte2084','arib-std-b67'):raise ValueError('Use an SDR output.')
        after='null';label=item['name']
        control['resolution']=next((k for k,v in cm.SIZES.items() if v==(video['width'],video['height'])),'native')
        before=rt.filters(info,control)[0]
    def run(path,second,vf,tail):
        return subprocess.run([cm.tool(c,'ffmpeg'),'-nostdin','-hide_banner','-ss',str(second),'-i',str(path),
            '-map','0:v:0','-an','-sn','-vf',vf,*tail],capture_output=True,timeout=60)
    def image(path,second,vf):
        # Allow a few preceding frames for temporal noise reduction.
        start=max(0,second-.25)
        vf+=f',trim=start={second-start:.6f},scale=min(1600\\,round(900*dar)):min(900\\,round(1600/dar)),pad=1600:900:(ow-iw)/2:(oh-ih)/2,setsar=1'
        res=run(path,start,vf,['-frames:v','1','-c:v','png','-f','image2pipe','pipe:1'])
        if res.returncode or not res.stdout:raise ValueError('Frame unavailable. Choose another time. '+res.stderr.decode(errors='replace')[-350:])
        return 'data:image/png;base64,'+base64.b64encode(res.stdout).decode()
    stats=run(src,at,'blockdetect,blurdetect',['-frames:v','12','-f','null','-'])
    measures=dict(re.findall(r'(block|blur) mean: ([0-9.]+)',stats.stderr.decode(errors='replace')))
    return dict(before=image(src,at,before),after=image(other,offset,after),metrics=measures,label=label)
