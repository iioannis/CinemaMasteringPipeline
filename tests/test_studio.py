import os,subprocess,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
import cinema as cm, studio, dashboard as d

class Branch(unittest.TestCase):
    def test_colour_mismatch(self):
        with self.assertRaises(ValueError):studio.check_colour(dict(color_transfer='unknown'),True)
        with self.assertRaises(ValueError):studio.check_colour(dict(color_space='bt2020nc'),False)
        self.assertTrue(studio.check_colour(dict(color_transfer='smpte2084',color_primaries='bt2020',color_space='bt2020nc'),True))
    def test_intermediate(self):
        j=dict(status='completed',mode='free',resolution='4k',has_pair=True,mvc_detected=True)
        flow=d.stage_flow({'jobs':[j]})
        self.assertEqual(flow[-1]['state'],'skipped')
    @unittest.skipUnless(os.getenv('CINEMA_MEDIA_TESTS'),'media tests')
    def test_editions(self):
        c=cm.config(cm.HERE/'config.json');c['encoder']['x265']['preset']='ultrafast'
        with tempfile.TemporaryDirectory() as td,patch.object(studio,'DATA',Path(td)/'assets'),patch.dict(cm.SIZES,{'4k':(320,180),'8k':(640,360)}):
            root=Path(td)
            mov={}
            app=SimpleNamespace(movie=lambda key:mov[key],cfg_path=cm.HERE/'config.json')
            for n,color in [('a','red'),('b','blue')]:
                p=root/(n+'.mkv')
                subprocess.run([cm.tool(c,'ffmpeg'),'-v','error','-f','lavfi','-i','color='+color+':s=320x180:r=24:d=1','-f','lavfi','-i','sine=duration=1','-c:v','ffv1','-c:a','flac',str(p)],check=True)
                mov[n]=dict(id=n,title=n,path=str(p),meta=dict(duration_seconds=1),outputs=[],jobs=[])
            m=mov['a'];base=Path(m['path'])
            tracks=studio.inventory(c,base)
            tracks[0].update(title='Main',lang='eng',default=True)
            tracks.append(dict(tracks[0],title='Extra',donor='b',default=False))
            for lang,text in [('ell','Γεια'),('fra','Salut')]:
                asset=studio.save_sub(m,'1\n00:00:00,000 --> 00:00:00,900\n'+text)
                tracks.append(dict(kind='subtitle',title=lang,lang=lang,asset=asset['asset'],stereo=lang=='ell',forced=lang=='fra'))
            branches=[dict(size=s,form='half',encoder='x265',hdr=s=='8k') for s in ('native','4k','8k')]
            data=dict(movie_id='a',same_cut=True,tracks=tracks,branches=branches)
            tracks[-1]['exclude']=[2]
            _,jobs=studio.plan(app,data)
            self.assertEqual(len(jobs[2]['tracks']),3)
            self.assertEqual(len(jobs[0]['tracks']),4)
            for o in jobs:self.assertEqual(studio.run(c,o),0)
            out=root/'_CinemaOutput'
            self.assertEqual(len(list(out.glob('*.mkv'))),3)
            for i,n in enumerate(('a','b')):
                p=out/('test_'+('right' if i else 'left')+'_eye.mkv')
                subprocess.run([cm.tool(c,'ffmpeg'),'-v','error','-i',mov[n]['path'],'-an','-c:v','copy',str(p)],check=True)
                if i==0:pair=[]
                pair.append(cm.file_descriptor(p))
            o=dict(jobs[1],id='stereotest',pair=pair)
            for view in ('left','right'):
                self.assertEqual(studio.run(c,dict(o,view=view,id='flat'+view)),0)
            self.assertEqual(studio.run(c,o),0)
            q=cm.read_json(out/'edition-stereotest.manifest.json')['outputs'][0]
            self.assertEqual(q['subtitle_tracks'],3)
            self.assertEqual(q['audio_tracks'],2)
            self.assertEqual(q['languages'],['ell','ell','fra'])
            # Add a new subtitle after completing a stereo edition without recreating either eye.
            picture=Path(q['path'])
            m['outputs']=[dict(q,verified=True,name=picture.name)]
            follow=studio.inventory(c,picture)
            extra=studio.save_sub(m,'1\n00:00:00,000 --> 00:00:00,850\nHola')
            follow.append(dict(kind='subtitle',title='Spanish',lang='spa',asset=extra['asset'],default=False))
            _,remux=studio.plan(app,dict(movie_id='a',base=picture.name,tracks=follow,branches=[branches[0]]))
            self.assertEqual(studio.run(c,remux[0]),0)
            merged=cm.read_json(out/('edition-'+remux[0]['id']+'.manifest.json'))['outputs'][0]
            self.assertEqual(merged['subtitle_tracks'],4)
            self.assertEqual(merged['audio_tracks'],2)
            self.assertIn('spa',merged['languages'])
            self.assertEqual(merged['stereo'],q['stereo'])
            self.assertEqual(cm.video_track(cm.probe(c,Path(merged['path'])))['tags']['stereo_mode'],'left_right')
            self.assertTrue(picture.exists())
            self.assertEqual(studio.run(c,dict(jobs[1],ai=True,id='testai')),42)
            self.assertRaises(ValueError,studio.plan,app,dict(data,same_cut=False))
