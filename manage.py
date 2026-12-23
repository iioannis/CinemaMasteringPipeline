"""Local package, publish and deployment commands. Standard library only."""
from pathlib import Path
import contextlib,io,json,os,re,shutil,socket,subprocess as sp,sys,tempfile,time,zipfile
ROOT=Path(__file__).resolve().parent
TARGET=Path(r'C:\Video Editing Utils\CinemaMasteringPipeline')
APP='CinemaMasteringPipeline'
def git(*args):
    return sp.check_output(['git',*args],cwd=ROOT,text=True).strip()
def run(*args,cwd=ROOT):
    sp.run(args,cwd=cwd,check=True)
def version(dir):
    v=(dir/'VERSION').read_text().strip()
    if not re.fullmatch(r'\d+\.\d+\.\d+',v):raise ValueError('Expected MAJOR.MINOR.PATCH')
    return v
def snapshot(dest,commit):
    raw=sp.check_output(['git','archive','--format=zip',commit],cwd=ROOT)
    with zipfile.ZipFile(io.BytesIO(raw)) as z:z.extractall(dest)
    shutil.copy2(dest/'config.example.json',dest/'config.json')
    v=version(dest)
    for name in ('dashboard.py','ui/index.html','ui/app.js','catalogue.py','Start-Dashboard.cmd'):
        if v not in (dest/name).read_text(encoding='utf8'):raise RuntimeError('Mixed release versions in '+name)
    run(sys.executable,'-m','compileall','-q','.',cwd=dest)
    run(sys.executable,'-m','unittest','discover','-s','tests',cwd=dest)
    if shutil.which('node'):
        for test in sorted((dest/'tests').glob('*.test.cjs')):run('node',test,cwd=dest)
    else:print('Node unavailable. JavaScript tests skipped.')
    for path in [dest/'dashboard-data',dest/'.githooks',*dest.rglob('__pycache__')]:
        if path.is_dir():shutil.rmtree(path)
    (dest/'REVISION').write_text(commit)
def compile_launchers(dest):
    root=Path(os.environ['WINDIR'])/'Microsoft.NET'
    compiler=next((root/p/'v4.0.30319'/'csc.exe' for p in ('Framework64','Framework') if (root/p/'v4.0.30319'/'csc.exe').is_file()),None)
    if not compiler:raise RuntimeError('Windows .NET Framework C# compiler csc.exe unavailable')
    (dest/'python.path').write_text(sys.executable,encoding='utf8')
    for name in (APP,'CinemaCLI'):
        run(compiler,'/nologo','/target:exe','/out:'+name+'.exe','Launcher.cs',cwd=dest)
        run(dest/(name+'.exe'),'--help',cwd=dest)
    shutil.rmtree(dest/'dashboard-data',ignore_errors=True)
def listening(port):
    with socket.socket() as s:
        s.settimeout(.3)
        return s.connect_ex(('127.0.0.1',port))==0
def instance(target):
    try:
        d=json.loads((target/'dashboard-data/dashboard-instance.json').read_text())
    except FileNotFoundError:return None
    if Path(d['root']).resolve()!=target.resolve() or not re.fullmatch('[0-9a-f]{32}',d['ticket']):
        raise RuntimeError('Invalid server identity. Check installed dashboard.')
    return d
def stop(target):
    d=instance(target)
    if not d or not listening(d['port']):
        if listening(8766):raise RuntimeError('An unmanaged server owns port 8766. Close the old dashboard once.')
        return 8766,False
    port=d['port']
    signal=target/'dashboard-data'/('stop-'+d['ticket'])
    print('Waiting for active jobs to finish before switching versions...',flush=True)
    signal.touch()
    try:
        while instance(target)==d and listening(port):time.sleep(.4)
        for _ in range(100):
            if not listening(port) and not instance(target):return port,True
            time.sleep(.1)
        raise RuntimeError('Dashboard did not stop cleanly')
    finally:signal.unlink(missing_ok=True)
def start(target,port):
    log=target/'dashboard-data/server.log'
    with log.open('ab') as f:
        process=sp.Popen([sys.executable,'-u','dashboard.py','--no-browser','--port',str(port)],
            cwd=target,stdin=sp.DEVNULL,stdout=f,stderr=f,creationflags=getattr(sp,'CREATE_NO_WINDOW',0))
    for _ in range(200):
        if process.poll() is not None:break
        d=instance(target)
        if d and d['pid']==process.pid and listening(port):
            print('Dashboard ready at http://127.0.0.1:'+str(port));return
        time.sleep(.1)
    if process.poll() is None:
        if instance(target) and instance(target)['pid']==process.pid:stop(target)
        else:raise RuntimeError('Startup still pending. Inspect '+str(log))
    raise RuntimeError('Dashboard failed to start. Check server.log')
def rename(a,b):
    for i in range(60):
        try:a.rename(b);return
        except PermissionError:
            if i==59:raise
            time.sleep(.2)
def deploy(stage,target):
    if target.is_symlink() or getattr(target,'is_junction',lambda:False)():raise RuntimeError('Unsafe deployment path')
    existing=target.exists()
    if existing and any(target.iterdir()) and not (target/'REVISION').exists():
        raise RuntimeError('Destination is unmanaged. Move it aside before the first deployment.')
    backup=target.with_name(target.name+'.previous-'+str(time.time_ns()))
    port,was_running=stop(target)
    moved=installed=False
    try:
        if existing:
            rename(target,backup);moved=True
            if (backup/'config.json').exists():shutil.copy2(backup/'config.json',stage/'config.json')
            if (backup/'dashboard-data').is_dir():rename(backup/'dashboard-data',stage/'dashboard-data')
        (stage/'dashboard-data').mkdir(exist_ok=True)
        rename(stage,target);installed=True
        start(target,port)
    except BaseException:
        if installed:
            if listening(port):raise
            rename(target,stage)
        if moved:
            if (stage/'dashboard-data').exists():rename(stage/'dashboard-data',backup/'dashboard-data')
            rename(backup,target)
        if was_running:start(target,port)
        raise
    if moved:print('Previous program files:',backup)
def publish(commit,stage):
    tag='v'+version(stage)
    tags=git('tag','--list',tag)
    if not tags:run('git','tag','-a',tag,commit,'-m',APP+' '+tag)
    if 'origin' in git('remote').splitlines():
        if git('remote','get-url','--push','origin') not in ('https://github.com/iioannis/CinemaMasteringPipeline.git','git@github.com:iioannis/CinemaMasteringPipeline.git'):
            raise RuntimeError('Unexpected Git push destination. Check origin.')
        run('git','push','--atomic','--follow-tags','origin',commit+':refs/heads/main')
        print('Published',commit,flush=True)
    else:print('Local only. Set origin and run python manage.py sync to publish.')
def release(new):
    old=version(ROOT)
    if not re.fullmatch(r'\d+\.\d+\.\d+',new) or tuple(map(int,new.split('.')))<=tuple(map(int,old.split('.'))):
        raise ValueError('Use a newer numeric version')
    if git('status','--porcelain'):raise RuntimeError('Commit local edits before releasing.')
    if git('tag','-l','v'+new):raise RuntimeError('Release tag already exists')
    names=['VERSION','dashboard.py','ui/index.html','ui/app.js','catalogue.py','Start-Dashboard.cmd','README.md','config.example.json']
    for name in names:
        p=ROOT/name
        data=p.read_bytes().replace(old.encode(),new.encode())
        if name=='ui/index.html':data=data.replace(('?v='+old.replace('.','')).encode(),('?v='+new.replace('.','')).encode())
        p.write_bytes(data)
    run('git','commit','-m','Release v'+new,'--',*names)
def main():
    os.chdir(ROOT)
    cmd=sys.argv[1] if len(sys.argv)>1 else 'sync'
    if cmd=='release':return release(sys.argv[2])
    if cmd=='restart':
        import webbrowser
        port,_=stop(TARGET)
        start(TARGET,port)
        webbrowser.open(f'http://127.0.0.1:{port}')
        return
    if cmd not in ('sync','check','package','deploy','stop'):raise ValueError('Use check, package, sync, deploy, stop, restart or release X.Y.Z')
    if cmd=='stop':return stop(TARGET)
    if cmd=='sync' and git('branch','--show-current')!='main':
        print('Automatic publication is limited to main.');return
    commit=git('rev-parse','HEAD')
    if cmd=='check':
        with tempfile.TemporaryDirectory() as tmp:snapshot(Path(tmp),commit)
        return
    if os.name!='nt':raise RuntimeError('Use Windows for building and installing launchers')
    parent=ROOT/'dist' if cmd=='package' else TARGET.parent
    parent.mkdir(parents=True,exist_ok=True)
    import msvcrt
    with (ROOT/'.git/deploy.lock').open('a+b') as lock:
        msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        stage=Path(tempfile.mkdtemp(prefix='Cinema-build-',dir=parent))
        print('Building',commit,'in',stage)
        snapshot(stage,commit);compile_launchers(stage)
        if cmd=='package':return
        if git('rev-parse','HEAD')!=commit:raise RuntimeError('HEAD moved. Run sync again.')
        if cmd=='sync':publish(commit,stage)
        deploy(stage,TARGET)
if __name__=='__main__':main()
