import unittest, tempfile, subprocess, shutil, os
from pathlib import Path
from unittest.mock import patch
from argparse import Namespace
import cinema, dashboard

class PairTests(unittest.TestCase):
    def test_hdr_block(self):
        for trc in ['smpte2084','arib-std-b67']:
            with patch.object(cinema,'resolve_source',return_value=Path('movie.mkv')), patch.object(cinema,'inspect',return_value=dict(mvc_detected=False,hdr_detected=True,colour={'transfer':trc})):
                with self.assertRaisesRegex(cinema.PipelineError,'SDR originals'):
                    cinema.start({},Namespace(source=__file__,sample=1,sample_at=0,hdr_experiment=True,mode='free'))
    def test_dashboard(self):
        opt=dashboard.Dashboard._settings_for(None,dict(sample_at=0,sample=30,hdr_experiment=True,hdr_profile='balanced'))
        cmd=dashboard.Dashboard._command(None,dict(id='fixture',action='run',options=opt,source='movie.mkv',confirm=False))
        self.assertIn('balanced',cmd)
        self.assertEqual(opt['sample_at'],0)
        self.assertNotIn('--allow-full-hdr-experiment',cmd)
    def test_flow(self):
        j=dict(mode='free',resolution='4k',status='completed',hdr_experiment=True)
        flow=dashboard.stage_flow(dict(source_3d=False,jobs=[j]))
        self.assertNotIn('left',[s['id'] for s in flow])
        self.assertIn('hdr',[s['id'] for s in flow])
    def test_defaults(self):
        for h,m in [(480,'smpte170m'),(576,'bt470bg'),(1080,'bt709')]:
            info=dict(height=h,kind='sd_2d' if h<600 else 'sdr_2d',colour={})
            self.assertEqual(cinema.colour_2d(info)[0],m)
    @unittest.skipUnless(os.getenv('CINEMA_MEDIA_TESTS'),'Set CINEMA_MEDIA_TESTS=1 for FFmpeg integration')
    def test_pair(self):
        c=cinema.config(Path(cinema.__file__).with_name('config.json'))
        c['encoder']['x265']['preset']='ultrafast'
        c['scratch_root']=''
        with tempfile.TemporaryDirectory() as d:
            src=Path(d)/'PAL.mkv'
            subprocess.run([cinema.tool(c,'ffmpeg'),'-v','error','-f','lavfi','-i','testsrc2=s=720x576:r=25:d=1','-f','lavfi','-i','sine=duration=1','-vf','setsar=16/15','-c:v','ffv1','-c:a','flac',str(src)],check=True)
            for i,profile in enumerate(cinema.HDR_PEAKS):
                args=Namespace(source=str(src),mode='free',sample=0.16,sample_at=0,skip_greek=True,encoder='x265',
                    hdr_experiment=True,hdr_profile=profile,cadence='auto',resolution='4k' if i==2 else 'native')
                with patch.object(cinema,'identify',return_value={'tracks':[]}):
                    job=cinema.start(c,args)
                self.assertEqual(job['status'],'completed')
                self.assertEqual([o['is_hdr'] for o in job['outputs']],[False,True])
                for o in job['outputs']:
                    self.assertEqual(dashboard.classify_output(Path(o['path']),job)['is_hdr'],o['is_hdr'])

            def mux(cfg,original,video,greek,out,log):
                subprocess.run([cinema.tool(cfg,'ffmpeg'),'-v','error','-i',str(video),'-i',str(original),
                                '-map','0:v','-map','1:a','-c','copy',str(out)],check=True)
            args.sample=0
            args.allow_full_hdr_experiment=True
            args.resolution='native'
            with patch.object(cinema,'identify',return_value={'tracks':[]}),patch.object(cinema,'mux_final',side_effect=mux):
                job=cinema.start(c,args)
            self.assertEqual([o['audio_tracks'] for o in job['outputs']],[1,1])
