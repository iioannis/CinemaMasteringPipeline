"""Named projects group library IDs without moving or rewriting media."""
import sys, subprocess, tempfile, uuid, re
from pathlib import Path
import cinema as cm
from film_tools import require

def group(app,mid):
    return next((p for p in app.projects if mid in p['members']),None)

def save(app,data):
    name=str(data.get('name','')).strip()
    ids=list(dict.fromkeys(data.get('members',[])))
    require(1<=len(ids)<=64 and 0<len(name)<=150,'Choose sources and a project name.')
    for mid in ids:app.movie(mid)
    with app.lock:
        key=data.get('id')
        current=next((p for p in app.projects if p['id']==key),None)
        require(not key or current,'Project no longer exists.')
        require(all(group(app,mid) in (None,current) for mid in ids),'A source already belongs to another project. Edit that project first.')
        p=dict(id=key or uuid.uuid4().hex[:12],name=name,members=ids)
        new=[x for x in app.projects if x!=current]+[p]
        cm.write_json(app.project_path,new);app.projects=new
        return p

def auxiliary(app,kind,mid,**kwargs):
    with tempfile.TemporaryDirectory(dir=app.project_path.parent,prefix='operation-') as td:
        folder=Path(td);key=uuid.uuid4().hex[:12]
        cm.write_json(folder/'input.json',dict(kind=kind,**kwargs))
        with app.lock:
            app.operations[key]=dict(path=folder,kind=kind,mid=mid)
        try:
            cmd=[sys.executable,'-u',str(cm.HERE/'job_control.py'),str(folder/'cancel'),str(cm.HERE/'auxiliary.py'),td]
            with (folder/'log').open('wb') as log:
                code=subprocess.call(cmd,stdout=log,stderr=subprocess.STDOUT,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            if code in (125,126):raise ValueError('Operation cancelled.')
            if code:
                with (folder/'log').open('rb') as f:
                    f.seek(max(0,f.seek(0,2)-800))
                    raise ValueError(f.read().decode(errors='replace').strip().splitlines()[-1] or 'Operation failed.')
            return cm.read_json(folder/'result.json')
        finally:
            with app.lock:app.operations.pop(key,None)

def status(app):
    with app.lock:
        result=[]
        for key,x in app.operations.items():
            try:msg=cm.read_json(x['path']/'status.json')['message']
            except (OSError,ValueError):msg='Working'
            result.append(dict(id=key,kind=x['kind'],movie_id=x['mid'],message=msg))
        return result

def stop(app,action,key):
    if action=='cancel_scan':
        if app.scan['running']:app.stop_scan.set()
        return
    if action=='cancel_operation':
        if key in app.operations:(app.operations[key]['path']/'cancel').touch()
        return
    if action=='cancel_all':
        selected=app.queue;ids=None
        app.stop_scan.set()
    else:
        task=next((t for t in app.queue if t['id']==key),None)
        require(task,'Workflow no longer available.')
        mid=task['source_id'];project=group(app,mid)
        ids=set(project['members'] if project else [mid])
        selected=[t for t in app.queue if t['source_id'] in ids or (task.get('project') and t.get('project')==task['project'])]
    for op in app.operations.values():
        if ids is None or op['mid'] in ids:(op['path']/'cancel').touch()
    for t in selected:
        if t['status']=='running' and app.worker_current==t['id'] and app.cancel_flag:
            app.cancel_flag.touch()
            t.update(cancel_requested=True,message='Stopping workflow…')
        elif t['status'] in ('pending','waiting','interrupted'):
            t.update(status='cancelled',message='Workflow cancelled. Existing files retained.',finished_utc=cm.now())
    app.paused=True
