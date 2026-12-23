"""Short-lived cancellable operations outside the movie queue."""
import sys,json
from pathlib import Path
import cinema as cm, subtitle_manager as sm, alignment
def main():
    folder=Path(sys.argv[1])
    opts=cm.read_json(folder/'input.json')
    c=cm.config(cm.HERE/'config.json')
    def progress(msg):cm.write_json(folder/'status.json',dict(message=msg))
    kind=opts.pop('kind')
    if kind=='sync':result=alignment.analyze(c,progress=progress,**opts)
    elif kind=='ocr':result=sm.extract(c,Path(opts['path']),opts['index'],progress,opts['lang'])
    elif kind=='test':
        import stereo_lab
        result=dict(path=str(stereo_lab.make(c,opts['form'],rate=opts.get('rate','24'),swap=opts['swap'])))
    else:raise ValueError('Unknown operation')
    cm.write_json(folder/'result.json',result)
if __name__=='__main__':main()
