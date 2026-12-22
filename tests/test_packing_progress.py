import unittest
from dashboard import packing_progress

class Packing(unittest.TestCase):
    def test_sample(self):
        task={};metrics={}
        for line in ['[3D] Encoding 7200 24','frame=3600','fps=12','speed=0.5x','progress=continue']:
            packing_progress(task,line,metrics)
        self.assertEqual(task['packing']['overall_percent'],50)
        self.assertEqual(task['packing']['eta_seconds'],300)
        packing_progress(task,'progress=end',metrics)
        packing_progress(task,'[3D] Verifying MKV',metrics)
        self.assertEqual(task['packing'],{'stage':'Verifying MKV'})
    def test_unknown_speed(self):
        task={};metrics={}
        for line in ['[3D] Encoding 60 60','speed=N/A','frame=0','progress=continue']:
            packing_progress(task,line,metrics)
        self.assertNotIn('eta_seconds',task['packing'])
