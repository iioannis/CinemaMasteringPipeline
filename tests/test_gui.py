"""No-media regression tests for the v0.6 dashboard and post-master adapter."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import dashboard
import cinema
import topaz_post

class GuiTests(unittest.TestCase):
    def test_existing_eye_log_has_real_progress_and_eta(self):
        with tempfile.TemporaryDirectory() as td:
            work=Path(td)
            (work/'stereo_eye0.log').write_text('Frame: 89140/129820 (3.71 fps)\n')
            (work/'stereo_eye1.log').write_text('Frame: 22871/129820 (3.71 fps)\n')
            r=dashboard.read_eye_progress(work)
            self.assertEqual('right',r['stage'])
            self.assertEqual(22871,r['frame'])
            self.assertGreater(r['eta_seconds'],28000)
            self.assertLess(r['eta_seconds'],30000)
            self.assertGreater(r['overall_percent'],60)

    def test_general_ffmpeg_progress_from_reported_media_time(self):
        with tempfile.TemporaryDirectory() as td:
            work=Path(td)
            (work/'process.log').write_text('out_time=00:20:00.000000\nspeed=0.75x\nprogress=continue\n')
            r=dashboard.read_ffmpeg_progress(work,3600)
            self.assertGreater(r['overall_percent'],36)
            self.assertEqual(3200,r['eta_seconds'])

    def test_archival_job_revision_never_overwrites_prior_output(self):
        with tempfile.TemporaryDirectory() as td:
            src=Path(td)/'Movie.mkv';src.write_bytes(b'demo')
            kw=dict(mode='free',sample=0,c=None,resolution='4k',cadence='auto',sample_at=300,
                    hdr_experiment=True,encoder='x265')
            a=cinema.job_paths(src,**kw)
            b=cinema.job_paths(src,revision='repeat-123',**kw)
            self.assertNotEqual(a['work'],b['work'])
            self.assertEqual(a['work'],cinema.job_paths(src,**kw)['work'])

    def test_sidecar_and_manifest_verified_not_filename_only(self):
        with tempfile.TemporaryDirectory() as td:
            movie=Path(td)/'Film.mkv';movie.write_bytes(b'source')
            od=movie.parent/'_CinemaOutput';od.mkdir()
            output=od/'Film__HDR10_EXPERIMENT_4K_left_eye_demo.mkv';output.write_bytes(b'processed'*1500)
            j={'id':'demo','mode':'free','status':'completed','source_analysis':{'source':{'path':str(movie)},'mvc_detected':True},
               'hdr_experiment':True,'outputs':[{'path':str(output),'width':3840,'height':2160,'audio_tracks':0}]}
            cinema.write_json(od/'demo.manifest.json',j)
            info=dashboard.source_summary(movie,{'width':1920,'height':1080})
            self.assertTrue(info['processed'])
            self.assertTrue(info['is_hdr'])
            self.assertTrue(info['is_4k'])
            self.assertFalse(info['topaz_done'])
            self.assertTrue(info['source_3d'])
            output.unlink()
            info=dashboard.source_summary(movie,{'width':1920,'height':1080})
            self.assertFalse(info['is_hdr'])

    def test_stages_indicate_topaz_skipped_or_pending(self):
        job={'id':'x','status':'completed','mode':'free','kind':'pipeline','skip_greek':True,
             'hdr_experiment':True,'encoder':'x265','resolution':'4k'}
        movie={'jobs':[job],'source_3d':True}
        steps=dashboard.stage_flow(movie)
        self.assertEqual('done',next(s['state'] for s in steps if s['id']=='left'))
        self.assertEqual('skipped',next(s['state'] for s in steps if s['id']=='topaz'))
        self.assertEqual('done',next(s['state'] for s in steps if s['id']=='hdr'))

    def test_topaz_post_reuses_finished_master_without_generating_new_inputs(self):
        with tempfile.TemporaryDirectory() as td:
            src=Path(td)/'Movie.mkv';src.write_bytes(b'source')
            dest=src.parent/'_CinemaOutput';dest.mkdir()
            master=dest/'Movie__Cinema-free-4k_demo.mkv';master.write_bytes(b'hi'*2048)
            j={'id':'master1','status':'completed','mode':'free','sample':0,
               'source_analysis':{'source':{'path':str(src)},'mvc_detected':False},
               'outputs':[{'path':str(master)}]}
            cinema.write_json(dest/'master1.manifest.json',j)
            fake={'format':{'duration':'3500'},'streams':[{'codec_type':'video','width':3840,'height':2160,
                'avg_frame_rate':'24000/1001','color_transfer':'bt709','color_primaries':'bt709','color_space':'bt709'}]}
            with patch.object(cinema,'probe',return_value=fake) as probe:
                cfg={'encoder':{'backend':'x265'}}
                post=topaz_post.prepare(cfg,src)
                self.assertEqual('await_topaz',post['status'])
                self.assertEqual(str(master),post['inputs'][0]['path'])
                self.assertTrue(Path(post['expected_outputs'][0]).parent.joinpath('TOPAZ_HANDOFF.txt').exists())
                self.assertEqual(1,probe.call_count)
                self.assertTrue(src.exists())
                self.assertTrue(master.exists())
                self.assertFalse(any('topaz_in' in p.name for p in Path(td).rglob('*')))

if __name__=='__main__':unittest.main()
