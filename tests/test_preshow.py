import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch
import catalogue as cat
import editions
import preshow as ps


class Feature(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.app=SimpleNamespace(root=Path(tmp.name))
        db=patch.object(cat,'DATA',self.app.root/'private')
        db.start()
        self.addCleanup(db.stop)
        self.folder=cat.library(self.app)/'Film'
        self.folder.mkdir(parents=True)

    def film(self,key='one',layout='Raster 4K',w=3840,h=4410):
        p=self.folder/(key+'.mkv')
        p.write_bytes(b'original')
        tech=dict(layout=layout,width=w,height=h,colour='HDR PQ',hdrOrigin='artificial',
                  fps='24000/1001',duration=111,swap=False,codec='hevc',audio=[],subtitles=[])
        return dict(id=key,movie='movie',title='Film',cut='Cinema',technical=tech,file=p.name,
                    sha256=cat.digest(p),path=str(p),sig=cat.signature(p),rating='U',
                    policy={'decision':'Approved','notes':'secret'})

    def test_formats(self):
        for k,name in editions.FORMATS.items():
            w,h,_=editions.geometry(3840,2160,k)
            e=self.film(layout=name.replace('-',' '),w=w,h=h)
            if k.startswith('seq'):e['technical']['fps']=str(editions.lab.RATES[k])
            doc=ps.document(e)
            self.assertEqual(doc['stereo']['form'],k)
            self.assertTrue(doc['playback']['requiresGlasses'])
            self.assertNotIn('secret',json.dumps(doc))
            self.assertNotIn(str(self.folder),json.dumps(doc))
            if k=='fp1080':self.assertEqual(doc['stereo']['separation'],45)
            if k=='full_tb':self.assertEqual(doc['stereo']['eyeHeight'],2160)
            if k=='half':self.assertEqual(doc['stereo']['eyeWidth'],1920)
            if k=='seq47952':
                self.assertEqual(doc['stereo']['eyeFrameRate'],'24000/1001')
                self.assertEqual(doc['playback']['display']['refreshHz'],'48000/1001')
                self.assertIsNone(doc['playback']['projector']['mode'])

    def test_raster(self):
        e=self.film()
        e['technical']['swap']=True
        d=ps.document(e)
        self.assertEqual(d['stereo']['eyeOrder'],'RL')
        self.assertEqual(d['stereo']['separation'],90)
        self.assertEqual(d['playback']['projector']['mode'],'Frame Packing')
        self.assertTrue(d['playback']['requiresReview'])
        self.assertEqual(d['playback']['player']['scaling'],'normal-size')
        self.assertEqual(d['video']['hdrOrigin'],'artificial')
        del e['technical']['swap']
        self.assertIsNone(ps.document(e)['stereo']['eyeOrder'])

    def test_backfill(self):
        e=self.film()
        with cat.db(True) as c:cat.put(c,'edition:one',e)
        run=lambda:cat.admin(self.app,dict(action='export-preshow'))
        self.assertEqual(run()['created'],1)
        self.assertEqual(run()['unchanged'],1)
        target=self.folder/'one.playback.json'
        target.write_text('{}')
        self.assertEqual(len(run()['skipped']),1)
        self.assertEqual(target.read_text(),'{}')
        target.unlink()
        Path(e['path']).unlink()
        self.assertEqual(len(run()['skipped']),1)
        self.assertFalse(target.exists())

    def test_fallback_permissions_and_availability(self):
        e=self.film()
        alt=self.film('alt','Titan SBS',3840,2160)
        def save():
            with cat.db(True) as c:
                for row in (e,alt):cat.put(c,'edition:'+row['id'],row)
        def read():return cat.viewer(self.app,dict(action='preshow',id='one'),'')
        save()
        self.assertEqual(read()['fallbacks'],[dict(editionId='alt',file='alt.mkv')])
        alt['cut']='Extended'
        save()
        self.assertFalse(read()['fallbacks'])
        alt['cut']='Cinema'
        alt['policy']['decision']='Blocked'
        save()
        self.assertFalse(read()['fallbacks'])
        alt['policy']['decision']='Approved'
        save()
        Path(alt['path']).unlink()
        self.assertFalse(read()['fallbacks'])
        e['policy']['decision']='Blocked'
        save()
        with self.assertRaises(ValueError):read()
