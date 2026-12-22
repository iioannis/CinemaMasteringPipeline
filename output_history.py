"""Non-destructive branch retirement and explicit, single-file removal."""
from pathlib import Path
import hashlib, os, uuid
import cinema

def key(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()

def index(src):
    return src.parent/'_CinemaOutput'/('.history-'+key(str(src))[:24]+'.json')

def read(src):
    try:
        data=cinema.read_json(index(src))
    except FileNotFoundError:
        return {}
    if not isinstance(data,dict):raise ValueError('Invalid output history')
    return data

def location(src,p):
    root=src.parent/'_CinemaOutput'
    return (p.is_absolute() and p.parent==root and p.suffix.lower()=='.mkv'
            and not root.is_symlink() and not p.is_symlink()
            and root.resolve()==src.parent.resolve()/'_CinemaOutput'
            and p.resolve().parent==root.resolve() and p.resolve()!=src.resolve())

def inspect(src,job,o,records):
    p=Path(o.get('path',''))
    if o.get('removed') or not location(src,p):return None
    ident=key(str(src)+'\0'+job['id']+'\0'+str(p))
    rec=records.get(ident,{})
    try:stat=p.stat()
    except FileNotFoundError:stat=None
    except OSError:return None
    size=o.get('bytes') or 0
    missing=stat is None
    if not missing and (not p.is_file() or stat.st_size<1024 or (size and size!=stat.st_size)):return None
    eye=bool(o.get('eye') or '_eye_' in p.name.lower())
    deleted=missing and bool(rec.get('deleted'))
    return dict(output_id=ident,job_id=job['id'],path=str(p),name=p.name,
        missing=missing,deleted=deleted,retired=rec.get('retired',''),
        stereo=o.get('stereo'),sample=job.get('sample',0),sample_at=job.get('sample_at',0),
        is_stereo_eye=eye,is_hdr=o.get('is_hdr',job.get('hdr_experiment',False)),
        size_gb=round((size if missing else stat.st_size)/1024**3,3),
        can_delete=bool(not missing and size and not eye and p.name.lower().startswith(src.stem.lower()+'__')
                        and not p.samefile(src)),
        links=stat.st_nlink if stat else 0,
        fingerprint=key(str((ident,stat.st_dev,stat.st_ino,stat.st_size,stat.st_mtime_ns))) if stat else '')

def change(app,data):
    with app.lock:
        m=app.movie(data['movie_id'])
        src=Path(m['path'])
        rows={o['output_id']:o for o in m['history']}
        ids=data.get('ids')
        if not isinstance(ids,list) or not ids or not all(isinstance(i,str) and i in rows for i in ids):
            raise ValueError('Output unavailable. Refresh and retry.')
        if any(rows[i]['is_stereo_eye'] for i in ids):raise ValueError('Eye masters are protected.')
        records=read(src)
        action=data.get('action')
        if action=='retire':
            group=uuid.uuid4().hex
            for i in ids:
                if rows[i]['retired']:raise ValueError('Already retired. Refresh first.')
                records.setdefault(i,{})['retired']=group
        elif action=='restore':
            group=rows[ids[0]]['retired']
            if not group:raise ValueError('Branch is active.')
            for rec in records.values():
                if rec.get('retired')==group:rec.pop('retired')
        elif action=='delete':
            i=ids[0];o=rows[i];p=Path(o['path'])
            if len(ids)!=1 or not o['can_delete'] or data.get('confirm')!=o['name'] or data.get('fingerprint')!=o['fingerprint']:
                raise ValueError('File changed or confirmation missing. Refresh first.')
            if any(t.get('status') in ('running','waiting','pending') and
                   (m['id'] in t.get('inputs',[]) or t.get('source_id')==m['id'] or
                    str(p) in str(t.get('options',{}))) for t in app.queue):
                raise ValueError('Finish queued work for this movie before deleting.')
            if any(j['status']!='completed' and (str(p) in (j.get('topaz_input') or []) or j.get('base_path')==str(p)) for j in m['jobs']):
                raise ValueError('An unfinished job uses this output.')
            if not location(src,p) or p.samefile(src):raise ValueError('Protected path.')
            records.setdefault(i,{})['deleted']=True
            cinema.write_json(index(src),records)
            try:p.unlink()
            except OSError:
                records[i].pop('deleted',None)
                cinema.write_json(index(src),records)
                raise
            return {'ok':True}
        else:raise ValueError('Unknown output action.')
        cinema.write_json(index(src),records)
        return {'ok':True}
