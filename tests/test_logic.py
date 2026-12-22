import unittest
from pathlib import Path
import tempfile, sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import cinema

class LogicTests(unittest.TestCase):
    def test_mvc_detect(self):
        j={'format':{'duration':'200'},'streams':[{'codec_type':'video','codec_name':'h264',
            'width':1920,'height':1080,'avg_frame_rate':'24000/1001','color_transfer':'bt709'}]}
        mkv={'tracks':[{'type':'video','codec_id':'V_MPEG4/ISO/MVC'}, {'type':'video','codec_id':'V_MPEG4/ISO/AVC'},
                       {'type':'subtitles','codec_id':'S_HDMV/PGS','properties':{'language':'eng'}}]}
        # Model pure classification via a mock source and patched probes.
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as td:
            src=Path(td)/'test.mkv';src.write_bytes(b'x')
            with patch.object(cinema,'probe',return_value=j),patch.object(cinema,'identify',return_value=mkv):
                info=cinema.inspect({},src)
                self.assertEqual(info['kind'],'bluray_mvc_3d')
                self.assertTrue(info['mvc_detected'])
                self.assertEqual(info['fps'],'24000/1001')
    def test_hdr_detect(self):
        j={'format':{'duration':'200'},'streams':[{'codec_type':'video','codec_name':'hevc',
            'width':3840,'height':2160,'avg_frame_rate':'24/1','color_transfer':'smpte2084'}]}
        with tempfile.TemporaryDirectory() as td:
            src=Path(td)/'test.mkv';src.write_bytes(b'x')
            from unittest.mock import patch
            with patch.object(cinema,'probe',return_value=j),patch.object(cinema,'identify',return_value={'tracks':[]}):
                info=cinema.inspect({},src)
                self.assertEqual(info['kind'],'hdr_2d')
                self.assertTrue(info['hdr_detected'])
    def test_greek_srt(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'greek.srt'
            p.write_text('1\n00:00:01,000 --> 00:00:03,000\nΚαλημέρα!\n',encoding='utf-8')
            self.assertEqual(cinema.validate_srt(p),1)
    def test_bad_srt(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'greek.srt'
            p.write_text('1\n00:00:03,000 --> 00:00:01,000\nΚαλημέρα!\n',encoding='utf-8')
            with self.assertRaises(cinema.PipelineError):cinema.validate_srt(p)
    def test_ratio_protected(self):
        info={'colour':{'transfer':'bt709','primaries':'bt709','matrix':'bt709'},'kind':'sd_2d',
              'height':576,'fps':'25/1','ffprobe':{'streams':[{'field_order':'progressive'}]}}
        filt,_=cinema.ff_filters(info,'progressive','4k')
        self.assertIn('force_original_aspect_ratio=decrease:reset_sar=1',filt)
        self.assertIn('pad=3840:2160',filt)

if __name__=='__main__':unittest.main()

class StereoPipelineV02Tests(unittest.TestCase):
    def test_legacy_combined_stream_is_reused_without_demux(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            src=root/'Puss In Boots 3D.mkv';src.write_bytes(b'Matroska original')
            old=root/'_CinemaWork'/'demux';old.mkdir(parents=True)
            combined=old/'Puss In Boots 3D.track_1.mvc';combined.write_bytes(b'\x00'*1048577)
            work=root/'_MasteringWork'/'check';work.mkdir(parents=True)
            with (patch.object(cinema,'stereo_tracks', side_effect=AssertionError('Re-demux was attempted')),
                  patch.object(cinema,'run_cmd', side_effect=AssertionError('tsMuxeR was invoked'))):
                actual_base, actual_dep=cinema.stereo_demux({},src,work,work/'process.log')
            self.assertEqual(actual_base,combined)
            self.assertIsNone(actual_dep)
            self.assertFalse((work/'demux.meta').exists())

    def test_vpy_combined_source_does_not_pass_dependent(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as td:
            with patch.object(cinema,'tool', return_value=r'C:\Video Editing Utils\Plugins\libvsmvc.dll'):
                script=cinema.stereo_script({}, {'fps':'24000/1001'},Path(td), Path(r'K:\test.track_1.mvc'),None)
            contents=script.read_text()
            self.assertIn('stack="base"',contents)
            self.assertIn('stack="right"',contents)
            self.assertNotIn('dependent=',contents)

    def test_hdr_is_actual_inverse_tone_mapping_not_metadata_only(self):
        vf=cinema.hdr_vf()
        self.assertIn('inverse_tonemapping=1',vf)
        self.assertIn('color_trc=smpte2084',vf)
        self.assertIn('color_primaries=bt2020',vf)
        self.assertIn('hwdownload',vf)

    def test_hdr_variant_is_a_distinct_work_folder(self):
        with tempfile.TemporaryDirectory() as td:
            src=Path(td)/'movie.mkv';src.write_bytes(b'test')
            a=cinema.job_paths(src,'free',10,None,'4k','auto',300,False)
            b=cinema.job_paths(src,'free',10,None,'4k','auto',300,True)
            self.assertNotEqual(a['work'],b['work'])
