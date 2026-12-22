"""Experimental stereo detail transfer. Keep both eye geometries and all chroma."""
import subprocess, contextlib, shutil, json
from pathlib import Path
import cinema as cm, job_control, alignment
from film_tools import require

def align(a,b):
    # Phase correlation per tile. Positive shift moves the reference right/down.
    np=alignment.numpy()
    h,w=a.shape
    x=a-a.mean();y=b-b.mean()
    if min(x.std(),y.std())<9:return None
    win=np.outer(np.hanning(h),np.hanning(w)).astype('f')
    cross=np.fft.rfft2(x*win)*np.conj(np.fft.rfft2(y*win))
    peak=np.fft.irfft2(cross/np.maximum(np.abs(cross),1e-6),s=a.shape)
    i,j=np.unravel_index(peak.argmax(),peak.shape)
    if peak[i,j]<.065:return None
    dy,dx=int((i+h//2)%h-h//2),int((j+w//2)%w-w//2)
    if abs(dx)>w//4 or abs(dy)>min(10,h//8):return None
    return dy,dx

def shift(x,delta):
    return alignment.numpy().roll(x,delta,axis=(0,1))

def blur(x):
    np=alignment.numpy()
    v=(np.roll(x,1,1)+2*x+np.roll(x,-1,1))*.25
    return (np.roll(v,1,0)+2*v+np.roll(v,-1,0))*.25

def enhance(left,right,ref,strength=.34):
    np=alignment.numpy()
    h,w=left.shape
    out=[left.copy(),right.copy()]
    seen=used=0
    for y in range(0,h,180):
        job_control.checkpoint()
        for x in range(0,w,256):
            sl=np.s_[y:y+180,x:x+256]
            l,r,u=(z[sl].astype('f') for z in (left,right,ref))
            if min(l.shape)<32:continue
            seen+=1
            if min(l.std(),r.std(),u.std())<9:continue
            dl=align(l,u);dr=align(r,u);lr=align(l,r)
            if None in (dl,dr,lr):continue
            # Verify stereo disparity independently against the two UHD alignments.
            if abs(lr[0])>2 or max(abs(dl[k]-dr[k]-lr[k]) for k in (0,1))>2:continue
            gain=[]
            for eye,delta in ((l,dl),(r,dr)):
                q=shift(eye,(-delta[0],-delta[1]))
                q=(q-q.mean())*u.std()/q.std()+u.mean()
                if np.mean((blur(q)-blur(u))**2)>.38*u.var():break
                gain.append(q)
            if len(gain)!=2:continue
            # Gate detail in common reference coordinates, avoiding edges, occlusions and wraparound.
            yy,xx=np.ogrid[:l.shape[0],:l.shape[1]]
            margin=np.minimum(np.minimum(xx,l.shape[1]-1-xx)-max(abs(dl[1]),abs(dr[1])),
                              np.minimum(yy,l.shape[0]-1-yy)-max(abs(dl[0]),abs(dr[0])))
            weight=np.clip((margin-3)/10,0,1).astype('f')
            low=blur(u)
            err=np.maximum(abs(low-blur(gain[0])),abs(low-blur(gain[1])))
            weight*=np.clip(1-err/45,0,1)
            if weight.mean()<.12:continue
            # Transfer only the residual high frequencies absent from the source views.
            mean=(gain[0]+gain[1])*.5
            residual=(u-low)-(mean-blur(mean))
            correction=np.clip(residual*strength,-14,14)*weight
            for target,eye,delta in zip(out,(l,r),(dl,dr)):
                diff=np.rint(shift(correction,delta))
                target[sl]=np.where(diff==0,eye,np.clip(eye+diff,64,940)).astype('<u2')
            used+=1
    return out,used,seen

def reconstruct(c,o,eyes,ref,folder,progress,start=0,seconds=0):
    import editions as ed
    np=alignment.numpy()
    infos=[cm.probe(c,p) for p in [*eyes,ref]]
    videos=[cm.video_track(p) for p in infos]
    fps=cm.fps_fraction(videos[0])
    require(all((v['width'],v['height'])==(3840,2160) and cm.fps_fraction(v)==fps for v in videos),'Require two 4K eyes and a matching 3840 × 2160 reference at identical FPS.')
    require(not any(v.get('color_transfer') in ('smpte2084','arib-std-b67') for v in videos[:2]),'Use SDR eye intermediates before HDR expansion.')
    require(not (cm.is_dv(infos[2]) and videos[2].get('color_transfer')!='smpte2084'),'No compatible HDR10 base layer.')
    require(abs(float(infos[0]['format']['duration'])-float(infos[2]['format']['duration']))<=2,'UHD runtime mismatch.')
    if seconds:require(start>=0 and start+seconds<=float(infos[0]['format']['duration']),'Preview is outside the film.')
    n=round(seconds*float(fps)) if seconds else ed.packet_count(c,eyes[0])
    require(seconds or ed.packet_count(c,eyes[1])==n,'Eye length mismatch.')
    shift_frames=round(o['reference_ms']*float(fps)/1000)
    ff=cm.tool(c,'ffmpeg')
    names=[folder/'enhanced_left.mkv',folder/'enhanced_right.mkv']
    def launch(cmd,**kwargs):
        return subprocess.Popen([ff,'-v','error','-nostdin',*cmd],**kwargs)
    def close(p):
        for stream in (p.stdin,p.stdout):
            if stream:
                with contextlib.suppress(OSError):stream.close()
        if p.poll() is None:p.kill()
        p.wait()
    tally=total=applied=0
    with contextlib.ExitStack() as stack:
        readers=[];writers=[]
        for i,path in enumerate([*eyes,ref]):
            pos=start if i<2 else max(0,start-shift_frames/float(fps))
            vf='format=yuv420p10le'
            if i==2 and videos[2].get('color_transfer') in ('smpte2084','arib-std-b67'):
                vf='zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,tonemap=mobius:desat=0,zscale=t=bt709:m=bt709:r=limited,format=yuv420p10le'
            p=launch(['-ss',str(pos),'-i',str(path),'-map','0:v:0','-vf',vf,'-fps_mode','passthrough','-f','rawvideo','-'],stdout=subprocess.PIPE)
            stack.callback(close,p);readers.append(p)
        for dest in names:
            p=launch(['-f','rawvideo','-pixel_format','yuv420p10le','-video_size','3840x2160','-framerate',str(fps),'-i','-',
                '-vf','setparams=range=tv:color_primaries=bt709:color_trc=bt709:colorspace=bt709','-c:v','libx265','-preset','ultrafast','-crf','12','-x265-params','pools=2:log-level=error',str(dest)],stdin=subprocess.PIPE)
            stack.callback(close,p);writers.append(p)
        area=3840*2160
        for i in range(n):
            job_control.checkpoint()
            if i%12==0:
                require(shutil.disk_usage(folder).free>512*1024**2,'Insufficient reconstruction space.')
                progress(i,n)
            raw=[p.stdout.read(area*3) for p in readers[:2]]
            require(all(len(s)==area*3 for s in raw),'Eye decoder ended early.')
            refbytes=readers[2].stdout.read(area*3) if i+round(start*float(fps))>=shift_frames else b''
            def y(buf):return np.frombuffer(buf,dtype='<u2',count=area).reshape(2160,3840)
            if len(refbytes)==area*3:
                planes,used,seen=enhance(y(raw[0]),y(raw[1]),y(refbytes))
                total+=seen;tally+=used;applied+=int(used>0)
                for k in range(2):raw[k]=planes[k].tobytes()+raw[k][area*2:]
            for p,frame in zip(writers,raw):p.stdin.write(frame)
        for p in writers:p.stdin.close()
        for p in writers:require(p.wait()==0,'Enhanced eye encoding failed.')
        require(readers[2].poll() in (None,0),'UHD reference decoder failed.')
    stats=dict(frames=n,matched_frames=applied,matched_tiles=tally,tiles=total)
    cm.tell('[REFERENCE] '+json.dumps(stats))
    require(tally>0 and applied>=n*.1,'Insufficient visual agreement. Use the original stereo pair.')
    for dest in names:require(ed.packet_count(c,dest)==n,'Enhanced frame count changed.')
    cm.stereo_qc(c,*names,n)
    return names,stats
