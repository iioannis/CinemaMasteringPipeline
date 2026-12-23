import os,shutil,tempfile,unittest,subprocess,json
from pathlib import Path
from unittest.mock import patch
from argparse import Namespace
import restoration as rt, cinema as cm, dashboard as db, editions

class Recipes(unittest.TestCase):
    def test_bounds_and_command(self):
        for bad in [dict(noise=4),dict(sharp='unsharp'),dict(model='X'),dict(reuse='../file')]:
            with self.assertRaises(ValueError):rt.validate(bad)
        self.assertEqual(rt.restore(rt.validate({})),[])
        opts=db.Dashboard._settings_for(None,dict(scope='single',sample=10,mode='topaz',resolution='8k',recipe=dict(model='Iris',preset='DVD')))
        cmd=db.Dashboard._command(None,dict(action='run',options=opts,id='test',source='movie.mkv',confirm=False))
        self.assertEqual(json.loads(cmd[cmd.index('--recipe')+1])['block'],2)
    def test_invalidate(self):
        with tempfile.TemporaryDirectory() as td:
            src=Path(td)/'movie.mkv';root=rt.cache_root(src);root.mkdir(parents=True)
            file=root/'test.mkv';file.write_bytes(b'old')
            saved=[cm.file_descriptor(file)]
            self.assertTrue(rt.available(src,saved))
            file.write_bytes(b'new size')
            self.assertFalse(rt.available(src,saved))

@unittest.skipUnless(os.getenv('CINEMA_MEDIA_TESTS'),'Set CINEMA_MEDIA_TESTS=1')
class Media(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.src=Path(tmp.name)/'Film.mkv';self.out=self.src.parent/'_CinemaOutput';self.out.mkdir()
        self.c=cm.config(cm.HERE/'config.json')
        self.c.update(scratch_root=None,cleanup_after_success=True)
        self.c['encoder']['x265']['preset']='ultrafast'
        self.ff=cm.tool(self.c,'ffmpeg')
        self.languages=['eng','fra','spa','ger','ita','ell','por','jpn','eng']
        self.ffrun('-f','lavfi','-i','testsrc2=s=320x180:r=24000/1001:d=4','-f','lavfi','-i','sine=duration=4',
          '-map','0:v',*(['-map','1:a']*9),'-c:v','ffv1','-c:a','ac3','-c:a:2','flac',
          *[x for i,l in enumerate(self.languages) for x in (f'-metadata:s:a:{i}','language='+l,f'-metadata:s:a:{i}','title=Track '+str(i))],self.src)
    def ffrun(self,*args):
        subprocess.run([self.ff,'-v','error',*args],check=True)
    def test_multilingual_clip(self):
        eyes=[]
        for side in ('left','right'):
            eye=self.out/f'Test_{side}_eye_demo.mkv'
            self.ffrun('-i',self.src,'-map','0:v','-c','copy',eye);eyes.append({'path':str(eye)})
        job={'source_analysis':{'source':cm.file_descriptor(self.src)},'outputs':eyes}
        for form in editions.FORMATS.keys()-editions.RASTERS.keys():
            dest=self.out/(form+'.mkv')
            editions.pack(self.c,self.src,job,dest,form,'x265',expand=True,clip=[1,2])
            tracks=[x['tags'] for x in cm.probe(self.c,dest)['streams'] if x['codec_type']=='audio']
            self.assertEqual([x.get('language') for x in tracks],self.languages)
            self.assertEqual([x.get('title') for x in tracks],['Track '+str(i) for i in range(9)])
    def go(self,recipe,rev,mode='free',res='native',hdr=False):
        a=Namespace(source=str(self.src),mode=mode,resolution=res,cadence='auto',sample=1,sample_at=1,
            skip_greek=True,hdr_experiment=hdr,encoder='x265',revision=rev,recipe=json.dumps(recipe))
        return cm.start(self.c,a)
    def test_finish_only(self):
        r=dict(preset='DVD',retain=True,contrast=1,saturation=1,grain=1,sharp=1)
        first=self.go(r,'first')
        with patch.object(rt,'filters',side_effect=AssertionError('repeated restore')):
            second=self.go(dict(r,sharp=3,reuse=first['id']),'second')
        self.assertEqual(first['restored'],second['restored'])
        self.assertNotEqual(first['outputs'][0]['path'],second['outputs'][0]['path'])
        self.assertTrue(all(Path(j['outputs'][0]['path']).exists() for j in (first,second)))
        self.assertEqual(self.go(dict(preset='Compressed'),'direct')['status'],'completed')
    def test_handoff_simulation(self):
        with patch.dict(cm.SIZES,{'4k':(640,360)}):
            r=dict(model='Iris',retain=True,sharp=1)
            job=self.go(r,'manual','topaz','4k')
            self.assertEqual(job['status'],'await_topaz')
            self.ffrun('-i',job['topaz_input'][0],'-vf','scale=640:360','-c:v','ffv1',job['topaz_expected'][0])
            cm.continue_job(self.c,job)
            self.assertEqual(job['status'],'completed')
            again=self.go(dict(r,contrast=-1,reuse=job['id']),'grade','topaz','4k')
            self.assertEqual(again['status'],'completed')
            self.assertEqual(job['restored'],again['restored'])
    def test_retained_stereo(self):
        # Replace the MVC decoder only. Validate two actual FFV1 eyes,
        # finishing, colour conversion, packaging, timing and all audio.
        info=cm.inspect(self.c,self.src)
        info.update(mvc_detected=True,kind='bluray_mvc_3d')
        def supply(c,src,info,paths,job,topaz):
            files=[]
            for side,filt in [('left','null'),('right','hflip')]:
                p=paths['work']/(side+'.mkv')
                self.ffrun('-ss','1','-t','1','-i',src,'-an','-vf',filt,'-c:v','ffv1',p)
                files.append(p)
            rt.finish_eyes(c,src,info,paths,job,rt.store(src,paths,job,files))
        with patch.dict(cm.SIZES,{'4k':(320,180)}),patch.object(cm,'inspect',return_value=info):
            recipe=dict(retain=True,sharp=1,grain=1)
            with patch.object(cm,'stereo_process',side_effect=supply):
                first=self.go(recipe,'eyes',res='4k',hdr=True)
            with patch.object(cm,'stereo_process',side_effect=AssertionError('repeated stereo render')):
                second=self.go(dict(recipe,sharp=2,reuse=first['id']),'eyes2',res='4k',hdr=True)
            for j in (first,second):
                self.assertEqual(j['status'],'completed')
                self.assertEqual([x['audio_tracks'] for x in j['outputs'] if x.get('playback')],[9,9])

    def test_staged(self):
        opts=dict(staged=True,retain=True,sharp=1,rate='30',method='interpolate')
        first=self.go(dict(opts,stop='restore'),'first')
        self.assertTrue(first['picture_only'])
        for key in ('finish','hdr','motion','encode'):
            with patch.object(rt,'filters',side_effect=AssertionError('unexpected restore')):
                first=self.go(dict(opts,start=key,stop=key,reuse=first['id']),key,hdr=True)
            self.assertEqual(first['status'],'completed')
        out=cm.video_track(cm.probe(self.c,Path(first['outputs'][0]['path'])))
        self.assertEqual(str(cm.fps_fraction(out)),'30')
        self.assertEqual(out['color_transfer'],'smpte2084')
        self.assertEqual(first['outputs'][0]['audio_tracks'],9)
        with self.assertRaises(ValueError):
            self.go(dict(opts,start='motion',reuse=first['id'],sharp=2),'changed',hdr=True)
    def test_staged_stereo(self):
        import stages
        info=cm.inspect(self.c,self.src)
        info.update(mvc_detected=True,kind='bluray_mvc_3d')
        def supply(c,src,info,paths,job,topaz):
            files=[]
            for side,filt in [('left','null'),('right','hflip')]:
                p=paths['work']/(side+'.mkv')
                self.ffrun('-ss','1','-t','1','-i',src,'-an','-vf',filt,'-c:v','ffv1',p)
                files.append(p)
            stages.run(c,src,info,paths,job,files)
        with patch.dict(cm.SIZES,{'4k':(320,180)}),patch.object(cm,'inspect',return_value=info):
            recipe=dict(staged=True,retain=True,sharp=1,rate='30',layout='seq60')
            with patch.object(cm,'stereo_process',side_effect=supply):
                first=self.go(recipe,'eyes15',res='4k',hdr=True)
            with patch.object(cm,'stereo_process',side_effect=AssertionError('repeated stereo render')):
                second=self.go(dict(recipe,start='motion',rate='source',layout='half',reuse=first['id']),'eyes16',res='4k',hdr=True)
            for j in (first,second):
                self.assertEqual(j['status'],'completed')
                self.assertEqual([x['audio_tracks'] for x in j['outputs'] if x.get('playback')],[9])

    def test_double_handoff(self):
        with patch.dict(cm.SIZES,{'4k':(640,360)}):
            r=dict(staged=True,model='Iris',retain=True,topaz_finish=True)
            j=self.go(r,'twice','topaz','4k')
            for _ in range(2):
                self.assertEqual(j['status'],'await_topaz')
                self.ffrun('-i',j['topaz_input'][0],'-vf','scale=640:360','-c:v','ffv1',j['topaz_expected'][0])
                cm.continue_job(self.c,j)
            self.assertEqual(j['status'],'completed')
            self.assertTrue(j['topaz_completed'])
    def test_subrange(self):
        import dashboard
        a=Namespace(source=str(self.src),mode='free',resolution='native',cadence='auto',sample=0,sample_at=0,
            skip_greek=True,hdr_experiment=False,encoder='x265',revision='stop',recipe=json.dumps(dict(staged=True,stop='finish')))
        old=cm.start(self.c,a)
        m=dashboard.source_summary(self.src,None)
        self.assertFalse(m['processed'])
        self.assertIn('finish',m['jobs'][0]['checkpoints'])
        r=dict(staged=True,start='hdr',reuse=old['id'])
        new=self.go(r,'clip')
        self.assertEqual(new['status'],'completed')
        Path(old['checkpoints']['finish'][0]['path']).unlink()
        with self.assertRaises(ValueError):self.go(r,'missing')

    def test_raster_and_repair(self):
        eyes=[]
        for side,color in [('left','red'),('right','blue')]:
            p=self.out/f'flat_{side}_eye.mkv'
            self.ffrun('-f','lavfi','-i',f'color={color}:s=320x180:r=24:d=0.13','-c:v','ffv1',p)
            eyes.append(dict(path=str(p)))
        j=dict(sample=1,source_analysis=dict(source=cm.file_descriptor(self.src)),outputs=eyes)
        for form in ('fp1080','fp4k','half'):
            dst=self.out/(form+'.mkv')
            ed=editions.pack(self.c,self.src,j,dst,form,'x265')
            if form in editions.RASTERS:
                w,h,gap=editions.RASTERS[form]
                self.assertEqual((ed['width'],ed['height']),(w,h*2+gap))
                raw=subprocess.check_output([self.ff,'-v','error','-i',str(dst),'-frames:v','1','-pix_fmt','rgb24','-f','rawvideo','-'])
                pixel=lambda y:raw[(y*w+w//2)*3:(y*w+w//2)*3+3]
                self.assertGreater(pixel(h//2)[0],200)
                self.assertLess(max(pixel(h+gap//2)),15)
                self.assertGreater(pixel(h+gap+h//2)[2],200)
        copy=self.out/'fixed.mkv'
        editions.repair(self.c,self.src,dict(input=cm.file_descriptor(dst),form='titan'),copy)
        self.assertTrue(dst.exists())
