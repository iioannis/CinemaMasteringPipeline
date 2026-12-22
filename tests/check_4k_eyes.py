"""Optional full 4K HDR test with synthetic 24 fps eye archives."""
from pathlib import Path
import tempfile,subprocess,sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import studio,dashboard,cinema as c
from types import SimpleNamespace
with tempfile.TemporaryDirectory() as td:
 root=Path(td);out=root/'_CinemaOutput';out.mkdir()
 studio.DATA=root/'data';cfg=c.config(c.HERE/'config.json');cfg['encoder']['x265']['preset']='ultrafast'
 ffmpeg=c.tool(cfg,'ffmpeg')
 src=root/'Test 3D.mkv'
 args=[ffmpeg,'-loglevel','error','-f','lavfi','-i','color=gray:s=320x180:r=24:d=1','-f','lavfi','-i','sine=duration=1','-c:v','ffv1','-c:a','flac',str(src)]
 subprocess.run(args,check=True)
 outputs=[]
 for i,side in enumerate(('left','right')):
    path=out/('Test__HDR_4K_'+side+'_eye_NO_3D_CONTAINER__f3dd.mkv')
    subprocess.run([ffmpeg,'-loglevel','error','-f','lavfi','-i','color='+('blue' if i else 'red')+':s=3840x2160:r=24:d=1','-vf','format=yuv420p10le,setparams=color_primaries=bt2020:color_trc=smpte2084:colorspace=bt2020nc','-pix_fmt','yuv420p10le','-color_primaries','bt2020','-color_trc','smpte2084','-colorspace','bt2020nc','-c:v','libx265','-preset','ultrafast','-x265-params','hdr10=1:repeat-headers=1',str(path)],check=True)
    outputs.append(c.check_output(cfg,src,path))
 j=dict(id='old',status='completed',source_analysis=dict(source=c.file_descriptor(src),mvc_detected=True),outputs=outputs,mode='free',hdr_experiment=True,resolution='4k')
 c.write_json(out/'old.manifest.json',j)
 movie=dashboard.source_summary(src,dict(stereo='MVC 3D',duration_seconds=1))
 assert not movie['playable']
 app=SimpleNamespace(movie=lambda x:movie,cfg_path=c.HERE/'config.json')
 tracks=studio.inventory(cfg,src)
 tracks.append(dict(kind='subtitle',lang='ell',title='Greek',asset=studio.save_sub(movie,'1\n00:00:00,000 --> 00:00:00,900\nΓεια σου, Γάτε!\n')['asset'],stereo=True))
 _,jobs=studio.plan(app,dict(movie_id='x',tracks=tracks,branches=[dict(size='4k',pair='old',form='half',encoder='x265')]))
 assert studio.run(cfg,jobs[0])==0
 m=dashboard.source_summary(src,movie['meta']);print('4K simulated legacy playback',m['playable'],m['outputs'][0]['embedded_greek'],m['outputs'][0]['is_hdr'])
 assert m['playable'] and m['outputs'][0]['embedded_greek'] and m['outputs'][0]['is_hdr']
