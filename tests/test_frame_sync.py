import os,unittest
from unittest.mock import patch
import cinema as cm, editions, stages
import test_restoration as base

@unittest.skipUnless(os.getenv('CINEMA_MEDIA_TESTS'),'Set CINEMA_MEDIA_TESTS=1')
class StageSync(unittest.TestCase):
    setUp=base.Media.setUp
    ffrun=base.Media.ffrun
    go=base.Media.go

    def test_resume_hdr_then_sixty(self):
        recipe=dict(staged=True,retain=False,preset='Custom',noise=1,detail=2,rate='60',method='interpolate')
        count=editions.packet_count
        def wrong(c,p):
            return count(c,p)-(p.name=='picture-hdr-0.part.mkv')
        with patch.object(editions,'packet_count',wrong),self.assertRaisesRegex(ValueError,'hdr frame count mismatch.*counted'):
            self.go(recipe,'recovery',hdr=True)
        job=cm.find_existing_job(self.src,self.c)
        _,paths,_=cm.job_context(self.c,job)
        restored=paths['work']/'restored.mkv'
        self.assertTrue(restored.exists())
        run=cm.run_cmd
        def check(args,*a,**kw):
            self.assertFalse(str(args[-1]).endswith('restored.part.mkv'))
            return run(args,*a,**kw)
        with patch.object(cm,'run_cmd',check):cm.continue_job(self.c,job)
        self.assertEqual(job['status'],'completed')
        self.assertEqual(count(self.c,cm.Path(job['outputs'][0]['path'])),60)

    def test_repeated_timestamps(self):
        recipe=dict(staged=True,retain=False,stop='hdr')
        run=cm.run_cmd
        def jitter(args,*a,**kw):
            if '-vf' in args and str(args[-1]).endswith('restored.part.mkv'):
                i=args.index('-vf')+1
                args[i]+=r',setpts=if(between(N\,10\,14)\,10\,PTS)'
                args[-1:-1]=['-fps_mode','passthrough']
            return run(args,*a,**kw)
        with patch.object(cm,'run_cmd',jitter):job=self.go(recipe,'jitter',hdr=True)
        self.assertEqual(editions.packet_count(self.c,job['checkpoints']['hdr'][0]['path']),24)
