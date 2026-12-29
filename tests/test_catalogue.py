from pathlib import Path
import tempfile,unittest,os,subprocess
from types import SimpleNamespace
from unittest.mock import patch
import catalogue as cat, cinema as cm, editions, dashboard, xml.etree.ElementTree as ET
class Library(unittest.TestCase):
 def setUp(self):
    temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup);self.root=Path(temp.name)
    mock=patch.object(cat,'DATA',self.root/'data');mock.start();self.addCleanup(mock.stop)
    self.app=SimpleNamespace(root=self.root,projects=[])
    self.e=dict(id='one',title='Film',rating='PG',policy=dict(decision='Review'))
 def test_access(self):
    def ok():return cat.allowed(self.e,'Genevieve',{})
    self.assertFalse(ok());self.e['rating']='U';self.assertTrue(ok())
    self.e['rating']='Unrated';self.assertFalse(ok())
    self.e['policy']['decision']='Approved';self.assertTrue(ok())
    self.e['policy']['minimum']=9;self.assertFalse(ok())
    self.e['policy'].update(minimum=4,supervision=True);self.assertFalse(ok())
    self.e['policy'].update(supervision=False,decision='Blocked');self.assertFalse(ok())
 def test_pin(self):
    cat.admin(self.app,dict(action='settings',age=6,automatic=['U'],style='Detailed',pin='987654'))
    self.assertFalse(cat.granted(''))
    with self.assertRaises(ValueError):cat.login('123456')
    self.assertTrue(cat.granted(cat.login('987654')['token']))
    with self.assertRaises(ValueError):cat.viewer(self.app,dict(profile='Ioannis'),'')
 def test_selections(self):
    self.assertEqual(len(editions.FORMATS),12)
    for k in editions.FORMATS:self.assertEqual(editions.settings({'stereo':{'form':k}})['form'],k)
    s=(cm.HERE/'ui'/'index.html').read_text()
    self.assertNotIn(' title="',s)
    for key in ['sbsForm','labForm','stereoForm']:
        opts=s.split('id="'+key+'"')[1].split('</select>')[0]
        self.assertEqual(opts.count('[Experimental]'),9)
        self.assertNotIn('disabled',opts)
 def test_edition_gate(self):
    folder=cat.library(self.app)/'Film';folder.mkdir(parents=True)
    p=folder/'test.mkv';p.write_bytes(b'film')
    self.e.update(sig=cat.signature(p),path=str(p),movie='film',file=p.name)
    with cat.db(True) as c:
        cat.put(c,'edition:one',self.e)
        cat.put(c,'edition:two',dict(self.e,id='two',rating='U'))
    self.assertEqual([x['id'] for x in cat.viewer(self.app,{},'')['editions']],['two'])
    with self.assertRaises(ValueError):cat.viewer(self.app,dict(action='play',id='one'),'')
    self.assertEqual(len(cat.childfeed(self.app)),1)
    p.write_bytes(b'changed')
    self.assertFalse(cat.childfeed(self.app))
 @unittest.skipUnless(os.getenv('CINEMA_MEDIA_TESTS'),'media tests')
 def test_publish(self):
    p=self.root/'film.mkv'
    subprocess.run(['ffmpeg','-loglevel','error','-f','lavfi','-i','color=s=320x180:r=24:d=1','-f','lavfi','-i','sine=duration=1','-c:v','ffv1','-c:a','flac',str(p)],check=True)
    m=dict(id='x',title='Sample',path=str(p),outputs=[])
    self.app.movie=lambda mid:m
    d=dict(title='Sample',rating='PG',year='2011',decision='Approved',notes='never export',cut='Theatrical',edition='Cinema',imdb='tt100')
    cat.admin(self.app,dict(action='save',mid='x',fields=d))
    spec=cat.plan(self.app,m,'');cat.run(spec);cat.run(spec)
    files=list(cat.library(self.app).glob('*/*.mkv'))
    self.assertEqual(len(files),2)
    self.assertTrue(any('[v2]' in f.name for f in files))
    for f in files:
        feature=cm.read_json(f.with_suffix('.playback.json'))
        self.assertEqual(feature['file'],f.name)
        self.assertEqual(feature['video']['frameRate'],'24')
        self.assertEqual(feature['sha256'],cat.digest(f))
        self.assertNotIn('never export',str(feature))
        self.assertFalse(feature['stereo']['enabled'])
        side=f.with_suffix('.cinema.json')
        self.assertNotIn('never export',side.read_text())
        self.assertEqual(cm.read_json(side)['sha256'],cat.digest(f))
        self.assertEqual(ET.parse(f.with_suffix('.nfo')).findtext('mpaa'),'UK:PG')
    self.assertEqual(len(cat.childfeed(self.app)),2)
    with cat.db(True) as c:c.execute("delete from records where k like 'edition:%'")
    self.assertEqual(cat.restore(self.app)['count'],2)
    self.assertFalse(cat.childfeed(self.app))
 def test_private_edit_and_conflicts(self):
    folder=cat.library(self.app)/'Film';folder.mkdir(parents=True)
    p=folder/'test.mkv';p.write_bytes(b'film')
    self.e.update(sig=cat.signature(p),path=str(p),movie='film',file=p.name,mid='x')
    with cat.db(True) as c:
        cat.put(c,'edition:one',self.e)
        cat.put(c,'edition:two',dict(self.e,id='two'))
    change=dict(revision=cat.revision(self.e),fields=dict(supervision=True,plot=''))
    with patch.object(cat,'replace_record',side_effect=AssertionError):
        cat.update_edition(self.app,self.e,change)
    with self.assertRaises(ValueError):cat.update_edition(self.app,self.e,change)
    with cat.db() as c:
        self.assertTrue(cat.read(c,'edition:one')['policy']['supervision'])
        self.assertNotIn('supervision',cat.read(c,'edition:two')['policy'])
 def test_rollback_on_commit_failure(self):
    folder=cat.library(self.app)/'Film';folder.mkdir(parents=True)
    p=folder/'test.mkv';p.write_bytes(b'film')
    side=p.with_suffix('.nfo');side.write_bytes(b'old')
    self.e.update(sig=cat.signature(p),path=str(p),movie='film',file=p.name,mid='x',technical={'layout':'2D'})
    with cat.db(True) as c:cat.put(c,'edition:one',self.e)
    tmp=self.root/'new';tmp.write_bytes(b'new')
    with patch.object(cat.preshow,'document',return_value={}),patch.object(cat,'put',side_effect=OSError),self.assertRaises(OSError):
        cat.replace_record(cat.library(self.app),self.e,dict(self.e),media=tmp)
    self.assertEqual(p.read_bytes(),b'film')
    self.assertEqual(side.read_bytes(),b'old')
    self.assertFalse(p.with_suffix('.cinema.json').exists())
