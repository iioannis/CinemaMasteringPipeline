"""A file-based shutdown request can only address this particular dashboard instance."""
import os, threading, uuid, json, contextlib
from pathlib import Path

class ManagedServer:
    draining=False

    @contextlib.contextmanager
    def register(self, data):
        self.marker=data/'dashboard-instance.json'
        self.ticket=uuid.uuid4().hex
        self.request_file=data/('stop-'+self.ticket)
        tmp=self.marker.with_suffix('.writing')
        tmp.write_text(json.dumps(dict(pid=os.getpid(),port=self.server_port,
            root=str(data.parent.resolve()),ticket=self.ticket)),encoding='utf8')
        tmp.replace(self.marker)
        try:
            yield
        finally:
            self.request_file.unlink(missing_ok=True)
            self.marker.unlink(missing_ok=True)

    def service_actions(self):
        if self.draining or not self.request_file.is_file(): return
        app=self.app
        with app.cv:
            import playback
            if playback.LOCK.locked():return
            proc=getattr(app,"display_proc",None)
            if proc and proc.poll() is None:return
            if app.worker_current or app.lab_lock.locked() or app.subtitle_lock.locked():
                return
            self.draining=True
            app._stop=True
            app.stop_scan.set()
            app.cv.notify_all()
            app._save_queue()
        threading.Thread(target=self.shutdown,daemon=True).start()
