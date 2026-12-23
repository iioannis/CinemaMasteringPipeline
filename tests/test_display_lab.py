import ctypes, struct, unittest, subprocess
from unittest.mock import patch,Mock
import display_lab as lab

class ModeTest(unittest.TestCase):
    def test_restore(self):
        target=ctypes.create_string_buffer(220)
        struct.pack_into('<IIII',target,172,1920,2205,0,23)
        old=('Altitude',3840,2160,60)
        for height,fail in [(2205,False),(2205,True),(1080,False)]:
            current=('Altitude',1920,height,23.976)
            screens=Mock(side_effect=[{'a':v} for v in (old,current,old)])
            change=Mock()
            action=Mock(side_effect=RuntimeError if fail else None)
            with patch.multiple(lab,mode=Mock(return_value='original'),displays=screens,switch=change),patch('time.sleep'):
                if fail or height!=2205:
                    with self.assertRaises(RuntimeError):lab.temporary('a',target,action)
                else:lab.temporary('a',target,action)
                change.assert_called_with('a','original',4)
                self.assertEqual(action.called,height==2205)

    def test_timeout(self):
        with patch('subprocess.run',side_effect=subprocess.TimeoutExpired('confirm',15)) as run:
            self.assertEqual(lab.preview(('Altitude',1920,1080,60),'player','clip'),'Timed out')
            run.assert_called_once()
