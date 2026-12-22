import unittest
import dashboard
class Routes(unittest.TestCase):
    def test_initial_2d_and_3d(self):
        for stereo in [True,False]:
            ids={s['id'] for s in dashboard.stage_flow(dict(jobs=[],source_3d=stereo))}
            self.assertEqual(ids.intersection({'left','right','stereo','demux'}),{'left','right','stereo','demux'} if stereo else set())
    def test_running_2d(self):
        job=dict(id='film',kind='pipeline',mode='free',status='completed',resolution='4k')
        steps=dashboard.stage_flow(dict(jobs=[job],source_3d=False))
        self.assertFalse(any(s['id'] in ('sbs','left','right','stereo','demux') for s in steps))
    def test_enhanced_track_target(self):
        import studio,tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as td:
            src=Path(td)/'source.mkv'
            out=Path(td)/'_CinemaOutput'/'enhanced.mkv'
            out.parent.mkdir()
            out.write_bytes(b'A'*2048)
            for audio in (0,2):
                job=dashboard.compact_job(dict(id='post',kind='topaz_post',status='completed',inputs=[dict(path='base.mkv')],outputs=[dict(path=str(out),audio_tracks=audio,subtitle_tracks=1)]))
                o=dashboard.classify_output(out,job)
                movie=dict(jobs=[job],outputs=[o],path=str(src))
                self.assertTrue(o['playback'])
                self.assertEqual(studio.target(movie,out.name),out)
                self.assertEqual([x['id'] for x in dashboard.stage_flow(movie)][-3:],['mux','qc','subs'])
