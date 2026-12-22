"""Measure donor timing on short downmixed excerpts. Never modify the encoded soundtrack."""
from pathlib import Path
import subprocess, statistics
import cinema as cm, job_control
def numpy():
    try:import numpy as np
    except ImportError:raise ValueError('This feature needs NumPy. Run Install-Analysis.cmd using the same Python as the dashboard.')
    return np

def measure(x,y,hz,limit):
    np=numpy()
    n=min(len(x),len(y));x=x[:n].astype(float);y=y[:n].astype(float)
    if n<hz:return None
    x-=x.mean();y-=y.mean()
    if min(x.std(),y.std())<1e-5:return None
    size=1<<(2*n-1).bit_length()
    corr=np.fft.irfft(np.fft.rfft(x,size)*np.conj(np.fft.rfft(y,size)),size)
    r=min(int(limit*hz),n//3)
    lags=np.arange(-r,r+1)
    def energy(z,l):
        cs=np.r_[0,np.cumsum(z*z)]
        return cs[n+np.minimum(l,0)]-cs[np.maximum(0,l)]
    score=np.abs(corr[lags])/np.sqrt(np.maximum(1e-16,energy(x,lags)*energy(y,-lags)))
    i=int(score.argmax());peak=float(score[i])
    other=score[np.abs(lags-lags[i])>.08*hz]
    margin=peak-float(other.max(initial=0))
    return dict(offset=int(round(1000*lags[i]/hz)),score=round(peak,3),margin=round(margin,3),reliable=peak>.28 and margin>.10)

def classify(points):
    good=[p for p in points if p['reliable']]
    vals=[p['offset'] for p in good]
    span=max(vals)-min(vals) if vals else 0
    shift=round(statistics.median(vals)) if vals else None
    drift=0
    if len(vals)>=3:
        t=[p['time'] for p in good]
        slope,intercept=numpy().polyfit(t,vals,1)
        drift=round(slope*3600)
        err=max(abs(y-(slope*x+intercept)) for x,y in zip(t,vals))
    robust=len(good)>=max(3,len(points)-1) and good[0]['time']<=points[1]['time'] and good[-1]['time']>=points[-2]['time']
    if not robust:status='Uncertain · too few distinct matches'
    elif span>24:status='Drift suspected' if err<12 else 'Edit or discontinuity suspected'
    elif abs(shift)>2000:status='Offset exceeds two seconds'
    else:status='Consistent'
    return dict(points=points,offset=shift,spread=span,drift=drift,status=status,auto=status=='Consistent',
                confidence=round(100*sum(p['score'] for p in good)/len(points)))

def analyze(c,base,donor,a,b,progress=lambda message:None):
    np=numpy();hz=8000
    probes=[cm.probe(c,p) for p in (base,donor)]
    length=min(float(p['format']['duration']) for p in probes)
    if length<6:raise ValueError('Use at least six seconds of matching sound.')
    window=min(length/4,18)
    def sample(p,idx,at):
        # Normalize the media timeline so track start offsets are included.
        cmd=[cm.tool(c,'ffmpeg'),'-nostdin','-v','error','-ss',str(at),'-i',str(p),'-t',str(window),'-map',f'0:a:{int(idx)}','-vn','-ac','1','-af',f'aresample={hz}:first_pts=0','-ar',str(hz),'-f','f32le','-']
        return np.frombuffer(subprocess.check_output(cmd),dtype='<f4')
    points=[]
    for i,f in enumerate((.05,.18,.34,.5,.66,.82,.95)):
        job_control.checkpoint()
        at=round((length-window)*f,3)
        progress(f'Matching audio {i+1}/7 at {at:.1f} s')
        x=sample(base,a,at);y=sample(donor,b,at)
        match=measure(x,y,hz,5)
        if not match or not match['reliable']:
            def envelope(z):
                m=len(z)//40
                return np.diff(np.log1p(500*np.sqrt(np.mean(z[:m*40].reshape(m,40)**2,axis=1))))
            alt=measure(envelope(x),envelope(y),200,5)
            if alt and alt['reliable'] and alt['score']>.48:match=alt
        points.append(dict(time=at,**(match or dict(offset=None,score=0,margin=0,reliable=False))))
    r=classify(points)
    if cm.fps_fraction(cm.video_track(probes[0]))!=cm.fps_fraction(cm.video_track(probes[1])) or abs(float(probes[0]['format']['duration'])-float(probes[1]['format']['duration']))>2:
        r.update(auto=False,status='Frame rate or duration mismatch')
    return r
