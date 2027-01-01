import tempfile,unittest,time,hashlib
from pathlib import Path
from unittest.mock import patch
import scratch as s

class Scratch(unittest.TestCase):
    def setUp(self):
        td=tempfile.TemporaryDirectory();self.addCleanup(td.cleanup)
        base=Path(td.name).resolve()
        for ctx in (patch.object(s,'DATA',base/'data'),patch.object(s,'free',return_value=2000*s.G)):
            ctx.start();self.addCleanup(ctx.stop)
        self.a=base/'E/CinemaScratch';self.b=base/'C/CinemaScratch'
        self.src=base/'movie.mkv';self.src.write_bytes(b'original')
        self.key=hashlib.sha256(str(self.src).encode()).hexdigest()[:9]+'-free-full-1234567'
        self.job=dict(id=self.key,mode='free',source_analysis=dict(duration=60,fps='24000/1001'))
        self.paths=dict(work=base/'_MasteringWork'/self.key)
        self.out=base/'_CinemaOutput'
        s.save(s.DATA/'settings.json',dict(enabled=True,primary=str(self.a),secondary=str(self.b)))
    def run_job(self,new=True):
        return s.session(self.src,self.job,self.paths,(3840,2160),new)
    def finish(self,missing=False):
        self.out.mkdir()
        dst=self.out/'final.mkv';dst.write_bytes(b'output')
        self.job.update(status='completed',outputs=[dict(path=str(dst),bytes=6)])
        if missing:self.job['outputs'].append(dict(path=str(self.out/'absent.mkv')))
        s.save(self.out/(self.key+'.manifest.json'),self.job)
    def test_resume_and_clean(self):
        with self.assertRaises(RuntimeError),self.run_job():
            a=self.paths['work']
            self.assertTrue(a.is_relative_to(self.a))
            b=s.stage(a,'hdr',[a/'restore'],100)
            self.assertTrue(b.is_relative_to(self.b))
            self.assertEqual(s.stage(a,'motion',[b/'hdr'],100),a)
            s.save(a/'job.json',self.job)
            (b/'hdr').write_bytes(b'123')
            with self.assertRaises(ValueError):s.clean(self.key,True)
            raise RuntimeError('interrupted')
        self.assertEqual(s.report()['jobs'][0]['state'],'failed')
        self.assertEqual(list(s.job_files(self.src)),[a/'job.json'])
        s.configure(dict(enabled=False))
        self.assertEqual(s.existing(self.src,self.out/self.key),a)
        with self.run_job(False):self.finish()
        self.assertFalse(a.exists() or b.exists())
        self.assertTrue((self.out/'final.mkv').exists() and self.src.exists())
    def test_missing_output(self):
        with self.run_job():self.finish(True)
        self.assertEqual(s.get(self.key)['state'],'cleanup pending')
        with self.assertRaises(ValueError):s.clean(self.key)
    def test_marker(self):
        with self.assertRaises(s.control.Cancelled),self.run_job():
            raise s.control.Cancelled()
        self.assertEqual(s.get(self.key)['state'],'cancelled')
        with self.assertRaises(ValueError):s.clean(self.key)
        (self.paths['work']/'.cinema-owner').write_text('foreign')
        with self.assertRaises(ValueError):s.clean(self.key,True)
        self.assertTrue((self.b/'Jobs'/self.key).exists())
    def test_reserve(self):
        with patch.object(s,'free',return_value=s.G):
            with self.assertRaises(ValueError),self.run_job():pass
        self.assertIsNone(s.get(self.key))
    def test_expiry(self):
        with self.assertRaises(ValueError),self.run_job():raise ValueError('failed')
        j=s.get(self.key);j['updated']=time.time()-3*86400;s.save(s.record(self.key),j)
        s.expire();self.assertTrue(s.get(self.key))
        s.configure(dict(enabled=False,days=2));s.expire()
        self.assertIsNone(s.get(self.key))
    def test_legacy(self):
        self.paths['work'].mkdir(parents=True)
        s.save(self.paths['work']/'job.json',self.job)
        with self.run_job(False):pass
        self.assertIsNone(s.get(self.key))
    def test_waiting(self):
        with self.run_job():self.job['status']='await_topaz'
        with self.assertRaises(ValueError):s.clean(self.key,True)
    def test_keep(self):
        s.save(s.DATA/'settings.json',dict(s.policy(),keep=True))
        with self.run_job():self.finish()
        self.assertEqual(s.get(self.key)['state'],'kept')
        s.clean(self.key,True)
        self.assertIsNone(s.get(self.key))
    def test_copy_and_collision(self):
        target=self.src.parent/'copy.mkv'
        with patch.object(s.shutil,'disk_usage') as usage:
            usage.return_value.free=10*s.G
            s.publish(self.src,target)
            self.assertEqual(self.src.read_bytes(),target.read_bytes())
            with self.assertRaises(FileExistsError):s.publish(self.src,target)
            self.assertEqual(target.read_bytes(),b'original')
    def test_live_reserve(self):
        import subprocess,sys
        with self.assertRaisesRegex(RuntimeError,'reserve reached'),self.run_job():
            with patch.object(s,'free',return_value=0):
                subprocess.run([sys.executable,'-c','import time;time.sleep(4)'])
        self.assertEqual(s.get(self.key)['state'],'failed')
        s.control.checkpoint()
