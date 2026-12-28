import unittest,tempfile,json,shutil,subprocess
from pathlib import Path
from unittest.mock import patch
import editions as ed

class Recovery(unittest.TestCase):
    def test_resume_and_changed_inputs(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            src=root/'source'
            src.write_bytes(b'original')
            with patch.object(ed.cm,'run_cmd',side_effect=lambda a:a[-1].write_bytes(b'encoded')) as encode:
                for i in range(3):
                    if i==2:src.write_bytes(b'changed')
                    with self.assertRaisesRegex(ValueError,'QC'):
                        with ed.workdir(root,'_Edition-') as tmp:
                            ed.encode_checkpoint(['ffmpeg','-i',src,tmp/'output.mkv'])
                            raise ValueError('QC')
                    self.assertTrue((tmp/'output.mkv').exists())
                    self.assertEqual(encode.call_count,1 if i<2 else 2)

    def test_inventory(self):
        t=dict(codec_type='subtitle',codec_name='hdmv_pgs_subtitle',tags=dict(language='eng'))
        a=dict(streams=[t])
        ed.subtitle_qc(a,dict(streams=[dict(t,width=1920,height=1080)]))
        for bad in ([],[dict(t,tags=dict(language='fra'))],[dict(t,codec_name='subrip')],[dict(t,disposition={'forced':1})]):
            with self.assertRaisesRegex(ValueError,'Subtitle inventory'):ed.subtitle_qc(a,dict(streams=bad))

    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'),'FFmpeg')
    def test_real_copy(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            sub=root/'sub.srt'
            sub.write_text('1\n00:00:00,000 --> 00:00:00,500\nTest\n')
            a,b=root/'a.mkv',root/'b.mkv'
            def probe(f):
                return json.loads(subprocess.check_output(['ffprobe','-v','error','-show_streams','-of','json',f]))
            cmd=['ffmpeg','-v','error']
            subprocess.run(cmd+['-f','lavfi','-i','color=s=64x64:d=1','-i',sub,'-map','0','-map','1','-map','1','-metadata:s:s:0','language=eng','-metadata:s:s:1','language=ell','-disposition:s:0','0','-disposition:s:1','forced',a],check=True)
            data=probe(a)
            subprocess.run(cmd+['-i',a,'-map','0:v']+ed.subtitle_options(data)+['-map','0:s','-c','copy',b],check=True)
            ed.subtitle_qc(data,probe(b))
            data["streams"][1]["width"]=123
            with patch.object(ed.cm,"tool",return_value="ffprobe"):
                ed.verify_subtitle_copy({},a,b,data,probe(b))
