import json,unittest,os
from argparse import Namespace
from pathlib import Path
from unittest.mock import patch
import cinema as cm,restoration as rt,dashboard
import test_restoration as base

class Settings(unittest.TestCase):
    def test_strength(self):
        for opts in [dict(dering=4),dict(dering=True),dict(two_pass='auto'),dict(staged=True,both=True,stop='restore')]:
            with self.assertRaises(ValueError):rt.validate(opts)
        self.assertIn('smartblur',','.join(rt.restore(rt.validate(dict(preset='Heavily compressed SD')))))
    def test_command(self):
        opts=dashboard.Dashboard._settings_for(None,dict(hdr_only=True,hdr_experiment=True))
        args=dashboard.Dashboard._command(None,dict(action='run',options=opts,id='z',source='film',confirm=True))
        self.assertIn('--hdr-only',args)

@unittest.skipUnless(os.getenv('CINEMA_MEDIA_TESTS'),'Set CINEMA_MEDIA_TESTS=1')
class Media(unittest.TestCase):
    setUp=base.Media.setUp
    go=base.Media.go
    ffrun=base.Media.ffrun
    def test_pair_and_reuse(self):
        r=dict(staged=True,retain=True,preset='Heavily compressed SD',two_pass=True,both=True,sharp=1)
        with patch.dict(cm.SIZES,{'1080p':(480,270),'4k':(640,360)}):
            j=self.go(r,'dual',res='4k',hdr=True)
            self.assertEqual([x['is_hdr'] for x in j['outputs']],[False,True])
            self.assertTrue(all(x['audio_tracks']==9 for x in j['outputs']))
            with self.assertRaisesRegex(ValueError,'Upstream'):
                self.go(dict(r,start='finish',reuse=j['id'],dering=0),'stale',res='4k',hdr=True)
            with patch.object(rt,'filters',side_effect=AssertionError('upscale repeated')):
                other=self.go(dict(r,start='finish',reuse=j['id'],both=False),'sdr',res='4k')
            self.assertEqual(len(other['outputs']),1)
    def test_preview(self):
        import source_review as review
        data=dict(recipe={'preset':'Heavily compressed SD'},at=1,resolution='native')
        a=review.preview(self.c,dict(path=self.src),data)
        self.assertTrue(a['before'].startswith('data:image/png;base64,'))
        self.assertNotEqual(a['before'],a['after'])
        self.assertEqual(review.assess(dict(width=576,height=256))['preset'],'Heavily compressed SD')
        with self.assertRaises(ValueError):review.preview(self.c,dict(path=self.src,outputs=[]),dict(data,output='bad'))
    def test_hdr_only(self):
        job=cm.start(self.c,Namespace(source=str(self.src),mode='free',resolution='native',cadence='auto',sample=1,sample_at=1,skip_greek=True,hdr_experiment=True,hdr_only=True,encoder='x265',revision='only'))
        self.assertEqual([True],[x['is_hdr'] for x in job['outputs']])
    def test_ai_two_pass(self):
        with patch.dict(cm.SIZES,{'1080p':(480,270),'4k':(640,360)}):
            j=self.go(dict(staged=True,model='Iris',two_pass=True),'manual','topaz','4k')
            self.ffrun('-i',j['topaz_input'][0],'-vf','scale=480:270','-c:v','ffv1',j['topaz_expected'][0])
            cm.continue_job(self.c,j)
            self.assertEqual(j['outputs'][0]['width'],640)
