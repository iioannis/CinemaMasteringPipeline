import unittest, tempfile, threading, json
from pathlib import Path
from types import SimpleNamespace
import dashboard as d,output_history as h

class History(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root=Path(tmp.name)
        self.src=root/'Film.mkv';self.src.write_bytes(b'original')
        out=root/'_CinemaOutput';out.mkdir()
        self.paths=[out/('Film__'+n+'.mkv') for n in ('half','sample','Topaz','X_left_eye_X')]
        for i,p in enumerate(self.paths):
            p.write_bytes(bytes([i])*2048)
            j=dict(id=str(i),kind='sbs',mode='sbs',status='completed',source_analysis=dict(source=dict(path=str(self.src))),outputs=[dict(path=str(p),bytes=2048,playback=i!=3)])
            (out/(str(i)+'.manifest.json')).write_text(json.dumps(j))
        self.app=SimpleNamespace(movie=lambda _:d.source_summary(self.src,None),lock=threading.RLock(),queue=[])
    def row(self,i):
        return next(o for o in self.app.movie(None)['history'] if o['job_id']==str(i))
    def request(self,i):
        r=self.row(i)
        return dict(movie_id='movie',action='delete',ids=[r['output_id']],confirm=r['name'],fingerprint=r['fingerprint'])
    def test_retire_restore(self):
        ids=[self.row(i)['output_id'] for i in [0,1]]
        h.change(self.app,dict(movie_id='movie',action='retire',ids=ids))
        self.assertTrue(self.row(0)['retired'])
        self.assertFalse(self.row(2)['retired'])
        h.change(self.app,dict(movie_id='movie',action='restore',ids=ids[:1]))
        self.assertFalse(self.row(1)['retired'])
        self.assertTrue(all(p.exists() for p in self.paths))
    def test_delete_and_external_loss(self):
        h.change(self.app,self.request(0))
        self.assertFalse(self.paths[0].exists())
        self.assertTrue(self.row(0)['deleted'])
        self.assertTrue(all(p.exists() for p in self.paths[1:]))
        self.assertEqual(self.src.read_bytes(),b'original')
        self.paths[1].unlink()
        self.assertTrue(self.row(1)['missing'])
        self.assertFalse(self.row(1)['deleted'])
        self.paths[1].write_bytes(b'x'*2048)
        self.assertFalse(self.row(1)['missing'])
    def test_refusals(self):
        for req in [self.request(3),dict(self.request(0),confirm='wrong'),dict(self.request(0),fingerprint='old')]:
            with self.assertRaises(ValueError):h.change(self.app,req)
        self.app.queue=[dict(source_id=d.uid(self.src),status='running')]
        with self.assertRaises(ValueError):h.change(self.app,self.request(0))
        self.assertTrue(all(p.exists() for p in self.paths))
