import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import cinema

class NvencBackendTests(unittest.TestCase):
    def setUp(self):
        self.cfg={'encoder':{'backend':'nvenc','nvenc':{'preset':'p6','cq':16},'x265':{'preset':'slow','crf':16}}}
    def test_nvenc_main10_and_vbr_quality(self):
        args=cinema.hevc_encode_args(self.cfg,'nvenc',hdr=True)
        self.assertIn('hevc_nvenc',args)
        self.assertIn('p010le',args)
        self.assertIn('main10',args)
        self.assertIn('vbr',args)
        self.assertIn('16',args)
        self.assertIn('smpte2084',args)
        self.assertNotIn('libx265',args)
    def test_archive_x265_retained(self):
        args=cinema.hevc_encode_args(self.cfg,'x265',hdr=True)
        self.assertIn('libx265',args)
        self.assertIn('hdr10=1:repeat-headers=1',args)
        self.assertNotIn('hevc_nvenc',args)
    def test_legacy_job_resumes_x265(self):
        self.assertEqual(cinema.encoder_backend(self.cfg,{'id':'legacy'}),'x265')
        self.assertEqual(cinema.encoder_backend(self.cfg),'nvenc')
        self.assertEqual(cinema.encoder_backend(self.cfg,{'encoder':'nvenc'}),'nvenc')
    def test_nvenc_uses_different_job_directory(self):
        with tempfile.TemporaryDirectory() as td:
            src=Path(td)/'Movie.mkv';src.write_bytes(b'fake')
            x=cinema.job_paths(src,'free',0,None,'4k','auto',300,True,'x265')['work']
            n=cinema.job_paths(src,'free',0,None,'4k','auto',300,True,'nvenc')['work']
            old=cinema.job_paths(src,'free',0,None,'4k','auto',300,True)['work']
            self.assertNotEqual(x,n)
            self.assertEqual(x,old)
    def test_gpu_hdr_scale_only_for_nvenc_path(self):
        self.assertIn('libplacebo=w=3840:h=2160:', cinema.hdr_vf(upscale=True))
        self.assertNotIn('w=3840:h=2160:', cinema.hdr_vf())

if __name__=='__main__':unittest.main()
