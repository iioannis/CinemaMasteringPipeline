"""Local playback routing, independent of mastering recipes and edition metadata."""
from pathlib import Path
import json
import subprocess
import threading
import urllib.request
import cinema as cm

PROFILES = {
    'legacy': ('Existing players', 'default'),
    'native': ('Titan · Native HDR', 'pass'),
    'stereo': ('Titan · 3D SDR', 'tone'),
    'pc': ('Titan · madVR PC', 'tone'),
    'envy': ('Titan · Envy', 'pass'),
    'future': ('Custom projector', 'custom'),
}
PLAYERS = ('mpc-be64.exe','mpc-be.exe','mpc-hc64.exe','mpc-hc.exe')
HOOK = cm.HERE/'dashboard-data'/'playback-webhook.txt'
LOCK = threading.Lock()


def executable(value):
    path=Path(value)
    if not path.is_absolute() or path.name.lower() not in PLAYERS or not path.is_file():
        raise ValueError('Choose an existing absolute MPC-BE or MPC-HC executable path.')
    return path


def validate(data):
    profile=data.get('profile','legacy')
    custom=data.get('custom','pass')
    if profile not in PROFILES or custom not in ('tone','pass'):
        raise ValueError('Unknown playback profile or HDR handling.')
    result=dict(profile=profile,custom=custom,automation=data.get('automation') is True)
    if profile=='legacy':
        return {**result,'tone':data.get('tone',''),'pass':data.get('pass',''),'automation':False}
    needed={policy(result,s) for s in (True,False)}
    for key in ('tone','pass'):
        value=data.get(key,'').strip().strip('"')
        result[key]=str(executable(value)) if value and key in needed else value
    if all(Path(result[k]).is_file() for k in ('tone','pass')) and Path(result['tone']).samefile(result['pass']):
        raise ValueError('Use separate configured players for SDR output and passthrough.')
    for route in sorted(needed):
        if route!='default' and not result[route]:
            raise ValueError('Configure the '+('SDR output' if route=='tone' else 'passthrough')+' player first.')
    if result['automation'] and not HOOK.is_file():
        raise ValueError('Configure dashboard-data/playback-webhook.txt first.')
    return result


def policy(data,stereo):
    profile=data.get('profile','legacy')
    route=PROFILES[profile][1]
    if profile=='native' and stereo:
        return 'tone'
    return data['custom'] if route=='custom' else route


def plan(data,probe,layout):
    v=cm.video_track(probe)
    flag=v.get('tags',{}).get('stereo_mode','')
    stereo=bool(layout and str(layout).lower() not in ('2d','mono','none')) or flag not in ('','mono')
    key=policy(data,stereo)
    transfer=v.get('color_transfer')
    colour='DV' if cm.is_dv(probe) else {'smpte2084':'PQ','arib-std-b67':'HLG','bt709':'SDR','smpte170m':'SDR'}.get(transfer,'unknown')
    profile=data['profile']
    label=PROFILES[profile][0]
    if profile=='native' and stereo:label=PROFILES['stereo'][0]
    handling='PC → SDR' if key=='tone' else ('HDR passthrough → Envy' if profile=='envy' else 'HDR passthrough')
    if colour=='SDR':handling='Keep SDR'
    if colour in ('DV','HLG','unknown'):handling='Check renderer support and output'
    geometry=layout or flag or '2D'
    experimental=any(k in str(geometry).lower() for k in ('raster','sequential','seq48','seq60'))
    return dict(profile=profile,route=key,stereo=stereo,layout=geometry,colour=colour,
                hue='disable' if experimental else 'mirror',
                message=f"{label} · {colour} · {handling}")


def notify(event,info):
    # Only a local administrator can set the destination. Never send filenames or viewer details.
    try:
        url=HOOK.read_text(encoding='utf-8-sig').strip()
        if not url.startswith(('http://','https://')) or '/api/webhook/' not in url:
            raise ValueError()
        req=urllib.request.Request(url,json.dumps(dict(info,event=event)).encode(),{'Content-Type':'application/json'})
        with urllib.request.urlopen(req,timeout=5):pass
    except Exception:
        raise ValueError('Home Assistant webhook failed. Check the local URL and automation.') from None


def finish(proc,info):
    try:
        proc.wait()
        notify('stop',info)
    except Exception as exc:
        print('[PLAYBACK]',exc,flush=True)
    finally:
        LOCK.release()


def launch(data,path,layout,extra):
    info=plan(data,cm.probe(cm.config(cm.HERE/'config.json'),path),layout)
    player=executable(data[info['route']])
    automatic=data.get('automation')
    args=[str(player),str(path),'/new','/play','/fullscreen',*extra]
    if not LOCK.acquire(False):
        raise ValueError('Close the previous automated playback session first.')
    try:
        if automatic:
            notify('start',info)
            args.append('/close')
        proc=subprocess.Popen(args)
    except Exception:
        try:
            if automatic:notify('stop',info)
        finally:LOCK.release()
        raise
    if automatic:
        threading.Thread(target=finish,args=(proc,info),daemon=True).start()
    else:LOCK.release()
    return info['message']
