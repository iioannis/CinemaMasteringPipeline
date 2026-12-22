"""Regression tests for initial all-mono logos and proper MVC subtrack recovery."""
import tempfile
from pathlib import Path
from unittest.mock import patch
import unittest
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import cinema

class StereoRecoveryTests(unittest.TestCase):
    def test_full_movie_qc_does_not_depend_on_opening_logo(self):
        n=129820
        starts=cinema.qc_probe_starts(n, 24000/1001, round(300*24000/1001))
        self.assertEqual(starts[0],round(300*24000/1001))
        self.assertIn(0,starts)
        self.assertTrue(any(s>10000 for s in starts))
        self.assertLessEqual(max(starts),n-5)

    def test_recovery_meta_uses_documented_subtrack_selectors(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            src=root/'Puss In Boots 3D.mkv'
            src.write_bytes(b'original')
            work=root/'work'; work.mkdir()
            def run_fake(args, logfile=None, ok=None):
                target=Path(args[-1])
                for ext in ('264','mvc'):
                    with (target/f'Puss In Boots 3D.track_1.{ext}').open('wb') as stream:
                        stream.truncate(1024*1024+8)
            tracks=[{'id':'1','codec':'V_MPEG4/ISO/MVC'}, {'id':'1','codec':'V_MPEG4/ISO/AVC'}]
            with patch.object(cinema,'stereo_tracks',return_value=tracks), \
                 patch.object(cinema,'run_cmd',side_effect=run_fake), \
                 patch.object(cinema,'tool',return_value='tsmuxer.exe'):
                base,dep=cinema.stereo_demux_split_subtracks({},src,work,work/'process.log')
            self.assertEqual(base.suffix,'.264')
            self.assertEqual(dep.suffix,'.mvc')
            meta=(work/'demux_split_subtracks.meta').read_text()
            self.assertIn('track=1, subTrack=1',meta)
            self.assertIn('track=1, subTrack=2',meta)
            self.assertTrue(src.exists())

    def test_recovery_only_after_actual_multiscene_failure(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            src=root/'movie.mkv';src.write_bytes(b'original')
            work=root/'work';work.mkdir()
            base=root/'legacy.mvc';base.write_bytes(b'x')
            split_avc=root/'correct.264';split_avc.write_bytes(b'y')
            split_mvc=root/'correct.mvc';split_mvc.write_bytes(b'z')
            dims=(1920,1080,129820)
            qc_events=[]
            def qc(*args):
                qc_events.append(args[1])
                if len(qc_events)==1:raise cinema.PipelineError('mono scenes')
            with patch.object(cinema,'stereo_demux',return_value=(base,None)), \
                 patch.object(cinema,'stereo_demux_split_subtracks',return_value=(split_avc,split_mvc)) as split, \
                 patch.object(cinema,'stereo_script',return_value=work/'stereo.vpy'), \
                 patch.object(cinema,'stereo_info',return_value=dims), \
                 patch.object(cinema,'stereo_raw_qc',side_effect=qc):
                _,got=cinema.stereo_verified_script({},src,{'fps':'24000/1001'},work,work/'process.log',7200)
                self.assertEqual(got,dims)
                self.assertEqual(len(qc_events),2)
                split.assert_called_once()

    def test_no_redemux_when_different_eye_scene_is_seen(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            src=root/'movie.mkv';src.write_bytes(b'original')
            work=root/'work';work.mkdir()
            with patch.object(cinema,'stereo_demux',return_value=(root/'combined.mvc',None)), \
                 patch.object(cinema,'stereo_demux_split_subtracks') as split, \
                 patch.object(cinema,'stereo_script',return_value=work/'stereo.vpy'), \
                 patch.object(cinema,'stereo_info',return_value=(1920,1080,129820)), \
                 patch.object(cinema,'stereo_raw_qc',return_value=None):
                cinema.stereo_verified_script({},src,{'fps':'24000/1001'},work,work/'process.log',7200)
                split.assert_not_called()

if __name__=='__main__':unittest.main()
