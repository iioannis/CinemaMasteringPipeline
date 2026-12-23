from pathlib import Path
import tempfile, unittest
from unittest.mock import patch, Mock
import catalogue,playback as p

class Routing(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.settings={'profile':'native','pass':str(self.root/'mpc-hc64.exe'),'tone':str(self.root/'mpc-be64.exe')}
        for k in ('tone','pass'):Path(self.settings[k]).touch()
        self.probe={'streams':[{'codec_type':'video','color_transfer':'smpte2084'}]}

    def test_policies(self):
        for profile,normal,stereo in [('native','pass','tone'),('envy','pass','pass'),('pc','tone','tone'),('stereo','tone','tone'),('future','pass','pass')]:
            data=p.validate(dict(self.settings,profile=profile))
            self.assertEqual(p.plan(data,self.probe,'2D')['route'],normal)
            self.assertEqual(p.plan(data,self.probe,'Titan SBS')['route'],stereo)
        self.assertEqual(p.policy(dict(profile='future',custom='tone'),True),'tone')
        self.probe['streams'][0].update(tags={'stereo_mode':'left_right'},color_transfer='bt709')
        info=p.plan(self.settings,self.probe,None)
        self.assertTrue(info['stereo'])
        self.assertIn('Keep SDR',info['message'])

    def test_local_settings(self):
        with patch.object(catalogue,'DATA',self.root):
            def call(**kw):return catalogue.admin(None,dict(action='playback',**kw))['routing']
            self.assertEqual(call()['profile'],'legacy')
            call(routing=self.settings)
            self.assertEqual(call()['profile'],'native')
            for bad in [{'tone':self.settings['pass']},{'profile':'evil'},{'tone':'cmd.exe'},{'tone':''}]:
                with self.assertRaises(ValueError):call(routing={**self.settings,**bad})
            self.assertEqual(call()['profile'],'native')
            self.assertFalse(call(routing={'profile':'legacy','automation':True})['automation'])

    def test_launch_and_automation(self):
        with patch.object(p.cm,'config'),patch.object(p.cm,'probe',return_value=self.probe),patch.object(p,'notify') as send,patch.object(p.subprocess,'Popen') as run:
            p.launch(self.settings,'sample.mkv','Half SBS',['/start','9000'])
            self.assertEqual(run.call_args.args[0],[self.settings['tone'],'sample.mkv','/new','/play','/fullscreen','/start','9000'])
            send.assert_not_called()
            run.side_effect=OSError
            with self.assertRaises(OSError):p.launch(dict(self.settings,automation=True),'a.mkv',None,[])
            self.assertEqual([c.args[0] for c in send.call_args_list],['start','stop'])
            self.assertFalse(p.LOCK.locked())
            send.reset_mock()
            run.side_effect=None
            p.launch(dict(self.settings,automation=True),'a.mkv',None,[])
            self.assertTrue(p.LOCK.acquire(timeout=2))
            p.LOCK.release()
            self.assertEqual([c.args[0] for c in send.call_args_list],['start','stop'])
            self.assertEqual(run.call_args.args[0][0],self.settings['pass'])
