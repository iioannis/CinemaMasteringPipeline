import os, unittest, tempfile, subprocess
from pathlib import Path
import cinema as cm
import dashboard as d
import film_tools as ft

class FilmTools(unittest.TestCase):
    def flow(self,**kw):
        job=dict(id='test',kind='pipeline',mode='free',status='completed',skip_greek=True,greek_status='skipped_by_user',sample=0)
        job.update(kw)
        return {s['id']:s for s in d.stage_flow({'jobs':[job]},job)}
    def test_skip(self):
        for mvc in (False,True):
            flow=self.flow(mvc_detected=mvc)
            for name in ['subs','hdr','topaz']:
                self.assertEqual(flow[name]['state'],'skipped')
                self.assertTrue(flow[name]['reason'])
                self.assertTrue(flow[name]['action'])
            for k in ['external','present_in_source']:
                self.assertEqual(self.flow(mvc_detected=mvc,greek_status=k)['subs']['state'],'done')
    def test_noop(self):
        flow=self.flow(source_kind='sdr_2d',resolution='native')
        for k in ['restore','mux']:self.assertEqual(flow[k]['state'],'skipped')
    def test_sample(self):
        self.assertIsNone(self.flow(sample=10)['subs']['action'])
        self.assertEqual(self.flow(sample=10)['mux']['state'],'skipped')
    def test_wait(self):
        f=self.flow(status='await_greek')
        self.assertEqual(f['subs']['state'],'waiting')
        self.assertEqual(f['subs']['action'],'greek')
    def test_bad_text(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'test.srt'
            p.write_text('1\n00:00:00,000 --> 00:00:01,000\nHello',encoding='utf8')
            with self.assertRaises(cm.PipelineError):ft.validate_srt(p)
    @unittest.skipUnless(os.getenv('CINEMA_MEDIA_TESTS'),'Set CINEMA_MEDIA_TESTS=1')
    def test_real_join_and_subtitles(self):
        c=cm.config(cm.HERE/'config.json')
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            a,b=[root/f'Part {i}.mkv' for i in (1,2)]
            for f,color in [(a,'red'),(b,'blue')]:
                subprocess.run([cm.tool(c,'ffmpeg'),'-v','error','-f','lavfi','-i',f'color={color}:s=160x96:r=24:d=2',
                    '-f','lavfi','-i','sine=duration=2','-c:v','ffv1','-c:a','flac',str(f)],check=True)
            before=[p.read_bytes() for p in (a,b)]
            ft.join(c,a,b,'0123456789ab')
            merged=next(root.glob('*Joined*.mkv'))
            info=cm.inspect(c,merged)
            self.assertAlmostEqual(info['duration'],4,delta=.1)
            raw=subprocess.check_output([cm.tool(c,'ffmpeg'),'-v','error','-i',str(merged),'-vf','scale=1:1','-pix_fmt','rgb24','-f','rawvideo','-'])
            self.assertGreater(raw[0],200);self.assertGreater(raw[-1],200)
            srt=root/'file.srt'
            srt.write_text('1\n00:00:00,000 --> 00:00:01,000\nΚαλημέρα!\n',encoding='utf8')
            folder=root/'_CinemaOutput';folder.mkdir()
            manifest=folder/'first.manifest.json'
            cm.write_json(manifest,dict(id='first',mode='passthrough',status='completed',source_analysis=info,
                 greek={'status':'skipped_by_user'},outputs=[{'path':str(merged)}]))
            ft.add_subs(c,merged,manifest,srt,'123456789abc')
            result=next(folder.glob('*Greek*.mkv'))
            self.assertEqual(cm.inspect(c,result)['subtitle_tracks'],1)
            self.assertEqual(before,[p.read_bytes() for p in (a,b)])
            self.assertEqual(len(d.collect_jobs(merged)),2)
            with self.assertRaises(ValueError):ft.join(c,a,a,'0123456789ab')
