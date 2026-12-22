import os,tempfile,subprocess
from pathlib import Path
import unittest
from unittest.mock import patch
import cinema as cm, dashboard as d, editions, media_labels as ml

class Editions(unittest.TestCase):
    def test_audio_inventory(self):
        def track(code,**kw):return dict(codec_type='audio',codec_name=code,**kw)
        data=dict(streams=[track('truehd',channel_layout='7.1',index=1),track('dts',profile='DTS-HD MA',channel_layout='5.1(side)',index=2),track('eac3',profile='Dolby Digital Plus + Dolby Atmos',index=3,channels=6)])
        a=ml.audio(data)
        self.assertEqual(a[0]['label'],'TrueHD 7.1')
        self.assertEqual(a[1]['label'],'DTS-HD MA 5.1')
        self.assertIn('Atmos',a[2]['label'])
        self.assertIn('Atmos',ml.audio(data,[{'@type':'Audio','StreamOrder':'1','Format_Commercial_IfAny':'Dolby TrueHD with Dolby Atmos'}])[0]['label'])
    def test_stereo_scan(self):
        data={'streams':[dict(codec_type='video',codec_name='h264',width=1920,height=1080)]}
        with patch.object(cm,'tool',return_value='tool'),patch.object(cm,'identify',return_value={}),patch.object(cm,'stereo_tracks',return_value=[dict(codec='V_MPEG4/ISO/MVC')]):
            self.assertEqual(ml.stereo({},Path('Christmas Carol.mkv'),data,[]),'MVC 3D')
        self.assertEqual(ml.stereo({'tools':{}},Path('Christmas Carol 3D.mkv'),data,[]),'3D (filename)')
    def test_languages(self):
        inv=d.subtitle_inventory(dict(streams=[dict(codec_type='subtitle',tags=dict(language=x)) for x in ('ell','gre','el-GR','eng','und')]))
        self.assertEqual([x['code'] for x in inv],['el','el','el','en','und'])
    def test_sizes(self):
        self.assertEqual(d.Dashboard._settings_for(None,{})['resolution'],'4k')
        self.assertEqual(d.Dashboard._settings_for(None,dict(resolution='8k'))['resolution'],'8k')
        self.assertIn('w=7680:h=4320',cm.hdr_vf(True,cm.SIZES['8k']))
        info=dict(kind='sdr_2d',colour=dict(transfer='bt709',primaries='bt709',matrix='bt709'),fps='24',width=1440,height=1080)
        vf,_=cm.ff_filters(info,'progressive','8k')
        self.assertIn('scale=5760:4320',cm.geometry(vf,info,'8k'))
    def test_combine_stage(self):
        job=dict(status='completed',mode='free',resolution='8k',has_pair=True,mvc_detected=True)
        flow=d.stage_flow({'jobs':[job]})
        self.assertEqual(next(s for s in flow if s['id']=='sbs')['action'],'sbs')
        for side in ('left','right'):self.assertIn('8K',next(t['label'] for t in flow if t['id']==side))
        tags=[x['id'] for x in flow]
        self.assertLess(tags.index('sbs'),tags.index('subs'))
        self.assertEqual(flow[tags.index('subs')]['label'],'Subtitles')
        self.assertIsNone(flow[tags.index('stereo')]['action'])
        self.assertEqual(flow[tags.index('stereo')]['state'],'done')
    @unittest.skipUnless(os.getenv('CINEMA_MEDIA_TESTS'),'Set CINEMA_MEDIA_TESTS=1')
    def test_combined_media(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);out=root/'_CinemaOutput';out.mkdir()
            c=cm.config(cm.HERE/'config.json');c['encoder']['x265']['preset']='ultrafast'
            ff=cm.tool(c,'ffmpeg')
            eyes=[]
            for side,col in [('left','red'),('right','blue')]:
                movie=root/(side+'.mkv');eye=out/f'Test_{side}_eye_demo.mkv'
                subprocess.run([ff,'-v','error','-f','lavfi','-i',f'color={col}:s=320x180:r=24:d=1',
                    '-f','lavfi','-i','sine=duration=1','-c:v','ffv1','-c:a','flac',str(movie)],check=True)
                subprocess.run([ff,'-v','error','-i',str(movie),'-map','0:v','-c','copy',str(eye)],check=True)
                eyes.append({'path':str(eye)})
            src=root/'left.mkv'
            job={'source_analysis':{'source':cm.file_descriptor(src)},'outputs':eyes}
            for form,w in [('half',320),('full',640)]:
                dest=out/(form+'.mkv')
                r=editions.pack(c,src,job,dest,form,'x265')
                self.assertEqual((r['width'],r['audio_tracks']),(w,1))
                rgb=subprocess.check_output([ff,'-v','error','-i',str(dest),'-frames:v','1','-pix_fmt','rgb24','-f','rawvideo','-'])
                self.assertGreater(rgb[3*(90*w+w//4)],200);self.assertGreater(rgb[3*(90*w+3*w//4)+2],200)
            for form,height in [('half_tb',180),('full_tb',360)]:
                result=editions.pack(c,src,job,out/(form+'.mkv'),form,'x265')
                self.assertEqual(result['height'],height)
            result=editions.pack(c,src,job,out/'pq-seq.mkv','seq60','x265',expand=True)
            self.assertTrue(result['is_hdr'])
            for form in editions.lab.RATES:
                dest=out/(form+'.mkv')
                r=editions.pack(c,src,job,dest,form,'x265',motion=form=='seq60')
                self.assertEqual(r['audio_tracks'],1)
                self.assertEqual(editions.packet_count(c,dest),round(editions.lab.RATES[form]/2)*2)
                frames=subprocess.check_output([ff,'-v','error','-i',str(dest),'-vf','scale=1:1','-pix_fmt','rgb24','-f','rawvideo','-'])
                self.assertTrue(all(frames[i]>frames[i+2] and frames[i+5]>frames[i+3] for i in range(0,len(frames),6)))
            result=editions.add_audio(c,src,root/'right.mkv',0,0,out/'sound.mkv')
            self.assertEqual(result['audio_tracks'],2)
            import topaz_post,shutil
            c['scratch_root']=None
            c['encoder']['backend']='x265'
            sub=root/'en.srt';sub.write_text('1\n00:00:00,000 --> 00:00:00,800\nTest\n')
            meta=root/'chapter.txt';meta.write_text(';FFMETADATA1\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=1000\ntitle=Intro\n')
            src=root/'feature.mkv'
            subprocess.run([ff,'-v','error','-i',str(root/'left.mkv'),'-i',str(sub),'-i',str(meta),'-map','0','-map','1:s','-map_chapters','2','-c','copy',str(src)],check=True)
            paths=cm.job_paths(src,'free',0.0,c,'4k','auto',0.0,False,'x265','')
            info=cm.inspect(c,src)
            info['mvc_detected']=True
            job=dict(id=paths['work'].name, mode='free',sample=0.0,sample_at=0.0,encoder='x265',resolution='4k',cadence='auto',status='new',source_analysis=info,outputs=eyes,sdr_eyes=True,greek={'status':'skipped_by_user'},hdr_experiment=False)
            with patch.object(editions,'pack',side_effect=ValueError('interrupted')),self.assertRaises(ValueError):
                cm.finish(job,paths,c)
            saved=cm.read_json(paths['job'])
            self.assertEqual(saved['status'],'packaging')
            cm.continue_job(c,saved)
            self.assertEqual(saved['status'],'completed')
            self.assertEqual(saved['outputs'][0]['audio_tracks'],1)
            final=cm.probe(c,Path(saved['outputs'][0]['path']))
            self.assertEqual(len(final['chapters']),1)
            self.assertEqual(sum(t['codec_type']=='subtitle' for t in final['streams']),1)
            post=topaz_post.prepare(c,src)
            for i,p in zip(post['inputs'],post['expected_outputs']):
                shutil.copy2(i['path'],p)
            path=topaz_post.post_root(src)/post['id']/'job.json'
            topaz_post.resume(c,path)
            self.assertEqual(cm.read_json(path)['outputs'][0]['audio_tracks'],1)
            self.assertTrue(all(Path(o['path']).exists() for o in eyes))
