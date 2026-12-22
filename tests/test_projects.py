import os, unittest,tempfile,subprocess,threading,importlib.util
from pathlib import Path
from types import SimpleNamespace
import projects, alignment

class Projects(unittest.TestCase):
 def setUp(self):
    d=tempfile.TemporaryDirectory();self.addCleanup(d.cleanup)
    self.path=p=Path(d.name)
    self.app=SimpleNamespace(projects=[],movie=lambda mid:mid,lock=threading.RLock(),project_path=p/'projects.json',operations={},scan={'running':True},stop_scan=threading.Event(),worker_current='0',cancel_flag=p/'flag',queue=[dict(id=str(i),source_id=m,status=s) for i,(m,s) in enumerate(zip('abbc',['running','waiting','pending','pending']))])
 def test_scope(self):
    app=self.app
    projects.save(app,dict(name='Film',members=['a','b']))
    app.operations['op']=dict(path=self.path,mid='b',kind='ocr')
    projects.stop(app,'cancel_workflow','1')
    self.assertTrue(app.cancel_flag.exists() and (self.path/'cancel').exists())
    self.assertEqual([t['status'] for t in app.queue],['running','cancelled','cancelled','pending'])
    self.assertTrue(app.paused)
    projects.stop(app,'cancel_all',None)
    self.assertTrue(app.stop_scan.is_set())
    self.assertEqual(app.queue[-1]['status'],'cancelled')
 @unittest.skipUnless(importlib.util.find_spec('numpy'),'needs numpy')
 def test_drift(self):
    def report(values):return alignment.classify([dict(time=i*60,offset=v,score=.9,reliable=True) for i,v in enumerate(values)])
    self.assertFalse(report(range(0,140,20))['auto'])
    self.assertFalse(report([0]*3+[100]*4)['auto'])
    self.assertTrue(report([210]*7)['auto'])
    import numpy as np
    self.assertIsNone(alignment.measure(np.zeros(9000),np.zeros(9000),8000,5))
 @unittest.skipUnless(os.getenv('CINEMA_MEDIA_TESTS') and importlib.util.find_spec('numpy'),'optional media')
 def test_match(self):
    paths=[]
    for delay in (0,250):
        p=self.path/f'{delay}.mkv';paths.append(str(p))
        subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=s=160x90:r=24:d=16','-f','lavfi','-i','anoisesrc=seed=42:duration=16:sample_rate=8000','-af',f'adelay={delay}:all=1,atrim=duration=16','-c:v','ffv1','-c:a','flac',str(p)],check=True)
    r=projects.auxiliary(self.app,'sync','a',base=paths[0],donor=paths[1],a=0,b=0)
    self.assertEqual((r['auto'],r['offset']),(True,-250),r)
 def test_aux_cancel(self):
    self.cancel_worker('import time\nwhile True:time.sleep(.05)\n')
 def test_aux_tool_cancel(self):
    self.cancel_worker('import subprocess,sys\nsubprocess.run([sys.executable,"-c","import time;time.sleep(60)"])\n')
 def cancel_worker(self,script):
    from unittest.mock import patch
    import cinema,time
    (self.path/'auxiliary.py').write_text(script)
    (self.path/'job_control.py').write_bytes((cinema.HERE/'job_control.py').read_bytes())
    errors=[]
    def launch():
        try:projects.auxiliary(self.app,'sync','a')
        except ValueError as exc:errors.append(str(exc))
    with patch.object(cinema,'HERE',self.path):
        thread=threading.Thread(target=launch);thread.start()
        for i in range(100):
            if projects.status(self.app):break
            time.sleep(.02)
        time.sleep(.2)
        projects.stop(self.app,'cancel_operation',next(iter(self.app.operations)))
        thread.join(5)
        self.assertEqual(errors,['Operation cancelled.'])
        self.assertFalse(self.app.operations)
