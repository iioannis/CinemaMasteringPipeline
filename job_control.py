"""Cooperative cancellation, installed only in a dedicated dashboard worker."""
import _thread
import os, subprocess, sys, runpy, threading
from pathlib import Path
from contextlib import contextmanager

class Cancelled(BaseException):
    pass

_flag=None
_lock=threading.Lock()
_tools=set()
_partial=set()
_stop=threading.Event()
_done=threading.Event()
_ack=threading.Event()

_space_error=None
def space_abort(message):
    global _space_error
    _space_error=message
    with _lock:tools=list(_tools)
    for p in tools:
        try:
            if p.poll() is None:p.kill()
        except OSError:pass

def space_reset():
    global _space_error
    _space_error=None

def space_check():
    if _space_error:raise RuntimeError(_space_error)

def checkpoint():
    space_check()
    if _flag and (_stop.is_set() or _flag.exists()):
        _stop.set()
        raise Cancelled()

def partial(path):
    if _flag and not os.path.lexists(path):
        _partial.add(Path(path))

@contextmanager
def demux(folder):
    if not _flag:
        yield
        return
    before=set(folder.iterdir())
    try:
        yield
    except Cancelled:
        for p in set(folder.iterdir())-before:
            if p.is_file() and p.suffix.lower() in ('.264','.h264','.mvc'):
                _partial.add(p)
        raise

class Tool(subprocess.Popen):
    def __init__(self,*args,**kwargs):
        with _lock:
            checkpoint()
            if os.name!='nt':kwargs['start_new_session']=True
            super().__init__(*args,**kwargs)
            _tools.add(self)
    def wait(self,*args,**kwargs):
        rc=super().wait(*args,**kwargs)
        with _lock:_tools.discard(self)
        space_check()
        return rc
    def __exit__(self,*args):
        super().__exit__(*args)
        if not args[0] or _stop.is_set():checkpoint()

def watch():
    while not _done.wait(.15):
        if not _flag.exists():continue
        _stop.set()
        with _lock:tools=list(_tools)
        for p in tools:
            if p.poll() is not None:continue
            try:
                if os.name=='nt':
                    # The video tools are direct children, including both pipeline ends.
                    p.kill()
                else:
                    import signal
                    os.killpg(p.pid,signal.SIGKILL)
            except OSError as exc:
                if p.poll() is None:print('[CANCEL] Unable to stop tool:',exc)
        # Wake Python-only work that doesn't launch a child or report progress.
        if not tools and Path(sys.argv[0]).name=='auxiliary.py' and not _ack.wait(1.5):
            _thread.interrupt_main()
        return

def main():
    global _flag
    _flag=Path(sys.argv[1])
    sys.argv=sys.argv[2:]
    subprocess.Popen=Tool
    monitor=threading.Thread(target=watch,daemon=True)
    monitor.start()
    try:
        checkpoint()
        try:runpy.run_path(sys.argv[0],run_name='__main__')
        except (KeyboardInterrupt,Exception):
            checkpoint()
            raise
    except Cancelled:
        _ack.set()
        _flag.touch()
        monitor.join()
        for p in list(_tools):
            if p.poll() is None:p.kill()
            p.wait()
        errors=[]
        for path in _partial:
            try:path.unlink(missing_ok=True)
            except OSError as exc:errors.append(str(exc))
        for error in errors:print('[CLEANUP]',error)
        print('[CANCEL] Job stopped. Committed files retained.')
        return 126 if errors else 125
    finally:
        _ack.set()
        _done.set()
        monitor.join()

if __name__=='__main__':
    sys.modules['job_control']=sys.modules[__name__]
    sys.exit(main())
