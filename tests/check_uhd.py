import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import numpy as np, reconstruction as r, tempfile,subprocess
from pathlib import Path
import cinema as cm
with tempfile.TemporaryDirectory() as td:
 folder=Path(td)
 files=[]
 a=(np.random.default_rng(42).integers(50,210,(2160,3840),dtype='uint8'))
 b=r.blur(a.astype(float)).astype('uint8')
 for i,img in enumerate([b,np.roll(b,5,axis=1),a]):
    p=folder/f'{i}.mkv';files.append(p)
    subprocess.run(['ffmpeg','-loglevel','error','-f','rawvideo','-s','3840x2160','-pix_fmt','gray','-r','24','-i','-','-vf','format=yuv420p10le','-c:v','ffv1',str(p)],input=img.tobytes()*5,check=True)
 print(r.reconstruct(cm.config(cm.HERE/'config.json'),dict(reference_ms=0),files[:2],files[-1],folder,print))
