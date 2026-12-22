"""Regression tests for v0.3: MKVToolNix track properties nesting."""
import sys
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import cinema

VIDEO = {
    'streams': [
        {'codec_type': 'video', 'codec_name': 'h264', 'width': 1920, 'height': 1080,
         'avg_frame_rate': '24000/1001', 'color_transfer': 'bt709',
         'color_primaries': 'bt709', 'color_space': 'bt709'},
        {'codec_type': 'audio', 'codec_name': 'ac3'},
    ],
    'format': {'duration': '5430.12'},
}


def mkv(codec_id, kind='video', language=None):
    properties={'codec_id': codec_id}
    if language:
        properties['language']=language
    return {'id': 0, 'type': kind, 'codec': 'MPEG-4p10', 'properties': properties}


class MkvIdentificationRegressionTests(unittest.TestCase):
    def _inspect(self, tracks, fallback=None):
        with tempfile.TemporaryDirectory() as td:
            src=Path(td)/'Puss In Boots 3D.mkv'
            src.write_bytes(b'fake input, no decoding in these tests')
            with (patch.object(cinema, 'probe', return_value=VIDEO),
                  patch.object(cinema, 'identify', return_value={'tracks': tracks}),
                  patch.object(cinema, 'tool', return_value='tsmuxer.exe'),
                  patch.object(cinema, 'stereo_tracks', return_value=fallback or []) as ts):
                info=cinema.inspect({'tools':{}}, src)
                return info, ts.called

    def test_mkvmerge_nests_codec_id_inside_properties(self):
        track=mkv('V_MPEG4/ISO/MVC')
        self.assertEqual(cinema.mkv_codec_id(track), 'V_MPEG4/ISO/MVC')
        info, called=self._inspect([track, mkv('S_HDMV/PGS','subtitles','eng')])
        self.assertTrue(info['mvc_detected'])
        self.assertEqual(info['kind'], 'bluray_mvc_3d')
        self.assertEqual(info['subtitle_tracks'], 1)
        self.assertFalse(called, 'The mkvmerge identification should suffice')

    def test_tsmuxer_confirms_mvc_when_mkvmerge_only_reports_avc(self):
        info,called=self._inspect([mkv('V_MPEG4/ISO/AVC')],
                                   [{'id':'1','codec':'V_MPEG4/ISO/MVC'}])
        self.assertTrue(called)
        self.assertTrue(info['mvc_detected'])
        self.assertIn('tsMuxeR',info['mvc_detection'])

    def test_mvc_not_guessed_from_ordinary_h264(self):
        info,called=self._inspect([mkv('V_MPEG4/ISO/AVC')],
                                   [{'id':'1','codec':'V_MPEG4/ISO/AVC'}])
        self.assertTrue(called)
        self.assertFalse(info['mvc_detected'])
        self.assertEqual(info['kind'],'sdr_2d')

    def test_nested_codec_id_english_pgs_selection(self):
        with tempfile.TemporaryDirectory() as td:
            src=Path(td)/'movie.mkv'
            src.write_bytes(b'original')
            paths={'subdir':Path(td)/'_Subtitles','logs':Path(td)/'log.txt'}
            info={'mkv_tracks':[mkv('S_HDMV/PGS','subtitles','eng')]}
            with (patch.object(cinema,'tool',return_value='mkvextract.exe'),
                  patch.object(cinema,'run_cmd') as r):
                result=cinema.prepare_english({'tools':{}},info,src,paths)
                self.assertIn('OCR',result)
                self.assertEqual(r.call_count,1)

if __name__ == '__main__':
    unittest.main()
