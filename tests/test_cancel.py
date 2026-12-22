from pathlib import Path
import tempfile,unittest,sys,threading,subprocess,time,shutil
import dashboard as d
from unittest.mock import patch

class Cancellation(unittest.TestCase):
    @unittest.skipUnless(shutil.which('ffmpeg'),'requires FFmpeg on PATH')
    def test_running(self):
        with tempfile.TemporaryDirectory() as td,patch.object(d,'APP_DIR',Path(td)):
            root=Path(td)
            script=root/'test.py'
            script.write_text("""import tempfile,subprocess,job_control,sys
from pathlib import Path
root=Path(__file__).parent
tmp=root/'movie.part.mkv'
job_control.partial(tmp)
job_control.partial(root/'kept.mkv')
with tempfile.TemporaryDirectory(dir=root,prefix='_Greek-') as td:
    subprocess.run(['ffmpeg','-nostdin','-v','error','-re','-f','lavfi','-i','color=size=320x180:duration=20','-c:v','ffv1',str(tmp)],check=True)
""")
            keep=root/'kept.mkv';keep.write_bytes(b'original')
            app=d.Dashboard.__new__(d.Dashboard)
            app.lock=threading.RLock();app.cv=threading.Condition(app.lock)
            app._stop=False;app.paused=False;app.pause_on_error=False
            app._save_queue=lambda:None
            finished=threading.Event()
            app.rescan=finished.set
            app._command=lambda t:[sys.executable,'-u',str(script)]
            app.queue=[dict(id=str(n),status='pending',action='greek',options={},log=str(root/'log')) for n in (1,2)]
            other=subprocess.Popen([sys.executable,'-c','import time;time.sleep(30)'])
            th=threading.Thread(target=app.worker_loop,daemon=True);th.start()
            try:
                for _ in range(150):
                    if (root/'movie.part.mkv').exists() or finished.is_set():break
                    time.sleep(.05)
                self.assertTrue((root/'movie.part.mkv').exists(),(root/'log').read_text())
                with self.assertRaises(ValueError):app.queue_control('cancel','2')
                app.queue_control('cancel','1')
                self.assertTrue(finished.wait(6))
                self.assertEqual([x['status'] for x in app.queue],['cancelled','pending'],(root/'log').read_text())
                self.assertTrue(app.paused)
                self.assertIsNone(other.poll())
                self.assertFalse((root/'movie.part.mkv').exists())
                self.assertFalse(list(root.glob('_Greek-*')))
                self.assertEqual(keep.read_bytes(),b'original')
                with self.assertRaises(ValueError):app.queue_control('cancel','1')
            finally:
                other.kill();other.wait()
                with app.cv:app._stop=True;app.cv.notify_all()
                th.join(3)
