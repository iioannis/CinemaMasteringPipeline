import os,tempfile,subprocess,unittest
from unittest.mock import patch
from pathlib import Path
import cinema as cm, subtitle_manager as sm, film_tools as ft

EN='1\n00:00:00,500 --> 00:00:01,250\nHello!\n'
EL=EN.replace('Hello!','Καλημέρα!')
class SubtitleTests(unittest.TestCase):
    def test_alignment(self):
        self.assertTrue(sm.validate(EL,EN)['matched'])
        self.assertFalse(sm.validate(EL)['matched'])
        with self.assertRaisesRegex(ValueError,'cue 1'):sm.validate(EL.replace('500','501'),EN)
        with self.assertRaisesRegex(ValueError,'count'):sm.validate(EL,EN+'\n'+EN)
        with self.assertRaises(ValueError):sm.validate(EN,EN)
    def test_missing_cue(self):
        with self.assertRaises(ValueError):sm.validate(EL+'\n2\n00:00:01,300 --> 00:00:02,400\n')
    def test_staged_file(self):
        with tempfile.TemporaryDirectory() as td,patch.object(sm,'STAGING',Path(td)):
            t=sm.stage(EL,'000000000001')
            self.assertFalse(t['default'])
            p=sm.staged(t);sm.cleanup(t);self.assertFalse(p.exists())
            t=sm.stage(EL,'000000000002',cleanup=False)
            p=sm.staged(t);sm.cleanup(t);self.assertTrue(p.exists())
            p.write_text('different',encoding='utf8')
            with self.assertRaises(ValueError):sm.staged(t)
    def test_mkvmerge_flags(self):
        tracks={'tracks':[dict(id=4,type='subtitles',properties={'default_track':True})]}
        with patch.object(cm,'tool',return_value='mkvmerge'), patch.object(cm,'identify',return_value=tracks), patch.object(cm,'run_cmd') as run,patch.object(sm,'verify') as verify:
            for c,expected in [({},['4:yes','0:no']),({'_greek_default':True},['4:no','0:yes'])]:
                cm.mux_final(c,Path('film.mkv'),None,Path('greek.srt'),Path('dest.mkv'),Path('log'))
                cmd=run.call_args.args[0]
                self.assertEqual([cmd[i+1] for i,s in enumerate(cmd) if s=='--default-track-flag'],expected)
            self.assertEqual(verify.call_count,2)
    @unittest.skipUnless(os.getenv('CINEMA_MEDIA_TESTS'),'Set CINEMA_MEDIA_TESTS=1')
    def test_extract_and_remux(self):
        c=cm.config(cm.HERE/'config.json')
        with tempfile.TemporaryDirectory() as td,patch.object(sm,'STAGING',Path(td)/'stage'):
            root=Path(td);src=root/'sample.mkv';ref=root/'orig.srt'
            ref.write_text(EN,encoding='utf8')
            subprocess.run([cm.tool(c,'ffmpeg'),'-v','error','-f','lavfi','-i','testsrc2=s=160x96:r=24:d=2',
                '-i',str(ref),'-c:v','ffv1','-c:s','copy','-metadata:s:s:0','language=eng','-disposition:s:0','default',str(src)],check=True)
            data=sm.extract(c,src,1)
            self.assertTrue(sm.validate(EL,data['text'])['matched'])
            for flag in (False,True):
                token='11111111111'+str(int(flag));ticket=sm.stage(EL,token,flag)
                staged=sm.staged(ticket)
                ft.add_subs(c,src,None,staged,token,ticket)
                self.assertFalse(staged.exists())
                out=next((root/'_CinemaOutput').glob('*'+token+'.mkv'))
                self.assertEqual([x['disposition']['default'] for x in sm.subtitles(cm.probe(c,out))],[int(not flag),int(flag)])
                self.assertIn('Καλημέρα',sm.extract(c,out,2)['text'])
            self.assertTrue(ref.exists())
