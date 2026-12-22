import unittest
import dashboard as d

class Samples(unittest.TestCase):
    def plan(self,scope,length=30,start=0,total=7200):
        opt=d.Dashboard._settings_for(None,dict(scope=scope,sample=length,sample_at=start))
        return d.sample_plan(dict(title='Test',meta=dict(duration_seconds=total)),opt)
    def test_quick(self):
        self.assertEqual(self.plan('quick')[0]['sample_at'],300)
        self.assertEqual(self.plan('quick',total=61)[0]['sample_at'],6)
    def test_start_zero(self):
        self.assertEqual(self.plan('single')[0]['sample_at'],0)
    def test_three(self):
        self.assertEqual([o['sample_at'] for o in self.plan('multi')],[1065,3585,6105])
        self.assertEqual([o['sample_at'] for o in self.plan('multi',total=90)],[0,30,60])
    def test_no_accidental_full(self):
        for scope,length,start in [('single',0,0),('single',30,7180),('multi',2500,0),('single',30,float('nan')),('multi',0,0)]:
            with self.assertRaises(ValueError):self.plan(scope,length,start)
        self.assertEqual(self.plan('full',0)[0]['sample'],0)
    def test_no_unverified_play(self):
        with self.assertRaises(ValueError):d.play_sample(dict(outputs=[]),'no','movie.mkv')
    def test_batch_defaults(self):
        for choices in ({}, {'scope':'full','sample_at':300}):
            opt=d.Dashboard._settings_for(None,choices)
            for title in ['A','B']:
                planned=d.sample_plan(dict(title=title),opt)
                self.assertEqual(len(planned),1)
                self.assertEqual((planned[0]['scope'],planned[0]['sample'],planned[0]['sample_at']),('full',0,0))
