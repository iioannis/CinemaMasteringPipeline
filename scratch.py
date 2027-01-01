"""Private per-job SSD workspaces. No cleanup by directory discovery."""
from pathlib import Path
import contextlib,hashlib,json,os,re,secrets,shutil,stat,threading,time
import job_control as control

DATA=Path(__file__).resolve().parent/'dashboard-data'/'scratch'
G=1024**3
DEFAULT=dict(enabled=False,primary=r'E:\CinemaScratch',secondary=r'C:\CinemaScratch',
             reserve1=300,reserve2=400,keep=False,days=0)
ID=re.compile(r'[a-zA-Z0-9][a-zA-Z0-9_-]{1,140}')
def load(p):
    return json.loads(p.read_text(encoding='utf-8-sig'))
def save(p,obj):
    p.parent.mkdir(parents=True,exist_ok=True)
    tmp=p.with_suffix('.'+secrets.token_hex(6)+'.tmp')
    tmp.write_text(json.dumps(obj,ensure_ascii=False),encoding='utf8')
    tmp.replace(p)
def policy():
    path=DATA/'settings.json'
    return {**DEFAULT,**load(path)} if path.exists() else dict(DEFAULT,enabled=(
        os.name=='nt' and (DATA.parent.parent/'REVISION').is_file()
        and Path('E:/').is_dir() and Path('C:/').is_dir()
        and DATA.parent.parent==Path(r'C:\Video Editing Utils\CinemaMasteringPipeline')))

def safe(p):
    if not p.is_absolute() or '..' in p.parts:raise ValueError('Absolute scratch path required')
    for part in [*reversed(p.parents),p]:
        try:s=part.lstat()
        except FileNotFoundError:continue
        if stat.S_ISLNK(s.st_mode) or getattr(s,'st_file_attributes',0)&1024:
            raise ValueError('Links and junctions are forbidden in scratch: '+str(part))
def root(path):
    p=Path(path)
    if p.name!='CinemaScratch' or (os.name=='nt' and (not re.fullmatch('[a-zA-Z]:',p.drive) or ':' in str(p)[2:])):
        raise ValueError('Choose a local directory ending in CinemaScratch')
    safe(p)
    return p
def drives(d):
    return [(root(d[k]),int(d['reserve'+str(i)])) for i,k in enumerate(['primary','secondary'],1) if d[k]]
def configure(data):
    d={k:data.get(k,v) for k,v in DEFAULT.items()}
    for k in ('reserve1','reserve2','days'):
        if type(d[k])!=int or not 0<=d[k]<=100000:raise ValueError('Use nonnegative whole numbers')
    if type(d['enabled'])!=bool or type(d['keep'])!=bool:raise ValueError('Check storage switches')
    if d['enabled']:
        if not d['primary']:raise ValueError('Set a primary drive')
        seen=set()
        for p,r in drives(d):
            if p.drive and p.drive.lower() in seen:raise ValueError('Choose separate drives')
            seen.add(p.drive.lower())
            if not Path(p.anchor).is_dir():raise ValueError('Unavailable drive '+str(p))
            if r<1:raise ValueError('Reserve at least 1 GiB')
            safe(p/'Jobs')
            (p/'Jobs').mkdir(parents=True,exist_ok=True)
            safe(p/'Jobs')
            import tempfile
            with tempfile.TemporaryFile(dir=p/'Jobs'):pass
    save(DATA/'settings.json',d)

def record(key):
    if not isinstance(key,str) or not ID.fullmatch(key):raise ValueError('Invalid scratch ID')
    return DATA/'jobs'/(key+'.json')
def get(key):
    if not isinstance(key,str) or not ID.fullmatch(key):return None
    p=record(key)
    if not p.is_file():return None
    j=load(p)
    if j['id']!=key:raise ValueError('Scratch record mismatch')
    return j
def records(prefix=''):
    for path in (DATA/'jobs').glob(prefix+'*.json'):
        if ID.fullmatch(path.stem):
            try:
                j=load(path)
                if j['id']==path.stem:yield j
            except (OSError,ValueError,KeyError):continue

@contextlib.contextmanager
def locked(key):
    p=record(key).with_suffix('.lock')
    p.parent.mkdir(parents=True,exist_ok=True)
    with p.open('a+b') as f:
        try:
            if os.name=='nt':
                import msvcrt
                f.seek(0);msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError as e:raise ValueError('Scratch job is busy') from e
        yield

def folder(j,i):
    record(j['id'])
    p=root(j['roots'][i])/'Jobs'/j['id']
    safe(p)
    return p
def owned(j,i):
    p=folder(j,i)
    m=p/'.cinema-owner'
    safe(m)
    if not m.is_file() or m.read_text()!=j['token']:raise ValueError('Unrecognised workspace '+str(p))
    return p
def job_files(src):
    prefix=hashlib.sha256(str(src.resolve()).encode('utf-8')).hexdigest()[:9]+'-'
    for j in records(prefix):
        if j['source']==str(src.resolve()):
            try:
                p=owned(j,0)/'job.json'
                if p.is_file():yield p
            except (OSError,ValueError):continue
def existing(src,work):
    j=get(work.name)
    if j:
        if j['source']!=str(src.resolve()):raise ValueError('Scratch ID collision')
        return owned(j,0)
    old=src.parent/'_MasteringWork'/work.name
    return old if (old/'job.json').is_file() else work

def free(p,reserve):
    return shutil.disk_usage(p).free-reserve*G
def choose(options,need):
    for p,r in options:
        if free(p,r)>=need+G:return p,r
    raise ValueError(f'No single scratch volume has {need/G:.1f} GiB estimated space plus reserve and safety margin. Free space or use a shorter sample.')
def estimate(w,h,frames,eyes=1,encoded=False):
    return int(w*h*frames*eyes*(.045 if encoded else .45))
def initial(job,size):
    info=job['source_analysis']
    from fractions import Fraction
    w,h=size
    duration=job.get('sample') or info.get('duration') or 0
    frames=float(Fraction(info.get('fps') or 24))*duration
    stereo=info.get('mvc_detected')
    r=job.get('recipe') or {}
    need=estimate(w,h,frames,2 if stereo else 1,not (r.get('staged') or r.get('retain') or job['mode']=='topaz'))
    if r.get('reuse'):need=0
    if stereo:need+=int(info['source']['size']*1.1)
    return need

def update(j,state):
    j.update(state=state,updated=time.time())
    save(record(j['id']),j)
def allocate(src,key,need):
    expire()
    opts=[]
    for p,r in drives(policy()):
        safe(p/'Jobs')
        (p/'Jobs').mkdir(parents=True,exist_ok=True)
        if free(p,r)>=G:opts.append((p,r))
    first=choose(opts,need)
    opts=[first]+[o for o in opts if o!=first]
    j=dict(id=key,source=str(src.resolve()),token=secrets.token_hex(24),roots=[str(p) for p,r in opts],
           reserves=[r for p,r in opts],estimate=need,created=time.time(),used=[])
    if get(key):raise ValueError('Existing SSD job. Resume it instead.')
    for i in range(len(opts)):
        if folder(j,i).exists():raise ValueError('Scratch folder already exists. No files replaced.')
    update(j,'allocating')
    for i in range(len(opts)):
        p=folder(j,i)
        p.mkdir(parents=True,exist_ok=False)
        (p/'.cinema-owner').write_text(j['token'])
        j['used'].append(i)
        update(j,'allocating')
    print(f'[SSD] {key} · estimated first allocation {need/G:.1f} GiB · {folder(j,0)}')
    return j
def stage(work,key,inputs,need):
    j=get(work.name)
    if not j:return work
    if owned(j,0)!=work:raise ValueError("Wrong workspace")
    options=[(owned(j,i),j['reserves'][i]) for i in j['used']]
    options.sort(key=lambda pair:any(Path(x).parent==pair[0] for x in inputs))
    p,r=choose(options,need)
    j.update(stage=key,estimate=need)
    update(j,'running')
    print(f'[SSD] {key} · estimated {need/G:.1f} GiB · {p}',flush=True)
    return p

def tree(p):
    safe(p)
    for child in p.iterdir():
        safe(child)
        if child.is_dir():yield from tree(child)
        elif child.is_file():yield child
        else:raise ValueError('Unrecognised scratch item')
def purge(j):
    dirs=[]
    for i in j['used']:
        p=owned(j,i)
        list(tree(p))
        dirs.append((i,p))
    for i,p in reversed(dirs):
        owned(j,i)
        for child in list(p.iterdir()):
            if child.name=='.cinema-owner':continue
            safe(child)
            if child.is_dir():shutil.rmtree(child)
            else:child.unlink()
        (p/'.cinema-owner').unlink()
        p.rmdir()
        j['used'].remove(i)
        save(record(j['id']),j)
    record(j['id']).unlink()
def verified(job,src):
    out=src.parent/'_CinemaOutput'
    manifest=load(out/(job['id']+'.manifest.json'))
    if job.get('status')!='completed':raise ValueError('Job incomplete')
    if manifest.get('status')!='completed' or manifest.get('id')!=job['id']:raise ValueError('Missing completed manifest')
    files=[Path(o['path']) for o in manifest.get('outputs',[]) if not o.get('removed')]
    if manifest.get('picture_only'):
        files=[Path(d['path']) for ds in manifest.get('checkpoints',{}).values() for d in ds]
    if manifest.get('outputs')!=job.get('outputs'):raise ValueError('Output manifest changed')
    for item in manifest.get('outputs',[]):
        if not item.get('removed') and item.get('bytes') and Path(item['path']).stat().st_size!=item['bytes']:
            raise ValueError('Permanent file size mismatch')
    if not files:raise ValueError('No verified permanent output')
    for p in files:
        safe(p)
        if not p.resolve().is_relative_to(out.resolve()) or p.is_symlink() or not p.is_file() or not p.stat().st_size:
            raise ValueError('Invalid permanent output '+str(p))

@contextlib.contextmanager
def monitor(j):
    done=threading.Event()
    def check():
        for i in j['used']:
            p=owned(j,i)
            if free(p,j['reserves'][i])<G:raise ValueError('SSD reserve reached on '+str(p))
    def watch():
        while not done.wait(.5):
            try:check()
            except Exception as exc:
                control.space_abort(str(exc));return
    check()
    t=threading.Thread(target=watch,daemon=True)
    import subprocess
    original=subprocess.Popen
    if original is control.Tool.__base__:subprocess.Popen=control.Tool
    t.start()
    try:
        yield
        control.space_check()
    finally:
        done.set();t.join()
        subprocess.Popen=original
        control.space_reset()

@contextlib.contextmanager
def session(src,job,paths,size,new=False):
    key=job['id']
    if not new and job.get('managed_ssd') and not get(key) and job.get('status')!='completed':
        raise ValueError('Managed workspace missing. Check storage before resuming.')
    if not get(key) and (not new or job['mode']=='passthrough' or not policy()['enabled'] or paths['work'].exists()):
        yield;return
    with locked(key):
        if new:j=allocate(src,key,initial(job,size))
        else:
            j=get(key)
            if not j or j['source']!=str(src.resolve()):raise ValueError('Workspace missing')
        work=owned(j,0)
        job['managed_ssd']=True
        paths.update(work=work,job=work/'job.json',logs=work/'process.log')
        update(j,'running')
        try:
            with monitor(j):yield
        except BaseException as e:
            update(get(key),'cancelled' if isinstance(e,(control.Cancelled,KeyboardInterrupt)) else 'failed')
            raise
        j=get(key)
        if job.get('status')!='completed':
            update(j,'waiting');return
        try:
            verified(job,src)
            update(j,'kept' if policy()['keep'] else 'verified')
            if j['state']=='verified':purge(j)
        except Exception as e:
            if get(key):update(get(key),'cleanup pending')
            print('[SSD] Preserved workspace. '+str(e),flush=True)

def report():
    d=policy();volumes=[];jobs=[]
    for k,num in [('primary',1),('secondary',2)]:
        if not d[k]:continue
        try:
            p=root(d[k])
            while not p.exists() and p!=p.parent:p=p.parent
            available=shutil.disk_usage(p).free/G
        except (ValueError,OSError):available=None
        volumes.append(dict(path=d[k],free=available,reserve=d['reserve'+str(num)]))
    for j in records():
        state=j['state'];sizes=[]
        try:
            with locked(j['id']):
                if state in ('allocating','running'):state='interrupted'
        except ValueError:state='active'
        try:
            for i in j['used']:
                sizes.append(dict(path=str(owned(j,i)),bytes=sum(f.stat().st_size for f in tree(folder(j,i)))))
        except (OSError,ValueError):state='unavailable'
        jobs.append(dict(id=j['id'],name=Path(j['source']).name,state=state,sizes=sizes,stage=j.get('stage','restore'),
                         estimate=j['estimate'],age=int((time.time()-j['updated'])/86400)))
    return dict(settings=d,volumes=volumes,jobs=jobs)
def clean(key,confirmed=False):
    with locked(key):
        j=get(key)
        if not j or j['state']=='waiting':raise ValueError('No removable job. Protecting pending handoffs.')
        if not confirmed:
            if j['state'] not in ('verified','cleanup pending'):raise ValueError('Explicit discard required')
            src=Path(j['source'])
            verified(load(src.parent/'_CinemaOutput'/(key+'.manifest.json')),src)
        purge(j)
def expire():
    days=policy()['days']
    if days:
        for j in records():
            if j['state']!='failed' or time.time()-j['updated']<days*86400:continue
            try:
                with locked(j['id']):
                    if get(j['id'])==j:purge(j)
            except (ValueError,OSError):continue

def copy_verified(src,dst):
    if shutil.disk_usage(dst.parent).free<src.stat().st_size+G:raise ValueError('Insufficient publication space')
    digest=hashlib.sha256()
    with src.open('rb') as inp:
        out=dst.open('xb')
        try:
            with out:
                while data:=inp.read(4*1024*1024):
                    control.checkpoint()
                    digest.update(data);out.write(data)
                out.flush();os.fsync(out.fileno())
            check=hashlib.sha256()
            with dst.open('rb') as reader:
                while data:=reader.read(4*1024*1024):
                    control.checkpoint();check.update(data)
            if check.digest()!=digest.digest():raise ValueError('Copy verification failed')
        except BaseException:
            dst.unlink(missing_ok=True)
            raise

def publish(src,dst):
    tmp=dst.with_suffix('.transfer.mkv')
    copy_verified(src,tmp)
    from film_tools import publish as commit
    commit(tmp,dst)
