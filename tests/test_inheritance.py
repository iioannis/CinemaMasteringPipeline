import tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import catalogue as cat

class Inheritance(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        root=Path(tmp.name)
        db=patch.object(cat,'DATA',root/'data');db.start();self.addCleanup(db.stop)
        self.src=root/'Source.mkv';self.src.write_bytes(b'source')
        self.movie=dict(id='m',path=str(self.src),title='Film',outputs=[])
        self.app=SimpleNamespace(root=root,projects=[],movie=lambda _:self.movie)
        self.fields=dict(title='Film',rating='PG',cut='Theatrical',decision='Approved',family=True,guests=True)
        self.save()
        self.folder=cat.library(self.app)/'Film';self.folder.mkdir(parents=True)
        for name in ('one','two'):
            p=self.folder/(name+'.mkv');p.write_bytes(b'film')
            e=dict(id=name,mid='m',path=str(p),file=p.name,sig=cat.signature(p),title='Film',movie='id',
                   cut='Theatrical',rating='PG',policy=dict(decision='Approved'),edition=name,
                   link=dict(sig=cat.signature(self.src),cut='theatrical'))
            with cat.db(True) as c:cat.put(c,'edition:'+name,e)
    def save(self,**data):
        return cat.admin(self.app,dict(action='save',mid='m',fields={**self.fields,**data}))
    def load(self):
        return cat.admin(self.app,dict(action='load',mid='m'))
    def test_source_replaced(self):
        self.src.write_bytes(b'other content')
        self.assertNotIn('_inherit',self.load()['fields'])
        self.assertEqual(self.save()['detached'],2)
    def test_other_cut(self):
        self.assertEqual(self.save(cut='Uncut')['detached'],2)
        r=self.load();e=r['editions'][0]
        with self.assertRaises(ValueError):
            cat.admin(self.app,dict(action='follow',id=e['id'],mid='m',revision=e['revision'],
                      confirmed=True,defaultsRevision=r['defaultsRevision']))
    def test_rollback(self):
        side=self.folder/'one.nfo';side.write_bytes(b'old')
        def writes(p,e):
            if e['id']=='two':raise OSError('disk full')
            return {side:b'new'}
        with patch.object(cat,'sidecars',side_effect=writes),self.assertRaises(OSError):
            self.save(title='New title')
        self.assertEqual(side.read_bytes(),b'old')
        self.assertEqual(self.load()['fields']['title'],'Film')
        self.assertTrue(all(e['fields']['title']=='Film' for e in self.load()['editions']))
    def test_override(self):
        e=self.load()['editions'][0]
        cat.admin(self.app,dict(action='update',mid='m',id=e['id'],revision=e['revision'],fields=dict(decision='Blocked')))
        self.assertEqual(self.save(supervision=True)['updated'],1)
        independent=next(e for e in self.load()['editions'] if not e['linked'])
        self.assertEqual(independent['fields']['decision'],'Blocked')
    def test_lineage(self):
        src=cat.cm.file_descriptor(self.src)
        original=dict(status='completed',source_analysis=dict(source=src,duration=3600))
        for kind in ('pipeline','sbs','edition'):
            raw=dict(original,kind=kind,plan=dict(source=src,base=src,tracks=[dict(file=src)]))
            self.assertEqual(cat.lineage(self.movie,self.fields,raw),3600)
        for changes in [dict(sample=5),dict(kind='audio'),dict(cut='Director'),dict(audio_edition=src),
                        dict(plan=dict(tracks=[dict(donor=True)])),dict(source_analysis={})]:
            self.assertFalse(cat.lineage(self.movie,self.fields,dict(original,**changes)))
        parent=self.folder/'parent.json';cat.cm.write_json(parent,original)
        self.assertEqual(cat.lineage(self.movie,self.fields,dict(kind='topaz_post',status='completed',
            source=str(self.src),source_manifest=str(parent))),3600)
    def test_unproven_derivative(self):
        spec=cat.plan(self.app,self.movie,'');spec['same']=False
        cat.bind(spec,spec['data'],automatic=True)
        self.assertNotIn('link',spec)
        self.assertEqual(spec['data']['decision'],'Blocked')
        self.assertFalse(spec['data']['guests'])
