"""Generate SDR left/right test patterns and interleave paired video streams."""
from pathlib import Path
from fractions import Fraction
import sys, tempfile, subprocess, shutil, os
import cinema as cm
RATES={'seq47952':Fraction(48000,1001),'seq48':Fraction(48),'seq5994':Fraction(60000,1001),'seq60':Fraction(60)}
NAMES=dict(zip(RATES,['Sequential-47.952','Sequential-48','Sequential-59.94','Sequential-60']))

def interleave(form,fps,count,motion=False):
    rate=RATES[form]
    target=rate/2
    frames=round(count*target/fps)
    if frames<1:raise ValueError('Empty stereo clip')
    graph=''
    for i in range(2):
        f='setpts=PTS-STARTPTS,setsar=1,tpad=stop_mode=clone:stop=4'
        if motion and target>fps:f+=f',minterpolate=fps={target}:mi_mode=mci'
        else:f+=f',fps={target}'
        graph+=f'[{i}:v:0]{f},trim=end_frame={frames},settb=1/{rate.numerator},setpts=(2*N+{i})*{rate.denominator}[e{i}];'
    return graph+f'[e0][e1]interleave=nb_inputs=2:duration=longest,settb=1/{rate.numerator},setpts=N*{rate.denominator}',frames*2

def make(c,form,seconds=4,swap=False,folder=None,rate="24"):
    import editions as ed
    if form not in ed.FORMATS:raise ValueError('Unknown profile')
    if rate not in ('24000/1001','24','30','60'):raise ValueError('Invalid clip rate')
    root=folder or cm.HERE/'dashboard-data'/'3D-Tests'
    root.mkdir(parents=True,exist_ok=True)
    name=ed.FORMATS[form]+('-RL' if swap else '-LR')
    dest=root/(name+'.mkv')
    if dest.exists():
        import uuid
        dest=root/(name+'-'+uuid.uuid4().hex[:6]+'.mkv')
    fps=RATES[form]/2 if form in RATES else Fraction(rate)
    with tempfile.TemporaryDirectory(dir=root) as td:
        tmp=Path(td)
        output=tmp/'_CinemaOutput'
        output.mkdir()
        paths=[output/'test_left_eye.mkv',output/'test_right_eye.mkv']
        font=Path(os.environ.get('WINDIR','C:/Windows'))/'Fonts/arial.ttf' if os.name=='nt' else Path('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf')
        shutil.copyfile(font,tmp/'test.ttf')
        for i in range(2):
            left=bool(i)==swap
            side='LEFT' if left else 'RIGHT'
            color='0x15344a' if left else '0x453248'
            vf=f'color=c={color}:s=3840x2160:r={fps},drawgrid=w=240:h=240:t=2:c=white@0.22'
            # Common frame, zero-parallax centre and opposing test disparities.
            vf+=',drawbox=x=0:y=0:w=iw:h=ih:t=10:c=white'
            for n,off in enumerate((-32,0,32)):
                x=960*(n+1)+(off if left else -off)
                vf+=f',drawbox=x={x-70}:y=495:w=140:h=140:t=fill:c=yellow'
            for j in (1,2,4):
                vf+=f",drawtext=fontfile=test.ttf:text='{j} px':fontsize=64:x={600*j}:y=1100:fontcolor=white"
                for x in range(0,480,2*j):
                    vf+=f',drawbox=x={600*j+x}:y=1240:w={j}:h=320:c=white:t=fill'
            vf+=f",drawtext=fontfile=test.ttf:text='{side}   {name}':fontsize=110:x=(w-tw)/2:y=300:fontcolor=white"
            vf+=",drawtext=fontfile=test.ttf:text='Δοκιμή ελληνικών υποτίτλων':fontsize=92:x=(w-tw)/2:y=1810:fontcolor=white:borderw=5:bordercolor=black"
            script=tmp/'pattern.txt'
            script.write_text(vf,encoding='utf-8')
            ff=cm.tool(c,'ffmpeg')
            base=[ff,'-v','error','-nostdin']
            bg=tmp/f'{i}.png'
            subprocess.run(base+['-filter_complex_script',str(script),'-frames:v','1',str(bg)],check=True,cwd=tmp)
            subprocess.run(base+['-loop','1','-framerate',str(fps),'-i',str(bg),'-frames:v',str(round(seconds*fps)),
              '-vf',"drawtext=fontfile=test.ttf:text='PAIR %{n}':fontsize=140:x=(w-tw)/2:y=680:fontcolor=white,format=yuv420p",
              '-c:v','libx264','-preset','ultrafast','-crf','0',str(paths[i])],check=True,cwd=tmp)
        src=tmp/'source.mkv'
        shutil.copyfile(paths[0],src)
        job=dict(sample=seconds,source_analysis=dict(source=cm.file_descriptor(src)),outputs=[dict(path=str(paths[i])) for i in range(2)])
        c={**c,'encoder':{'x265':{'preset':'ultrafast','crf':12}}}
        ed.pack(c,src,job,tmp/'result.mkv',form,'x265')
        ed.publish(tmp/'result.mkv',dest)
    return dest

if __name__=='__main__':
    print(make(cm.config(cm.HERE/'config.json'),sys.argv[1] if len(sys.argv)>1 else 'seq60',swap='--swap' in sys.argv))
