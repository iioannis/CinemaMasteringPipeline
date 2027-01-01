#!/usr/bin/env python3
"""Cinema Mastering Pipeline v1.1 — GPU-first, conservative, resumable Windows orchestrator.

No external Python packages. Never edits source. Topaz is a MANUAL GUI handoff,
not an unsupported CLI. Does not claim 4K-per-eye 3D files are display-compatible.
"""
from __future__ import annotations
import scratch as ssd
import argparse
import restoration
from datetime import datetime, timezone
from fractions import Fraction
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from typing import Any

HERE = Path(__file__).resolve().parent
SUPPORTED = {'.mkv', '.mp4', '.m4v', '.mov', '.avi', '.vob', '.mpg', '.mpeg'}
GREEK = {'ell', 'gre', 'el', 'el-gr'}
ENGLISH = {'eng', 'en', 'en-us', 'en-gb'}
SRT_TIMING = re.compile(r'(?m)^\s*(\d\d:\d\d:\d\d[,.]\d{3})\s*-->\s*(\d\d:\d\d:\d\d[,.]\d{3})')

class PipelineError(RuntimeError):
    pass

def tell(s: str):
    print(s, flush=True)

def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')

def write_json(path: Path, obj: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.tmp')
    tmp.write_text(json.dumps(obj, indent=2, ensure_ascii=False), encoding='utf-8')
    tmp.replace(path)

def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding='utf-8'))

import job_control as control

def run_cmd(args: list[str | Path], logfile: Path | None = None, capture: bool = False, ok: tuple[int,...]=(0,)) -> str:
    cmd = [str(a) for a in args]
    tell('[CMD] ' + subprocess.list2cmdline(cmd))
    if capture:
        proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding='utf-8', errors='replace')
        if proc.returncode not in ok:
            raise PipelineError(f'Command exited {proc.returncode}: {subprocess.list2cmdline(cmd)}\n{proc.stderr[-2500:]}\n{proc.stdout[-2500:]}')
        return proc.stdout
    if logfile:
        logfile.parent.mkdir(parents=True, exist_ok=True)
        with logfile.open('ab') as out:
            out.write(('\n>> ' + subprocess.list2cmdline(cmd) + '\n').encode('utf-8', 'replace'))
            proc = subprocess.run(cmd, stdout=out, stderr=subprocess.STDOUT)
    else:
        proc = subprocess.run(cmd)
    if proc.returncode not in ok:
        raise PipelineError(f'Command exited {proc.returncode}; log: {logfile or "console"}')
    return ''

def config(path: Path) -> dict:
    c = read_json(path)
    tools = c['tools']
    tools.setdefault('mediainfo','')
    tools.setdefault('tesseract',r'C:\Program Files\Tesseract-OCR\tesseract.exe')
    for name, val in tools.items():
        p = Path(os.path.expandvars(val)) if val else None
        if p and p.is_file():
            tools[name] = str(p)
            continue
        fallback = shutil.which(name) or shutil.which(name + '.exe')
        if fallback:
            tools[name] = fallback
    if not tools.get('mediainfo'):
        for guess in (r'C:\Program Files\MediaInfo CLI\MediaInfo.exe',r'C:\Program Files\MediaInfo_CLI\MediaInfo.exe'):
            if Path(guess).is_file():tools['mediainfo']=guess;break
    return c

def tool(c: dict, name: str, required=True) -> str | None:
    p = c['tools'].get(name)
    if p and Path(p).is_file():
        return p
    if required:
        raise PipelineError(f'Missing tool {name}. Configure its executable path in config.json. Current: {p}')
    return None

def probe(c: dict, source: Path) -> dict:
    stdout = run_cmd([tool(c,'ffprobe'), '-v','error','-show_format','-show_streams','-show_chapters',
                      '-of','json',str(source)], capture=True)
    try:
        return json.loads(stdout.lstrip('\ufeff'))
    except json.JSONDecodeError as e:
        raise PipelineError(f'Invalid FFprobe JSON for {source}: {stdout[:300]!r}') from e

def identify(c: dict, source: Path) -> dict:
    try:
        out = run_cmd([tool(c,'mkvmerge'), '-J', str(source)], capture=True, ok=(0,1))
        return json.loads(out.lstrip('\ufeff'))
    except (PipelineError, json.JSONDecodeError):
        return {'tracks': []}

def mkv_codec_id(track: dict) -> str:
    """Read the MKVToolNix identification JSON schema correctly.

    In `mkvmerge -J`, the Matroska codec ID lives at
    `tracks[].properties.codec_id`, NOT `tracks[].codec_id`.
    The latter is tolerated for old/hand-built test fixtures only.
    """
    return (track.get('properties') or {}).get('codec_id') or track.get('codec_id') or ''

def file_descriptor(src: Path) -> dict:
    st = src.stat()
    return {'path': str(src.resolve()), 'size': st.st_size, 'mtime_ns': st.st_mtime_ns}

def video_track(probed: dict) -> dict:
    videos = [s for s in probed.get('streams',[]) if s.get('codec_type')=='video']
    if not videos:
        raise PipelineError('No video stream detected in the supplied file')
    return next((v for v in videos if v.get('codec_name') != 'none'), videos[0])

def fps_fraction(v: dict) -> Fraction:
    for key in ('avg_frame_rate','r_frame_rate'):
        try:
            f = Fraction(v.get(key,'0/0'))
            if 0 < f <= 240:
                return f
        except (ValueError, ZeroDivisionError):
            pass
    raise PipelineError('No reliable video frame rate; cannot preserve synchronization')

def is_dv(probed: dict) -> bool:
    for v in probed.get('streams', []):
        if v.get('codec_type') != 'video':
            continue
        blob = json.dumps(v).lower()
        if any(k in blob for k in ('dovi configuration','dolby vision','dovi_conf','dvhe.','dvh1.','dvav.','dva1.')):
            return True
    return False

def inspect(c: dict, src: Path) -> dict:
    pj = probe(c, src)
    mj = identify(c, src)
    v = video_track(pj)
    tags = mj.get('tracks', [])
    if src.suffix.lower() == '.mkv' and not tags:
        tell('[WARNING] mkvmerge JSON did not identify any tracks; subtitle analysis is incomplete.')
    codecs = [mkv_codec_id(t) for t in tags]
    mvc = 'V_MPEG4/ISO/MVC' in codecs
    detection = 'mkvmerge track properties.codec_id' if mvc else 'not detected'
    # Some MakeMKV/MVC rips show only AVC to mkvmerge and FFprobe.
    # Confirm stereo via tsMuxeR rather than guessing from an H.264 codec.
    if not mvc and src.suffix.lower() == '.mkv' and int(v.get('width') or 0) == 1920 and int(v.get('height') or 0) == 1080 and v.get('codec_name') in ('h264', 'h264_mvc', 'mvc') and tool(c, 'tsmuxer', False):
        candidates = stereo_tracks(c, src)
        if any(t.get('codec') == 'V_MPEG4/ISO/MVC' for t in candidates):
            mvc = True
            detection = 'tsMuxeR track inspection (mkvmerge did not identify MVC)'
    if mvc:
        tell(f'[MVC] Confirmed stereoscopic MVC source using {detection}.')
    transfer = v.get('color_transfer','unknown')
    primaries = v.get('color_primaries','unknown')
    colorspace = v.get('color_space','unknown')
    dv = is_dv(pj)
    hdr = transfer in ('smpte2084','arib-std-b67') or dv
    fps = None
    for candidate in [v] + [x for x in pj.get('streams',[]) if x.get('codec_type')=='video' and x is not v]:
        try:
            fps = fps_fraction(candidate)
            break
        except PipelineError:
            pass
    subtracks = [t for t in tags if t.get('type')=='subtitles']
    greek_present = any(t.get('properties',{}).get('language','').lower() in GREEK or
                        t.get('properties',{}).get('language_ietf','').lower() in GREEK
                        for t in subtracks)
    if not subtracks:
        for stream in pj.get('streams',[]):
            if stream.get('codec_type')!='subtitle':continue
            subtracks.append(stream)
            if stream.get('tags',{}).get('language','').lower() in GREEK:greek_present=True
    info = {
       'source': file_descriptor(src), 'kind': ('bluray_mvc_3d' if mvc else ('hdr_2d' if hdr else
         ('sd_2d' if int(v.get('width',0)) <= 1024 else 'sdr_2d'))),
       'fps': str(fps) if fps else None, 'width': v.get('width'), 'height': v.get('height'),
       'sample_aspect_ratio': v.get('sample_aspect_ratio'), 'display_aspect_ratio': v.get('display_aspect_ratio'),
       'duration': float(pj.get('format',{}).get('duration', 0) or 0),
       'codec': v.get('codec_name'), 'bit_depth': v.get('bits_per_raw_sample', v.get('pix_fmt')),
       'colour': {'transfer': transfer,'primaries': primaries,'matrix': colorspace,'range':v.get('color_range','unknown')},
       'dolby_vision_detected': dv, 'hdr_detected': hdr, 'mvc_detected': mvc, 'mvc_detection': detection,
       'audio_tracks': len([s for s in pj.get('streams',[]) if s.get('codec_type')=='audio']),
       'subtitle_tracks': len(subtracks), 'greek_subtitles_in_source': greek_present,
       'mkv_tracks': tags, 'ffprobe': pj
    }
    return info

def resolve_source(raw: str | Path) -> Path:
    p = Path(raw)
    if p.is_dir():
        found = sorted((f for f in p.glob('*.mkv') if f.is_file()), key=lambda f:f.stat().st_size, reverse=True)
        if not found:
            raise PipelineError(f'No MKV found in directory: {p}')
        tell(f'[SOURCE] Directory resolved to largest MKV: {found[0].name}')
        return found[0]
    if not p.is_file():
        raise PipelineError(f'Source file missing: {p}')
    if p.suffix.lower() not in SUPPORTED:
        raise PipelineError(f'Unsupported source extension: {p.suffix}')
    return p

def job_paths(src: Path, mode: str, sample: float, c:dict|None=None,
              resolution:str='native', cadence:str='auto', sample_at:float=300.0,
              hdr_experiment:bool=False, encoder:str='x265', revision:str='') -> dict[str,Path]:
    key = hashlib.sha256(str(src.resolve()).encode('utf-8')).hexdigest()[:9]
    params = json.dumps({'mode':mode,'sample':sample,'sample_at':sample_at if sample else 0,
                         'resolution':resolution,'cadence':cadence,'hdr_experiment':hdr_experiment},sort_keys=True)
    # Preserve old job identifiers when revision is empty.
    if revision:
        params += '|revision=' + str(revision)
    # Make NVENC runs their own workspaces; never reuse an x265 output as NVENC.
    if encoder!='x265':
        params += '|encoder=' + encoder
    variant = hashlib.sha256(params.encode('utf-8')).hexdigest()[:7]
    ident = f'{key}-{mode}-' + (f'sample{int(sample)}' if sample else 'full') + '-' + variant
    root = src.parent
    scratch = (c or {}).get('scratch_root')
    work_root = Path(scratch) if scratch else root / '_MasteringWork'
    work = ssd.existing(src,work_root / ident)
    return {'work': work, 'job': work / 'job.json', 'subdir': root / '_Subtitles',
            'output': root / '_CinemaOutput', 'logs': work/'process.log'}

def encoder_backend(c:dict, job:dict|None=None) -> str:
    # Old jobs (v0.4 and earlier) were always x265: do NOT silently change
    # their encoder when resuming under a newer config.
    backend = job.get('encoder','x265') if job is not None else c.get('encoder',{}).get('backend','nvenc')
    if backend not in ('nvenc','x265'):
        raise PipelineError(f'Unsupported encoder backend: {backend}')
    return backend

def hevc_encode_args(c:dict,backend:str,*,hdr:bool=False) -> list[str]:
    if backend=='nvenc':
        nv=c.get('encoder',{}).get('nvenc',{})
        args=['-c:v','hevc_nvenc','-pix_fmt','p010le','-profile:v','main10',
              '-preset',str(nv.get('preset','p6')),'-tune','hq',
              '-rc','vbr','-cq',str(nv.get('cq',16)),'-b:v','0']
    elif backend=='x265':
        x=c.get('encoder',{}).get('x265',{})
        args=['-c:v','libx265','-pix_fmt','yuv420p10le',
              '-preset',str(x.get('preset',c.get('encoder',{}).get('preset','slow'))),
              '-crf',str(x.get('crf',c.get('encoder',{}).get('crf',16)))]
        if hdr:args+=['-x265-params','hdr10=1:repeat-headers=1']
    else:
        raise PipelineError(f'Unknown encoder: {backend}')
    if hdr:
        args+=['-color_primaries','bt2020','-color_trc','smpte2084',
               '-colorspace','bt2020nc','-color_range','tv']
    return args

def vulkan_device(c:dict) -> str:
    index=c.get('gpu',{}).get('vulkan_device_index',0)
    if not isinstance(index,int) or index<0:
        raise PipelineError(f'Invalid Vulkan GPU device index: {index!r}')
    return f'vulkan=vk:{index}'

def nvenc_preflight(c:dict,*,hdr:bool=False,size=None) -> None:
    # This proves the GPU can actually encode Main10, not just that ffmpeg lists NVENC.
    f=tool(c,'ffmpeg')
    args=[f,'-hide_banner','-loglevel','error','-nostdin']
    if hdr:args+=['-init_hw_device',vulkan_device(c),'-filter_hw_device','vk']
    dims='7680x4320' if size==(7680,4320) and not hdr else '128x72'
    args+=['-f','lavfi','-i',f'color=c=red:s={dims}:r=24:d=0.08']
    args+=['-vf',hdr_vf(upscale=True,size=size or (3840,2160))+',format=p010le' if hdr else 'format=p010le']
    args+=['-frames:v','1',*hevc_encode_args(c,'nvenc',hdr=hdr),'-f','null','-']
    tell('[NVENC PREFLIGHT] Checking HEVC Main10 GPU encoding'+(' with Vulkan HDR chain' if hdr else '')+'...')
    try:run_cmd(args,capture=True)
    except PipelineError as e:
        raise PipelineError('NVENC Main10 preflight failed. Check NVIDIA driver, GPU and FFmpeg. '                            'Use --encoder x265 for CPU fallback. '+str(e)) from e
    tell('[NVENC PREFLIGHT] PASS. Hardware HEVC Main10 encoder available.')

def existing_greek(src: Path) -> Path | None:
    candidates = [src.parent/'_Subtitles'/f'{src.stem}.el.srt', src.parent / '_Subtitles'/'greek.srt',
                  src.parent/f'{src.stem}.el.srt']
    for p in candidates:
        if p.is_file() and p.stat().st_size:
            validate_srt(p)
            return p
    return None

def validate_srt(srt: Path) -> int:
    try:
        text = srt.read_text(encoding='utf-8-sig')
    except UnicodeDecodeError as e:
        raise PipelineError(f'Greek SRT must be UTF-8: {srt}') from e
    stamps = list(SRT_TIMING.finditer(text))
    if not stamps:
        raise PipelineError(f'No valid subtitle timestamps in {srt}')
    def ms(t: str) -> int:
        h,m,s = t.replace(',','.').split(':')
        whole, dec = s.split('.')
        return ((int(h)*60+int(m))*60+int(whole))*1000+int(dec)
    prev = -1
    for match in stamps:
        start, end = ms(match.group(1)), ms(match.group(2))
        if start >= end or start < prev:
            raise PipelineError(f'Invalid or out-of-order Greek SRT timestamp at {match.group(0)}')
        prev = start
    if not any('\u0370' <= ch <= '\u03ff' or '\u1f00' <= ch <= '\u1fff' for ch in text):
        raise PipelineError(f'Greek SRT has no Greek characters: {srt}')
    return len(stamps)

def prepare_english(c: dict, info: dict, src: Path, paths: dict) -> str:
    subdir = paths['subdir']
    subdir.mkdir(parents=True, exist_ok=True)
    manual = subdir/'english.srt'
    if manual.is_file():
        return f'Existing English file: {manual}'
    tracks = info.get('mkv_tracks', [])
    candidates = [t for t in tracks if t.get('type') == 'subtitles' and
                  t.get('properties',{}).get('language','').lower() in ENGLISH]
    # Matroska text can be exported directly. PGS (bitmap) requires OCR.
    texts = [t for t in candidates if mkv_codec_id(t)=='S_TEXT/UTF8']
    pgss = [t for t in candidates if mkv_codec_id(t)=='S_HDMV/PGS']
    if texts and tool(c,'mkvextract',False):
        run_cmd([tool(c,'mkvextract'),'tracks',str(src),f"{texts[0]['id']}:{manual}"], paths['logs'])
        if manual.is_file():
            return f'English SRT extracted: {manual}'
    if pgss and tool(c,'mkvextract',False):
        sup = subdir/'english_for_OCR.sup'
        if not sup.exists():
            run_cmd([tool(c,'mkvextract'),'tracks',str(src),f"{pgss[0]['id']}:{sup}"], paths['logs'])
        return f'English Blu-ray PGS extracted to {sup}. OCR it using Subtitle Edit, save as {manual}.'
    return f'No extractable English SRT found. Supply {manual} from an English subtitle source / transcription.'

def save_job(job: dict, paths: dict):
    job['updated_utc'] = now()
    write_json(paths['job'], job)

def output_manifest(job: dict, paths: dict):
    write_json(paths['output']/(job['id'] + '.manifest.json'),job)

def set_status(job:dict, paths:dict, status:str, note:str=''):
    job['status'] = status
    if note:
        job.setdefault('notes', []).append(f'{now()} {note}')
    save_job(job, paths)
    tell(f'[STATUS] {status}: {note}')

def video_duration(c:dict, p:Path) -> float:
    obj=probe(c,p)
    return float(obj.get('format',{}).get('duration',0) or 0)

def check_output(c:dict, source:Path, output:Path, *, expect_audio:int|None=None, expect_subs:int|None=None,
                 duration:float|None=None, width:int|None=None, height:int|None=None, fps:Fraction|None=None):
    if not output.is_file() or output.stat().st_size<1000:
        raise PipelineError(f'Output missing or empty: {output}')
    data=probe(c,output)
    v=video_track(data)
    if width and int(v.get('width',0)) != width: raise PipelineError(f'{output.name}: wrong width, {v.get("width")}, need {width}')
    if height and int(v.get('height',0)) != height: raise PipelineError(f'{output.name}: wrong height, {v.get("height")}, need {height}')
    if fps and abs(float(fps_fraction(v))-float(fps))>0.07:
        raise PipelineError(f'{output.name}: frame rate changed from {fps} to {fps_fraction(v)}')
    if duration is not None:
        got = float(data.get('format',{}).get('duration',0) or 0)
        if not got or abs(got-duration)>max(0.6,min(3.0,duration*0.002)):
            raise PipelineError(f'{output.name}: duration mismatch, expected {duration:.3f}, got {got:.3f}')
    a = sum(s.get('codec_type')=='audio' for s in data.get('streams',[]))
    s = sum(s.get('codec_type')=='subtitle' for s in data.get('streams',[]))
    if expect_audio is not None and a<expect_audio: raise PipelineError(f'{output.name}: lost audio streams {a} vs {expect_audio}')
    if expect_subs is not None and s<expect_subs: raise PipelineError(f'{output.name}: lost subtitle streams {s} vs {expect_subs}')
    return {'path':str(output),'bytes':output.stat().st_size,'duration':data.get('format',{}).get('duration'),
            'width':v.get('width'),'height':v.get('height'),'fps':str(fps_fraction(v)),'audio_tracks':a,'subtitle_tracks':s}

def mux_final(c:dict, src:Path, video:Path|None, greek:Path|None, dest:Path, log:Path):
    control.partial(dest)
    mkv=tool(c,'mkvmerge')
    args=[mkv,'--output',str(dest)]
    if video:
        # Ignore all auxiliary streams on the intermediate. Keep ORIGINAL audio, subtitles,
        # chapters, attachments and metadata from source unmodified where possible.
        args += ['--no-audio','--no-subtitles','--no-chapters','--no-attachments','--no-global-tags',str(video),
                 '--no-video',str(src)]
    else:
        args += [str(src)]
    if greek:
        import subtitle_manager as sm
        default=c.get('_greek_default') is True
        source_flags=[]
        for track in identify(c,src).get('tracks',[]):
            if track.get('type')=='subtitles':
                flag='no' if default or not track.get('properties',{}).get('default_track',True) else 'yes'
                source_flags+=['--default-track-flag',f"{track['id']}:{flag}"]
        args[-1:-1]=source_flags
        args+=['--language','0:ell','--track-name','0:Greek','--default-track-flag',
               '0:yes' if default else '0:no',str(greek)]
    run_cmd(args,log,ok=(0,1))
    if greek:sm.verify(c,src,dest,greek,default)


def output_name(src:Path, mode:str, sample:float, target:str, variant:str='') -> str:
    tag=f'{mode}-{target}' + ('-SAMPLE' if sample else '')
    suffix=f'__{variant}' if variant else ''
    return f'{src.stem}__Cinema-{tag}{suffix}.mkv'

SIZES={'1080p':(1920,1080),'4k':(3840,2160),'8k':(7680,4320)}

def geometry(vf,info,target):
    if target not in SIZES:return vf
    width,height=SIZES[target]
    try:dar=Fraction(str(info.get('display_aspect_ratio')).replace(':','/'))
    except (ValueError,ZeroDivisionError):
        try:sar=Fraction(str(info.get('sample_aspect_ratio')).replace(':','/'))
        except (ValueError,ZeroDivisionError):sar=1
        dar=Fraction(info['width'],info['height'])*sar
    if dar<=0:raise PipelineError('Invalid display aspect ratio')
    w=min(width,max(2,2*round(height*dar/2)))
    h=min(height,max(2,2*round(width/dar/2)))
    return vf.replace(f'{width}:{height}:flags=lanczos:force_original_aspect_ratio=decrease:reset_sar=1',f'{w}:{h}:flags=lanczos')

def ff_filters(info:dict, cadence:str, target:str) -> tuple[str,list[str]]:
    filters=[]
    col=info['colour']
    fps=Fraction(info['fps']) if info['fps'] else None
    if cadence=='ivtc':
        filters += ['fieldmatch','decimate']
    elif cadence=='deinterlace':
        filters += ['bwdif=mode=send_frame:parity=auto:deint=all']
    elif cadence=='auto':
        if video_track(info['ffprobe']).get('field_order') in ('tt','bb','tb','bt'):
            filters += ['bwdif=mode=send_frame:parity=auto:deint=interlaced']
            tell('[WARNING] Interlaced stream: using bwdif; check whether this is telecined FILM and would benefit from --cadence ivtc')
        elif fps and 29.8<float(fps)<30.1 and info['height']<=576:
            tell('[WARNING] NTSC SD at ~29.97: it may be telecined. Review sample; consider --cadence ivtc.')
    elif cadence!='progressive':
        raise PipelineError('Unknown cadence')
    if info['kind']=='sd_2d':
        filters += ['hqdn3d=1:1:2:2']
    colour_args=[]
    if target in SIZES:
        w,h=SIZES[target]
        # reset_sar=1 respects anamorphic DVD sample aspect ratio before padding.
        filters += [f'scale={w}:{h}:flags=lanczos:force_original_aspect_ratio=decrease:reset_sar=1',
                    f'pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=black','setsar=1']
        # Only mark BT.709 when source explicitly reports it. For NTSC/PAL SD, retain
        # color info for review. Never fake HDR by changing colour metadata.
    filters += ['format=yuv420p10le']
    if col['transfer']=='bt709' and col['primaries']=='bt709' and col['matrix']=='bt709':
        colour_args = ['-color_primaries','bt709','-color_trc','bt709','-colorspace','bt709']
    elif info['kind']=='sd_2d':
        tell('[WARNING] SD colour metadata not confirmed as BT.709. Upscale is geometry-only; verify BT.601/709 colours visually. Do not treat this as colour-restored master.')
    return ','.join(filters), colour_args

HDR_PEAKS={'conservative':250,'balanced':400,'aggressive':600}

def colour_2d(info):
    col=info['colour']
    sd=info['kind']=='sd_2d'
    default=('bt470bg' if info['height']>486 else 'smpte170m') if sd else 'bt709'
    def pick(key,fallback):
        value=col.get(key)
        return fallback if value in (None,'','unknown','unspecified','reserved') else value
    return (pick('matrix',default),pick('primaries',default),pick('transfer','bt709'),
            'full' if col.get('range') in ('pc','full') else 'limited')

def pq_filter(info,profile):
    matrix,primaries,trc,rng=colour_2d(info)
    peak=HDR_PEAKS[profile]
    # Linear BT.2020 RGB. Preserve the lower half of a 100-nit reference
    # scale, then add a quadratic highlight lift with continuous slope.
    x='val/maxval'
    curve=f'maxval*(100*{x}+{peak-100}*pow(max(0,2*{x}-1),2))/{peak}'
    lut=':'.join(f"{ch}='{curve}'" for ch in 'rgb')
    return (f'zscale=min={matrix}:pin={primaries}:tin={trc}:rin={rng}:t=linear:p=bt2020:npl=100,'
            f'format=gbrp16le,lutrgb={lut},'
            f'zscale=tin=linear:pin=bt2020:t=smpte2084:m=bt2020nc:p=bt2020:r=limited:npl={peak},'
            'format=yuv420p10le')

def paired_2d(c,info,src,paths,job,greek,prepared=None):
    if any(info.get(k) for k in ('hdr_detected','dolby_vision_detected','mvc_detected')):
        raise PipelineError('Paired rendering requires 2D SDR.')
    profile=job['hdr_profile']
    sample=job['sample']
    backend=encoder_backend(c,job)
    vf,_=ff_filters(info,job['cadence'],job['resolution'])
    vf=geometry(vf,info,job['resolution'])
    if prepared:vf=prepared[1]
    width,height=SIZES.get(job['resolution'],(info['width'],info['height']))
    matrix,primaries,trc,rng=colour_2d(info)
    tell(f'[HDR] {profile}, input {matrix}/{primaries}/{trc}/{rng}. Check inferred colour on a sample.')
    # Keep the source matrix and range through scaling and padding.
    tags=f'setparams=range={rng}:color_primaries={primaries}:color_trc={trc}:colorspace={matrix}'
    graph=f'[0:v:0]{tags},{vf},split=2[sdr][base];[base]{pq_filter(info,profile)}[hdr]'
    only=job.get('hdr_only',False)
    if only:graph=f'[0:v:0]{tags},{vf},{pq_filter(info,profile)}[hdr]'
    stem=Path(output_name(src,job['mode'],sample,job['resolution'],job['id'].rsplit('-',1)[-1])).stem
    if sample:stem+=f"__at-{int(job['sample_at'])}s"
    labels=['SDR','HDR-PQ-'+profile]
    dests=[paths['output']/f'{stem}__{s}.mkv' for s in labels]
    videos=[paths['work']/f'pair-{i}.mkv' for i in range(2)]
    if any(p.exists() for p in dests):
        raise PipelineError('Paired output already exists. Use a new revision.')
    if not all(p.exists() for p in videos[int(only):]):
        if backend=='nvenc':nvenc_preflight(c,size=(width,height))
        args=[tool(c,'ffmpeg'),'-hide_banner','-nostdin','-y','-loglevel','warning','-progress','pipe:2']
        if sample and not (prepared and prepared[2]):args+=['-ss',str(job['sample_at']),'-t',str(sample)]
        args+=['-i',str(prepared[0] if prepared else src),'-filter_complex',graph]
        parts=[p.with_suffix('.part.mkv') for p in videos]
        for i,p in enumerate(parts):
            if only and not i:continue
            control.partial(p)
            args+=['-map','[hdr]' if i else '[sdr]',*hevc_encode_args(c,backend,hdr=bool(i))]
            if not i:
                args+=['-color_primaries',primaries,'-color_trc',trc,'-colorspace',matrix,
                       '-color_range','pc' if rng=='full' else 'tv']
            args+=[str(p)]
        set_status(job,paths,'encoding_pair','Rendering HDR only' if only else 'Rendering SDR and PQ from the same frames')
        run_cmd(args,paths['logs'])
        verify_hdr_eyes(c,[parts[1]])
        for part,p in zip(parts[int(only):],videos[int(only):]):part.replace(p)
    return publish_grades(c,info,src,paths,job,greek,videos)

def publish_grades(c,info,src,paths,job,greek,videos,staged=False):
    sample=job['sample']
    trc=colour_2d(info)[2]
    width,height=SIZES.get(job['resolution'],(info['width'],info['height']))
    stem=Path(output_name(src,job['mode'],sample,job['resolution'],job['id'].rsplit('-',1)[-1])).stem
    if sample:stem+=f"__at-{int(job['sample_at'])}s"
    dests=[paths['output']/f'{stem}__{s}.mkv' for s in ['SDR','HDR-PQ-'+job['hdr_profile']]]
    set_status(job,paths,'mux_pair','Checking encoded outputs')
    results=[]
    pending=[]
    for i,(video,dest) in enumerate(zip(videos,dests)):
        if job.get('hdr_only') and not i:continue
        tmp=paths['work']/f'publish-{i}.mkv'
        if sample and staged:
            control.partial(tmp)
            run_cmd([tool(c,'ffmpeg'),'-nostdin','-v','warning','-y','-i',video,'-ss',str(job['sample_at']),'-t',str(sample),'-i',src,
                     '-map','0:v:0','-map','1:a?','-map_chapters','-1','-c','copy',tmp],paths['logs'])
        elif sample:tmp=video
        else:
            tmp.unlink(missing_ok=True)
            mux_final(c,src,video,greek,tmp,paths['logs'])
        result=check_output(c,src,tmp,duration=sample or info['duration'] or None,
            expect_audio=None if sample and not staged else info['audio_tracks'],
            expect_subs=None if sample else info['subtitle_tracks']+int(bool(greek)),
            width=width,height=height)
        v=video_track(probe(c,tmp))
        if v.get('pix_fmt')!='yuv420p10le' or v.get('color_transfer')!=('smpte2084' if i else trc):
            raise PipelineError('Unexpected bit depth or transfer in '+str(tmp))
        if i:verify_hdr_eyes(c,[tmp])
        result.update(path=str(dest),is_hdr=bool(i))
        results.append(result)
        pending.append(tmp)
    if len(results)==2 and (results[0]['fps']!=results[1]['fps'] or abs(float(results[0]['duration'])-float(results[1]['duration']))>0.1):
        raise PipelineError('SDR and HDR timing mismatch.')
    created=[]
    try:
        for tmp,item in zip(pending,results):
            dest=Path(item['path'])
            if ssd.get(job['id']):
                ssd.publish(tmp,dest)
                created.append(dest)
                continue
            try:
                os.link(tmp,dest)
                created.append(dest)
                continue
            except FileExistsError:raise
            except OSError:pass  # Different volumes or a filesystem without hard links
            with dest.open('xb') as out:
                created.append(dest)
                with tmp.open('rb') as inp:
                    while chunk:=inp.read(4*1024*1024):
                        control.checkpoint()
                        out.write(chunk)
    except (Exception,control.Cancelled):
        for p in created:p.unlink(missing_ok=True)
        raise
    if not ssd.get(job['id']):
        for tmp in pending:tmp.unlink(missing_ok=True)
    job['outputs']=results
    finish(job,paths,c)

def encode_sdr(c:dict, info:dict, src:Path, dest:Path, cadence:str, target:str,
               sample:float, at:float, log:Path, backend:str='x265'):
    if info['hdr_detected'] or info['dolby_vision_detected'] or info['mvc_detected']:
        raise PipelineError('SDR encoder refused HDR/DV/MVC source. Use passthrough for HDR/DV or stereoscopic processor for MVC.')
    filters,colargs=ff_filters(info,cadence,target)
    filters=geometry(filters,info,target)
    args=[tool(c,'ffmpeg'),'-hide_banner','-nostdin','-y','-loglevel','warning','-progress','pipe:2','-stats_period','2']
    if sample: args += ['-ss',str(at)]
    args += ['-i',str(src),'-map','0:v:0','-an','-sn','-dn','-vf',filters]
    if sample: args += ['-t',str(sample)]
    if backend=='nvenc':
        nvenc_preflight(c,size=SIZES.get(target))
        # FFmpeg inserts the required 10-bit planar -> P010 conversion.
    args += [*hevc_encode_args(c,backend),*colargs,'-f','matroska',str(dest)]
    run_cmd(args,log)

def topaz_settings_template(work:Path):
    target=work/'topaz_settings.json'
    if not target.exists():
        write_json(target,{'model':'FILL IN after rendering','topaz_version':'FILL IN',
                           'processing_settings':'FILL IN', 'both_eyes_identical_settings':None,
                           'notes':'Original FPS preserved; 4K 10-bit/lossless export requested'})

def prepare_topaz_2d(c:dict, info:dict, src:Path, paths:dict, job:dict):
    if info['hdr_detected'] or info['dolby_vision_detected']:
        raise PipelineError('HDR/Dolby Vision AI colour pipeline is NOT implemented in v0.1; use passthrough. Do not let Topaz silently convert HDR to SDR.')
    fpath=paths['work']/'topaz_in_2d.mkv'
    if not fpath.exists():
        control.partial(fpath)
        filters,_=restoration.filters(info,job,True) if job.get('recipe') else ff_filters(info,job['cadence'],'native')
        args=[tool(c,'ffmpeg'),'-hide_banner','-nostdin','-y','-loglevel','warning']
        if job['sample']: args+=['-ss',str(job['sample_at'])]
        args += ['-i',str(src),'-map','0:v:0','-an','-sn','-dn','-vf',filters]
        if job['sample']: args+=['-t',str(job['sample'])]
        args += ['-c:v','ffv1','-level','3','-slicecrc','1','-f','matroska',str(fpath)]
        run_cmd(args,paths['logs'])
    duration=job['sample'] if job['sample'] else info['duration']
    check_output(c,src,fpath,duration=duration if duration>0 else None)
    topaz_settings_template(paths['work'])
    expected=paths['work']/'topaz_out_2d.mkv'
    size='x'.join(map(str,SIZES['1080p' if job.get('recipe',{}).get('two_pass') else job['resolution']])) if job.get('recipe') else '3840x2160'
    rate=fps_fraction(video_track(probe(c,fpath))) if job.get('recipe') else info['fps']
    note=f'Import {fpath} into Topaz GUI. Preserve input FPS ({rate}); export {size} as FFV1 to EXACT path {expected}. Then run resume.\n'
    (paths['work']/'TOPAZ_HANDOFF.txt').write_text(note,encoding='utf-8')
    job['topaz_input']=[str(fpath)]
    job['topaz_expected']=[str(expected)]
    set_status(job,paths,'await_topaz',note)

def video_and_mux(c:dict, info:dict, src:Path, paths:dict, job:dict,
                  encoded:Path|None, greek:Path|None):
    paths['output'].mkdir(parents=True,exist_ok=True)
    dest=paths['output']/output_name(src,job['mode'],job['sample'],job['resolution'],job['id'].rsplit('-',1)[-1])
    if job['sample']:
        dest=dest.with_name(f"{dest.stem}__at-{int(job['sample_at'])}s.mkv")
    if dest.exists():
        raise PipelineError(f'Output already exists. Refusing to overwrite: {dest}')
    if job['sample'] and encoded:
        # A sample has no matching 10-second audio/subtitles. Do NOT mux full-length audio.
        control.partial(dest)
        with Path(encoded).open('rb') as inp,dest.open('xb') as out:
            while chunk:=inp.read(4*1024*1024):
                control.checkpoint()
                out.write(chunk)
        result=check_output(c,src,dest)
        control._partial.discard(dest)
        job['outputs']=[result]
        finish(job,paths,c)
        return
    if encoded is None and greek is None:
        job['outputs']=[{'path':str(src),'note':'Original source unchanged; no redundant copy produced.'}]
        finish(job,paths,c)
        return
    tmp=dest.with_name(dest.stem+'.PART.mkv')
    if tmp.exists():
        raise PipelineError(f'Partial output exists: {tmp}. Inspect/remove manually before retrying.')
    if encoded and ssd.get(job['id']):
        space=ssd.stage(paths['work'],'mux',[encoded],encoded.stat().st_size+src.stat().st_size)
        mux=space/'mux.part.mkv'
        mux_final(c,src,encoded,greek,mux,paths['logs'])
        ssd.copy_verified(mux,tmp)
    else:mux_final(c,src,encoded,greek,tmp,paths['logs'])
    # Note: MKV 3D stream can be listed as two separate tracks; compare original stream counts.
    expected=job['source_analysis']['duration']
    result=check_output(c,src,tmp,expect_audio=info['audio_tracks'],
         expect_subs=info['subtitle_tracks'] + (1 if greek else 0),
         duration=expected if expected>0 else None)
    validation=probe(c,tmp)
    if encoded is None:
        # Copy/remux must preserve video and audio codecs and protected HDR signalling.
        orig_streams=info['ffprobe'].get('streams',[])
        copy_streams=validation.get('streams',[])
        for media_type in ('video','audio'):
            from_src=sorted(x.get('codec_name','') for x in orig_streams if x.get('codec_type')==media_type)
            from_dst=sorted(x.get('codec_name','') for x in copy_streams if x.get('codec_type')==media_type)
            if from_src != from_dst:
                raise PipelineError(f'Remux changed {media_type} codec inventory: {from_src} -> {from_dst}. Partial output retained.')
        if info['hdr_detected']:
            before=info['colour']['transfer']; after=video_track(validation).get('color_transfer','unknown')
            if before not in ('unknown',after):
                raise PipelineError(f'Remux lost HDR transfer metadata: {before} -> {after}. Partial output retained.')
        if info['dolby_vision_detected'] and not is_dv(validation):
            raise PipelineError('Remux lost detectable Dolby Vision signalling. Partial output retained.')
        if info['mvc_detected'] and 'V_MPEG4/ISO/MVC' not in [mkv_codec_id(t) for t in identify(c,tmp).get('tracks',[])]:
            raise PipelineError('Remux lost MVC stereoscopic video track. Partial output retained.')
    tmp.rename(dest)
    result['path']=str(dest)
    job['outputs']=[result]
    finish(job,paths,c)

def finish(job:dict,paths:dict,c:dict):
    import editions
    src=Path(job['source_analysis']['source']['path'])
    stereo=job['source_analysis'].get('mvc_detected') and job['mode']!='passthrough'
    if stereo:
        lossless=job.get('packing_inputs') or (job.get('topaz_expected') if job['mode']=='topaz' else None)
        editions.automatic(c,src,job,lambda: save_job(job,paths),lossless)
    upload=job.get('subtitle_ticket')
    if upload and job.get('greek',{}).get('status')=='external' and not job['sample']:
        job['greek'].update(embedded=True,default=upload.get('default',False))
        if upload.get('cleanup'):job['greek'].pop('path',None)
    set_status(job,paths,'completed','Outputs validated. Original source untouched.')
    output_manifest(job,paths)
    if upload and job['greek'].get('embedded'):
        import subtitle_manager as sm
        sm.cleanup(upload)
    if stereo:
        editions.retention(c,src,job)
        save_job(job,paths);output_manifest(job,paths)
    cleanup_work(job,paths,c,stereo)

def cleanup_work(job,paths,c,stereo):
    if ssd.get(job.get('id','')):return
    import editions
    if c.get('cleanup_after_success',False) or stereo:
        # Only delete the deterministic ONE-JOB work folder, never an arbitrary parent.
        work=paths['work']
        src=Path(job['source_analysis']['source']['path'])
        authorized=job_paths(src,job['mode'],job['sample'],c,job['resolution'],job['cadence'],job['sample_at'],job.get('hdr_experiment',False),encoder_backend(c,job),job.get('revision',''))['work']
        if work==authorized and work.is_dir() and work.name.startswith(job['id']) and (job.get('outputs') or job.get('picture_only')):
            if stereo:
                clean=editions.settings(c)['clean_demux']
                if not clean or not c.get('cleanup_after_success',False):
                    for child in list(work.iterdir()):
                        demux=child.name in ('demux','demux_split_subtracks')
                        if child.is_symlink() or (demux and not clean) or (not demux and not c.get('cleanup_after_success',False)):continue
                        if child.is_dir():shutil.rmtree(child)
                        else:child.unlink()
                    return
            shutil.rmtree(work)
            tell('[CLEANUP] Removed completed job workspace. Persistent manifest and source remain.')

def job_context(c:dict,job:dict) -> tuple[Path,dict,dict]:
    src=Path(job['source_analysis']['source']['path'])
    if not src.is_file(): raise PipelineError(f'Original source no longer accessible: {src}')
    orig=job['source_analysis']['source']
    st=src.stat()
    if st.st_size!=orig['size'] or st.st_mtime_ns!=orig['mtime_ns']:
        raise PipelineError('Source file changed since job creation. Refusing to continue with stale offsets.')
    paths=job_paths(src,job['mode'],job['sample'],c,job['resolution'],job['cadence'],job['sample_at'],job.get('hdr_experiment',False),encoder_backend(c,job),job.get('revision',''))
    return src,paths,job['source_analysis']

def find_existing_job(src:Path,c:dict,job_id:str|None=None) -> dict:
    root=Path(c['scratch_root']) if c.get('scratch_root') else src.parent/'_MasteringWork'
    jobs=list(ssd.job_files(src))+list((src.parent/'_MasteringWork').glob('*/job.json'))+list(root.glob('*/job.json')) + list((src.parent/'_CinemaOutput').glob('*.manifest.json'))
    if not jobs: raise PipelineError(f'No job manifest under {src.parent}')
    jobs=[p for p in jobs if read_json(p).get('source_analysis',{}).get('source',{}).get('path')==str(src.resolve()) and
          (job_id is None or read_json(p).get('id')==job_id)]
    if not jobs: raise PipelineError(f'No suspended job for {src}')
    jobs.sort(key=lambda p:(read_json(p).get('status')!='completed',p.stat().st_mtime),reverse=True)
    return read_json(jobs[0])

def stereo_tracks(c:dict,src:Path) -> list[dict]:
    probe_run=subprocess.run([tool(c,'tsmuxer'),str(src)],timeout=120,stdout=subprocess.PIPE,stderr=subprocess.PIPE,encoding='utf-8',errors='replace')
    txt=probe_run.stdout+'\n'+probe_run.stderr
    if probe_run.returncode not in (0,1):
        raise PipelineError(f'tsMuxeR source inspection failed ({probe_run.returncode}): {txt[-2000:]}')
    tracks=[]
    current=None
    for line in txt.splitlines():
        m=re.match(r'^\s*Track ID:\s*(\d+)',line)
        if m:
            current={'id':m.group(1)}
            tracks.append(current)
        elif current:
            m=re.match(r'^\s*Stream ID:\s*(\S+)',line)
            if m:current['codec']=m.group(1)
    return tracks

def stereo_demux(c:dict, src:Path, work:Path, log:Path) -> tuple[Path,Path|None]:
    """Handle separate AVC/MVC and possible combined streams. Reuse legacy 25 GiB demux.

    An MVC-only file could instead be DEPENDENT-ONLY, so never claim two eyes
    until stereo_raw_qc independently decodes and compares them.
    """
    dest=work/'demux'
    dest.mkdir(parents=True,exist_ok=True)
    def locate(folder:Path, legacy:bool=False) -> tuple[Path,Path|None]|None:
        if not folder.is_dir():return None
        allfiles=[p for p in folder.rglob('*') if p.is_file() and p.suffix.lower() in ('.264','.h264','.mvc') and p.stat().st_size>1024*1024]
        if legacy:
            # Never pick unrelated movies or files from another user's title.
            allfiles=[p for p in allfiles if p.name.lower().startswith(src.stem.lower()+'.') or p.name.lower().startswith(src.stem.lower()+'_')]
        bases=[p for p in allfiles if p.suffix.lower() in ('.264','.h264')]
        deps=[p for p in allfiles if p.suffix.lower()=='.mvc']
        if bases and deps:
            return max(bases,key=lambda p:p.stat().st_size),max(deps,key=lambda p:p.stat().st_size)
        if len(deps)==1 and not bases:
            # The single .mvc may contain BOTH views (as happened in this title).
            # Confirm using VSPipe and raw L/R checks before the expensive encode.
            return deps[0],None
        if len(bases)==1 and not deps:
            return bases[0],None
        return None
    saved=locate(dest)
    if saved:
        tell(f'[STEREO] Reusing job demux: {saved[0]}'+(f' + {saved[1]}' if saved[1] else ' (single stream, MUST validate 2 views)'))
        return saved
    if any(dest.iterdir()):
        raise PipelineError(f'Unrecognised or partial demux files in {dest}. Inspect manually; no automatic deletion.')
    split=work/'demux_split_subtracks'
    saved=locate(split)
    if saved and saved[1] is not None:
        tell(f'[STEREO] Reusing verified split input: {saved[0]} + {saved[1]}')
        return saved
    legacy=src.parent/'_CinemaWork'/'demux'
    saved=locate(legacy,legacy=True)
    if saved:
        tell(f'[STEREO] Reusing your EXISTING legacy extraction WITHOUT re-demux: {saved[0]}')
        tell('[STEREO] This file still needs to prove that it contains two distinct views.')
        return saved
    tracks=stereo_tracks(c,src)
    selected=[t for t in tracks if t.get('codec') in ('V_MPEG4/ISO/AVC','V_MPEG4/ISO/MVC')]
    if not any(t.get('codec')=='V_MPEG4/ISO/MVC' for t in selected):
        raise PipelineError('tsMuxeR did not report MVC. Inspect in GUI.')
    # DO NOT issue two contradictory lines for track=1 as the old script did.
    # Prefer MVC for shared IDs, which might yield a single combined .mvc.
    unique={}
    for t in selected:
        ident=t['id']
        if ident not in unique or t['codec']=='V_MPEG4/ISO/MVC':
            unique[ident]=t
    meta=work/'demux.meta'
    meta.write_text('MUXOPT --demux\n'+'\n'.join(f'{t["codec"]}, "{src.as_posix()}", track={t["id"]}' for t in unique.values())+'\n',encoding='utf-8')
    tell('[STEREO] No reusable raw streams found; starting tsMuxeR once. This may be slow.')
    with control.demux(dest):
        run_cmd([tool(c,'tsmuxer'),str(meta),str(dest)],log,ok=(0,1))
    saved=locate(dest)
    if not saved:
        raise PipelineError(f'Unexpected tsMuxeR demux output: {dest}. Do not discard files; inspect {log}')
    return saved

def stereo_script(c:dict, info:dict,work:Path,base:Path,dep:Path|None) -> Path:
    fps=Fraction(info['fps'])
    p=work/'stereo.vpy'
    lines=['import vapoursynth as vs','core=vs.core',
           f'core.std.LoadPlugin({str(tool(c,"mvc_plugin"))!r})',
           f'source={str(base)!r}',f'fpsnum={fps.numerator}',f'fpsden={fps.denominator}']
    if dep is not None:
        lines.append(f'dependent={str(dep)!r}')
        arg=',dependent=dependent'
    else:
        arg=''
    lines += [f'a=core.mvc.Source(source{arg},stack="base",fpsnum=fpsnum,fpsden=fpsden)',
              f'b=core.mvc.Source(source{arg},stack="right",fpsnum=fpsnum,fpsden=fpsden)',
              'a.set_output(0)','b.set_output(1)','']
    p.write_text('\n'.join(lines),encoding='utf-8')
    return p

def qc_probe_starts(nframes:int, fps:float, preferred:int) -> list[int]:
    """Avoid false 3D failures on identical left/right studio logos and credits.

    Two genuinely different eye streams can legally have long stretches of
    identical images. The beginning of a movie is a particularly poor choice.
    Test multiple widely separated positions before calling a stream mono.
    """
    if nframes < 5:
        raise PipelineError(f'Cannot check stereo: video contains only {nframes} frames')
    last=nframes-5
    # For full jobs, do not start at frame zero (often a 2D studio logo).
    # For short samples, use the preferred sample position first.
    seconds=[300, 900, 1800, 3000, 4200]
    candidates=[preferred]+[round(fps*t) for t in seconds]+[round(last*f) for f in (0.25,0.5,0.75)]
    starts=[]
    for v in candidates:
        if 0<=v<=last and v not in starts:
            starts.append(v)
    # Always include first frames as last resort, not as sole proof.
    if 0 not in starts:starts.append(0)
    return starts


def stereo_raw_qc(c:dict,script:Path,start:int,work:Path,nframes:int,fps:float) -> None:
    """Decode same-time samples from both outputs at several film locations.

    Accept a valid stereoscopic stream if ANY selected scene differs; identical
    studio logos and other shared 2D frames are NOT grounds to reject it.
    Store actual hashes and decoder logs for diagnosis when everything matches.
    """
    def frames_md5(index:int,offset:int)->list[str]:
        cmdvs=[tool(c,'vspipe'),'--start',str(offset),'--end',str(offset+4),
               '--outputindex',str(index),'--container','y4m',str(script),'-']
        cmdff=[tool(c,'ffmpeg'),'-hide_banner','-loglevel','error','-nostdin',
               '-f','yuv4mpegpipe','-i','pipe:0','-frames:v','5','-f','framemd5','-']
        logfile=work/f'raw_eye{index}_qc_frame{offset}.log'
        with logfile.open('wb') as err:
            p1=subprocess.Popen(cmdvs,stdout=subprocess.PIPE,stderr=err)
            try:
                assert p1.stdout is not None
                p2=subprocess.run(cmdff,stdin=p1.stdout,stdout=subprocess.PIPE,stderr=err)
                p1.stdout.close()
                rc=p1.wait()
            finally:
                if p1.poll() is None:p1.kill();p1.wait()
        if rc or p2.returncode:
            raise PipelineError(f'Raw MVC eye {index} could not decode near frame {offset} (VSPipe={rc}, FFmpeg={p2.returncode}). Read {logfile}.')
        return [line.rsplit(',',1)[-1].strip() for line in p2.stdout.decode('utf-8','replace').splitlines() if line and not line.startswith('#')]
    results=[]
    offsets=qc_probe_starts(nframes,fps,start)
    for off in offsets:
        tell(f'[STEREO QC] Testing both eyes near {off/fps:.1f}s (frame {off})...')
        left,right=frames_md5(0,off),frames_md5(1,off)
        row={'frame':off,'seconds':round(off/fps,2),'left_count':len(left),'right_count':len(right),
             'different':len(left)==5 and len(right)==5 and left!=right,
             'left_hashes':left,'right_hashes':right}
        results.append(row)
        if row['different']:
            write_json(work/'stereo_raw_qc.json',{'result':'pass','checks':results})
            tell(f'[STEREO RAW QC] PASS: both eyes contain 5 frames at {off/fps:.1f}s and DIFFER. No re-demux needed.')
            return
        tell(f'[STEREO QC] Not distinct at {off/fps:.1f}s: left={len(left)} frames, right={len(right)} frames. Checking another scene.')
    write_json(work/'stereo_raw_qc.json',{'result':'failed','checks':results})
    raise PipelineError(f'RAW STEREO QC: no different eye samples found in {len(results)} positions. '
                        f'Could be a base-only/dependent-only stream; see {work / "stereo_raw_qc.json"}.')


def stereo_demux_split_subtracks(c:dict,src:Path,work:Path,log:Path) -> tuple[Path,Path]:
    """Demux the two subtracks from one combined MakeMKV track, safely.

    tsMuxeR's documented *subTrack* parameter is important here. In our original
    metadata both codec entries pointed at track=1 but omitted subTrack; the
    output therefore did not guarantee separate base/dependent elementary files.
    Never overwrite the legacy 25 GiB demux or the original MKV.
    """
    dest=work/'demux_split_subtracks'
    dest.mkdir(parents=True,exist_ok=True)
    def find_pair():
        files=[x for x in dest.rglob('*') if x.is_file() and x.stat().st_size>1024*1024]
        bases=[x for x in files if x.suffix.lower() in ('.264','.h264')]
        deps=[x for x in files if x.suffix.lower()=='.mvc']
        return (max(bases,key=lambda x:x.stat().st_size),max(deps,key=lambda x:x.stat().st_size)) if bases and deps else None
    existing=find_pair()
    if existing:
        tell(f'[RECOVERY] Reusing split base+dependent stream files: {existing[0]} + {existing[1]}')
        return existing
    if any(dest.iterdir()):
        raise PipelineError(f'Partial or unexpected demux already exists in {dest}; will not overwrite it. Inspect files and tsMuxeR log.')
    tracks=stereo_tracks(c,src)
    a={t['id'] for t in tracks if t.get('codec')=='V_MPEG4/ISO/AVC'}
    m={t['id'] for t in tracks if t.get('codec')=='V_MPEG4/ISO/MVC'}
    common=sorted(a&m,key=int)
    if not common:
        raise PipelineError(f'Cannot identify an AVC/MVC combined track for subTrack splitting. AVC IDs={a}, MVC IDs={m}.')
    ident=common[0]
    meta=work/'demux_split_subtracks.meta'
    meta.write_text('MUXOPT --demux\n'
                    f'V_MPEG4/ISO/AVC, "{src.as_posix()}", track={ident}, subTrack=1\n'
                    f'V_MPEG4/ISO/MVC, "{src.as_posix()}", track={ident}, subTrack=2\n',
                    encoding='utf-8')
    tell('[RECOVERY] Previous source did not prove both views. Extracting base AND dependent '
         'using tsMuxeR subTrack=1/2 (may require another full read).')
    tell(f'[RECOVERY] Using {meta}; original and old 25 GiB .mvc remain untouched.')
    with control.demux(dest):
        run_cmd([tool(c,'tsmuxer'),str(meta),str(dest)],work/'demux_split_subtracks.log',ok=(0,1))
    pair=find_pair()
    if not pair:
        names=[p.name for p in dest.iterdir()]
        raise PipelineError(f'tsMuxeR did not create separate AVC .264 and MVC .mvc subtracks. '
                            f'Found {names}. See {work / "demux_split_subtracks.log"}.')
    tell(f'[RECOVERY] Split produced AVC={pair[0].name} ({pair[0].stat().st_size/1024**3:.2f} GiB) '
         f'and MVC={pair[1].name} ({pair[1].stat().st_size/1024**3:.2f} GiB).')
    return pair


def stereo_verified_script(c:dict,src:Path,info:dict,work:Path,log:Path,
                           start:int,nframes_hint:int|None=None) -> tuple[Path,tuple[int,int,int]]:
    """Try previously demuxed stream, then correctly split only if multi-scene QC fails."""
    fps=float(Fraction(info['fps']))
    base,dep=stereo_demux(c,src,work,log)
    script=stereo_script(c,info,work,base,dep)
    dims=[stereo_info(c,script,i) for i in (0,1)]
    if dims[0]!=dims[1] or dims[0][:2]!=(1920,1080):
        raise PipelineError(f'Unexpected MVC eye dimensions/frame counts: {dims}')
    n=dims[0][2]
    check_start=max(0,min(start,n-5))
    try:
        stereo_raw_qc(c,script,check_start,work,n,fps)
        return script,dims[0]
    except PipelineError as e:
        if dep is not None:
            raise
        tell(f'[RECOVERY] Single-file demux failed multi-scene stereo QC: {e}')
        base,dep=stereo_demux_split_subtracks(c,src,work,log)
        script=stereo_script(c,info,work,base,dep)
        dims=[stereo_info(c,script,i) for i in (0,1)]
        if dims[0]!=dims[1] or dims[0][:2]!=(1920,1080):
            raise PipelineError(f'After splitting, unexpected eye dimensions/counts: {dims}')
        n=dims[0][2]
        stereo_raw_qc(c,script,max(0,min(start,n-5)),work,n,fps)
        return script,dims[0]

def stereo_info(c:dict,script:Path,index:int) -> tuple[int,int,int]:
    s=run_cmd([tool(c,'vspipe'),'--info','--outputindex',str(index),str(script),'-'],capture=True)
    found={}
    for key in ('Width','Height','Frames'):
        m=re.search(rf'\b{key}:\s*(\d+)',s)
        if not m: raise PipelineError(f'Cannot determine {key} from VSPipe: {s[:500]}')
        found[key]=int(m.group(1))
    if found['Frames']<1:raise PipelineError('MVC source had no frames')
    return found['Width'],found['Height'],found['Frames']

def hdr_vf(upscale:bool=False,size=(3840,2160)) -> str:
    """libplacebo real SDR->PQ inverse tone mapping, not an SDR video with HDR flags."""
    return ('setparams=range=tv:color_primaries=bt709:color_trc=bt709:colorspace=bt709,'
            'format=yuv420p,hwupload,'
            'libplacebo='+(f'w={size[0]}:h={size[1]}:' if upscale else '')+'format=yuv420p10le:colorspace=bt2020nc:color_primaries=bt2020:'
            'color_trc=smpte2084:range=tv:inverse_tonemapping=1,'
            'hwdownload,format=yuv420p10le')

def hdr_preflight(c:dict):
    """Fail BEFORE expensive MVC decoding if FFmpeg/Vulkan/libplacebo is unavailable."""
    filters=run_cmd([tool(c,'ffmpeg'),'-hide_banner','-filters'],capture=True)
    if not re.search(r'\blibplacebo\b',filters):
        raise PipelineError('HDR experiment requires FFmpeg with libplacebo, not available in configured FFmpeg.')
    cmd=[tool(c,'ffmpeg'),'-hide_banner','-loglevel','error','-nostdin',
         '-init_hw_device',vulkan_device(c),'-filter_hw_device','vk',
         '-f','lavfi','-i','color=c=red:s=64x64:r=24:d=0.05',
         '-vf',hdr_vf(),'-frames:v','1','-f','null','-']
    tell('[HDR PREFLIGHT] Testing inverse tone mapping with Vulkan/libplacebo on a tiny synthetic frame...')
    try:run_cmd(cmd,capture=True)
    except PipelineError as e:
        raise PipelineError('HDR preflight failed before processing the movie. Check NVIDIA Vulkan driver / libplacebo / pixel formats. Original unchanged. '+str(e)) from e
    tell('[HDR PREFLIGHT] PASS. SDR -> BT.2020/PQ experimental conversion filter available.')

def verify_hdr_eyes(c:dict,eyes:list[Path]):
    for eye in eyes:
        v=video_track(probe(c,eye))
        expected={'color_transfer':'smpte2084','color_primaries':'bt2020','color_space':'bt2020nc'}
        incorrect={k:(v.get(k),want) for k,want in expected.items() if v.get(k)!=want}
        if incorrect:
            raise PipelineError(f'{eye.name}: HDR signalling was NOT preserved correctly: {incorrect}. File retained for inspection.')
    tell('[HDR QC] PASS: each output is signalled BT.2020 + SMPTE ST 2084 (PQ). Visual colour/HDR grading still needs evaluation.')

def render_stereo_eye(c:dict,info:dict,script:Path,index:int,dest:Path,work:Path,
                      nframes:int,start:int,count:int, topaz:bool, hdr_experiment:bool=False,
                      backend:str='x265',size=(3840,2160)):
    w,h=size
    if dest.exists():
        if check_output(c,Path(info['source']['path']),dest,width=1920 if topaz else w,height=1080 if topaz else h,
                        fps=Fraction(info['fps'])):
            if hdr_experiment:verify_hdr_eyes(c,[dest])
            tell(f'[REUSE] {dest}')
            return
    if topaz:
        cmdenc=[tool(c,'ffmpeg'),'-hide_banner','-nostdin','-y','-loglevel','warning',
                '-f','yuv4mpegpipe','-i','pipe:0','-an','-sn','-c:v','ffv1','-level','3','-slicecrc','1','-f','matroska',str(dest)]
    elif hdr_experiment:
        # GPU-first variant: Vulkan/libplacebo does 4K scaling + SDR->PQ on GPU;
        # NVENC then encodes HEVC Main10. Transfer from Vulkan via system P010.
        gpu_scale=(backend=='nvenc')
        vf=(hdr_vf(upscale=True,size=size)+',format=p010le') if gpu_scale else (f'scale={w}:{h}:flags=lanczos,'+hdr_vf())
        cmdenc=[tool(c,'ffmpeg'),'-hide_banner','-nostdin','-y','-loglevel','warning',
                '-init_hw_device',vulkan_device(c),'-filter_hw_device','vk',
                '-f','yuv4mpegpipe','-i','pipe:0','-an','-sn','-vf',vf,
                *hevc_encode_args(c,backend,hdr=True),'-f','matroska',str(dest)]
    else:
        cmdenc=[tool(c,'ffmpeg'),'-hide_banner','-nostdin','-y','-loglevel','warning',
                '-f','yuv4mpegpipe','-i','pipe:0','-an','-sn',
                '-vf',f'scale={w}:{h}:flags=lanczos,format=yuv420p10le',
                *hevc_encode_args(c,backend),'-f','matroska',str(dest)]
    r=c.get('_restore')
    if r:
        vf=restoration.restore(r)
        if not topaz:vf.append(f'scale={w}:{h}:flags=lanczos')
        vf.append('format=yuv420p10le' if topaz or r['retain'] or r.get('staged') else restoration.finishing(r))
        codec=restoration.FFV if topaz or r['retain'] or r.get('staged') else hevc_encode_args(c,backend)
        cmdenc=cmdenc[:cmdenc.index('-sn')+1]+['-vf',','.join(vf),*codec,'-f','matroska',str(dest)]
    vscmd=[tool(c,'vspipe'),'--outputindex',str(index),'--container','y4m']
    if count:
        vscmd+=['--start',str(start),'--end',str(start+count-1)]
    vscmd+=['--progress',str(script),'-']
    control.partial(dest)
    log=work/f'stereo_eye{index}.log'
    tell(f'[STEREO] Processing view {index} -> {dest.name}')
    with log.open('ab') as err:
        p1=subprocess.Popen(vscmd,stdout=subprocess.PIPE,stderr=err)
        try:
            p2=subprocess.Popen(cmdenc,stdin=p1.stdout,stdout=err,stderr=err)
            assert p1.stdout is not None
            p1.stdout.close()
            rc2=p2.wait();rc1=p1.wait()
        finally:
            if p1.poll() is None:p1.kill();p1.wait()
    control.checkpoint()
    if rc1 or rc2:raise PipelineError(f'Stereo view {index} failed. VSPipe={rc1}, FFmpeg={rc2}. Log: {log}')
    expected=count if count else nframes
    # Count video packets (video-only: 1 packet ~= 1 encoded frame).
    data=run_cmd([tool(c,'ffprobe'),'-v','error','-count_packets','-select_streams','v:0',
                  '-show_entries','stream=nb_read_packets','-of','json',str(dest)],capture=True)
    n=int(json.loads(data)['streams'][0].get('nb_read_packets',-1))
    if n!=expected:raise PipelineError(f'Stereo view {index}: frame count mismatch {n}/{expected}. File retained for diagnosis.')

def stereo_qc(c:dict, left:Path,right:Path,frames:int) -> None:
    # Choose a mid-film segment for FULL videos, avoiding identical 2D opening logos.
    length=video_duration(c,left)
    seek=min(300.0,length/2) if length>120 else 0.0
    def hashes(p:Path):
        s=run_cmd([tool(c,'ffmpeg'),'-v','error','-ss',str(seek),'-i',str(p),'-frames:v','12','-f','framemd5','-'],capture=True)
        return [line.rsplit(',',1)[-1].strip() for line in s.splitlines() if line and not line.startswith('#')]
    a,b=hashes(left),hashes(right)
    if not a or len(a)!=len(b) or a==b:
        raise PipelineError('Stereo QC failed: first sample views appear identical, or hashes unavailable. Eye files retained.')
    tell(f'[STEREO QC] Views differ; {len(a)} frames compared (eye order/depth still requires visual QC).')

def stereo_process(c:dict, src:Path, info:dict,paths:dict,job:dict,topaz:bool):
    free=shutil.disk_usage(paths['work']).free
    # A ten-second sample can REUSE the legacy 25 GiB stream; do not require
    # another 34 GiB of free space just for a small sample output.
    legacy=(src.parent/'_CinemaWork'/'demux')
    reusable_legacy=legacy.is_dir() and any(p.is_file() and p.suffix.lower() in ('.264','.h264','.mvc')
                                              for p in legacy.glob('*'))
    min_bytes=(8*1024**3 if job['sample'] and reusable_legacy else
               max(20*1024**3, int(src.stat().st_size*1.1)))
    if not job['sample']:
        min_bytes=max(min_bytes,(200 if topaz else 100)*1024**3)
    if free<min_bytes:
        raise PipelineError(f'Stereo disk-space preflight: {free/1024**3:.1f} GiB free, need at least {min_bytes/1024**3:.1f} GiB estimated workspace. Move work folder to a larger disk or free space.')
    import editions
    editions.geometry(*SIZES[job['resolution']],editions.settings(c)['form'])
    if encoder_backend(c,job)=='nvenc' and not topaz:
        nvenc_preflight(c,size=SIZES[job['resolution']])
    fps=float(Fraction(info['fps']))
    # For full movies, check a genuine scene around five minutes in instead
    # of the opening logo, which can be genuinely identical in both eyes.
    qc_start=round(job['sample_at']*fps) if job['sample'] else round(300*fps)
    script,dims=stereo_verified_script(c,src,info,paths['work'],paths['logs'],qc_start)
    n=dims[2]
    start=min(max(0,round(job['sample_at']*fps)),n-1) if job['sample'] else 0
    count=min(n-start,max(1,round(job['sample']*fps))) if job['sample'] else 0
    tell(f'[STEREO] Verified both views {dims}, start={start}, count={count or "FULL"}')
    size=SIZES[job['resolution']]
    if job.get('recipe'):c=dict(c,_restore=job['recipe'])
    prefix='topaz_in' if topaz else 'free'+job['resolution']
    eye_paths=[]
    for i,name in enumerate(('left','right')):
        p=paths['work']/f'{prefix}_{name}.mkv'
        render_stereo_eye(c,info,script,i,p,paths['work'],n,start,count,topaz,False,encoder_backend(c,job),size)
        eye_paths.append(p)
    stereo_qc(c,eye_paths[0],eye_paths[1],count or n)
    if not topaz and job.get('recipe',{}).get('staged'):
        import stages
        return stages.run(c,src,info,paths,job,eye_paths)
    if not topaz and job.get('recipe',{}).get('retain'):
        files=restoration.store(src,paths,job,eye_paths)
        return restoration.finish_eyes(c,src,info,paths,job,files)
    if topaz:
        topaz_settings_template(paths['work'])
        targets=[paths['work']/f'topaz_out_{name}.mkv' for name in ('left','right')]
        job['topaz_input']=[str(p) for p in eye_paths]
        job['topaz_expected']=[str(p) for p in targets]
        size='x'.join(map(str,SIZES['1080p' if job.get('recipe',{}).get('two_pass') else job['resolution']])) if job.get('recipe') else '3840x2160'
        note=('In Topaz GUI import BOTH input eye MKVs and use IDENTICAL settings, preserve frame rate and geometry.\n'
              f'Export {size} FFV1 at original FPS to:\n{targets[0]}\n{targets[1]}\n'
              'Then run resume. Eye order/depth must be visually reviewed.\n')
        (paths['work']/'TOPAZ_HANDOFF.txt').write_text(note,encoding='utf-8')
        set_status(job,paths,'await_topaz',note)
    else:
        paths['output'].mkdir(parents=True,exist_ok=True)
        results=[]
        for name,p in zip(('left','right'),eye_paths):
            label='SDR_'+job['resolution'].upper()
            out=paths['output']/f'{src.stem}__{label}_{name}_eye_NO_3D_CONTAINER{"__SAMPLE" if job["sample"] else ""}__{job["id"].rsplit("-",1)[-1]}.mkv'
            if out.exists():raise PipelineError(f'Output exists: {out}')
            ssd.publish(p,out) if ssd.get(job['id']) else shutil.move(str(p),str(out))
            results.append(check_output(c,src,out,width=size[0],height=size[1],fps=Fraction(info['fps'])))
        # Archived eye pair is NOT a standard HDMI 3D playback file.
        job['outputs']=results
        maybe_companion_mvc(c,src,info,paths,job)
        job['warning']='Separate eye videos. Select Create 3D MKV for a side-by-side file. Keep the original for MVC playback.'

        finish(job,paths,c)

def maybe_companion_mvc(c:dict,src:Path,info:dict,paths:dict,job:dict):
    """Provide a normal, original-resolution MVC 3D playback MKV if Greek needs adding.

    Do not claim 4K eye-pair files are frame-packed. Avoid copying 31 GB just for samples.
    """
    if job['sample']:
        return
    if job.get('greek',{}).get('status') == 'external':
        greek=Path(job['greek']['path'])
        suffix=job.get('subtitle_ticket',{}).get('token',job['id'])
        out=paths['output']/f'{src.stem}__Original-MVC-with-Greek-{suffix}.mkv'
        if out.exists():
            checked=check_output(c,src,out,expect_audio=info['audio_tracks'],
                                 expect_subs=info['subtitle_tracks']+1,
                                 duration=info['duration'] if info['duration']>0 else None)
            if 'V_MPEG4/ISO/MVC' not in [mkv_codec_id(t) for t in identify(c,out).get('tracks',[])]:
                raise PipelineError(f'Existing companion has no MVC track: {out}')
            job['outputs'].append(checked)
            return
        temp=paths['work']/'companion_3d.PART.mkv'
        if temp.exists():
            raise PipelineError(f'Partial companion already exists: {temp}')
        mux_final(c,src,None,greek,temp,paths['logs'])
        result=check_output(c,src,temp,expect_audio=info['audio_tracks'],
                            expect_subs=info['subtitle_tracks']+1,
                            duration=info['duration'] if info['duration']>0 else None)
        if 'V_MPEG4/ISO/MVC' not in [mkv_codec_id(t) for t in identify(c,temp).get('tracks',[])]:
            raise PipelineError('Companion remux lost MVC stereoscopic track')
        ssd.publish(temp,out);result['path']=str(out)
        job['outputs'].append(result)
    else:
        job['outputs'].append({'path':str(src),'note':'Original MVC playback file; preserved unchanged'})

def maybe_greek(c:dict,src:Path,info:dict,paths:dict,job:dict)->bool:
    if info['greek_subtitles_in_source']:
        job['greek']={'status':'present_in_source'}
        return True
    if job.get('subtitle_ticket'):
        import subtitle_manager as sm
        greek=sm.staged(job['subtitle_ticket'])
    else:greek=existing_greek(src)
    if greek:
        job['greek']={'status':'external','path':str(greek),'cues':validate_srt(greek)}
        return True
    if job['skip_greek']:
        job['greek']={'status':'skipped_by_user'}
        return True
    note='Open Subtitles to extract English and upload a Greek SRT.' if job.get('subtitle_manager') else prepare_english(c,info,src,paths)
    if not job.get('subtitle_manager'):note+=f'\nTranslate English SRT here to Modern Greek; place UTF-8 file at {paths["subdir"]/"greek.srt"}; then resume.'
    job['greek']={'status':'awaiting_translation','instruction':note}
    set_status(job,paths,'await_greek',note)
    return False

def continue_job(c:dict,job:dict):
    src,paths,info=job_context(c,job)
    with ssd.session(src,job,paths,SIZES.get(job['resolution'],(info.get('width'),info.get('height')))):
        return _continue_job(c,job)

def _continue_job(c:dict,job:dict):
    src,paths,info=job_context(c,job)
    if job['status']=='packaging':
        finish(job,paths,c);return
    if job['status']=='completed':
        tell(f'[COMPLETE] Manifest under {paths["output"]}');return
    c=dict(c,_greek_default=job.get('subtitle_ticket',{}).get('default',False))
    if not maybe_greek(c,src,info,paths,job):return
    save_job(job,paths)
    greek=Path(job['greek']['path']) if job['greek']['status']=='external' else None
    if job.get('recipe'):
        return restoration.process(c,src,info,paths,job,greek)
    if job['status']=='await_topaz':
        settings=paths['work']/'topaz_settings.json'
        if settings.is_file():job['topaz_settings']=read_json(settings)
        outs=[Path(p) for p in job.get('topaz_expected',[])]
        if not outs or any(not p.is_file() for p in outs):
            tell('[PAUSED] Topaz outputs still missing. See TOPAZ_HANDOFF.txt:')
            tell('\n'.join(str(p) for p in outs))
            return
        if info['mvc_detected']:
            if len(outs)!=2:raise PipelineError('Stereo Topaz handoff needs TWO eye exports')
            for p in outs:
                check_output(c,src,p,width=3840,height=2160,fps=Fraction(info['fps']),
                   duration=job['sample'] if job['sample'] else info['duration'])
            stereo_qc(c,outs[0],outs[1],0)
            paths['output'].mkdir(parents=True,exist_ok=True)
            final=[]
            for eye,p in zip(('left','right'),outs):
                out=paths['output']/f'{src.stem}__Topaz_4K_{eye}_eye_NO_3D_CONTAINER{"__SAMPLE" if job["sample"] else ""}__{job["id"].rsplit("-",1)[-1]}.mkv'
                if out.exists():raise PipelineError(f'Output exists: {out}')
                temp=paths['work']/f'encoded_{eye}.mkv'
                encode_external(c,p,temp,paths['logs'],encoder_backend(c,job))
                result=check_output(c,src,temp,width=3840,height=2160,fps=Fraction(info['fps']))
                ssd.publish(temp,out);result['path']=str(out);final.append(result)
            job['outputs']=final
            maybe_companion_mvc(c,src,info,paths,job)
            job['warning']='This is an archival eye pair, NOT a playable 4K frame-packed 3D MKV. Use original MVC for Titan playback.'
            finish(job,paths,c)
            return
        out=outs[0]
        check_output(c,src,out,width=3840,height=2160,fps=Fraction(info['fps']),
                     duration=job['sample'] if job['sample'] else info['duration'])
        encoded=paths['work']/'topaz_encoded.mkv'
        if not encoded.exists():encode_external(c,out,encoded,paths['logs'],encoder_backend(c,job))
        video_and_mux(c,info,src,paths,job,encoded,greek)
        return
    if info['mvc_detected']:
        if job['mode']=='passthrough':
            video_and_mux(c,info,src,paths,job,None,greek)
        else:
            stereo_process(c,src,info,paths,job,job['mode']=='topaz')
        return
    if info['hdr_detected'] or info['dolby_vision_detected']:
        if job['mode']!='passthrough':
            raise PipelineError('HDR/DV source protected from unsupported AI conversion. Use --mode passthrough to preserve HDR10/DV metadata; enhancement not implemented.')
        video_and_mux(c,info,src,paths,job,None,greek)
        return
    if job.get('hdr_experiment'):
        return paired_2d(c,info,src,paths,job,greek)
    if job['mode']=='passthrough' or (job['mode']=='free' and not job['sample'] and info['kind']=='sdr_2d' and job['resolution']=='native' and job['cadence'] in ('auto','progressive')):
        if job['mode']=='free':tell('[QUALITY] No-op: native-resolution SDR Blu-ray has no verified benefit from transcoding. Let madVR scale it during playback, or explicitly request --resolution 4k.')
        video_and_mux(c,info,src,paths,job,None,greek)
    elif job['mode']=='topaz':
        prepare_topaz_2d(c,info,src,paths,job)
    elif job['mode']=='free':
        encoded=paths['work']/'free_encoded.mkv'
        if not encoded.exists():
            part=encoded.with_suffix('.part.mkv')
            control.partial(part)
            encode_sdr(c,info,src,part,job['cadence'],job['resolution'],
                       job['sample'],job['sample_at'],paths['logs'],encoder_backend(c,job))
            width,height=SIZES.get(job['resolution'],(info['width'],info['height']))
            check_output(c,src,part,width=width,height=height,duration=job['sample'] or info['duration'] or None)
            part.replace(encoded)
        video_and_mux(c,info,src,paths,job,encoded,greek)

def encode_external(c:dict, inp:Path, out:Path, log:Path, backend:str='x265'):
    if backend=='nvenc':nvenc_preflight(c)
    args=[tool(c,'ffmpeg'),'-hide_banner','-nostdin','-y','-loglevel','warning','-i',str(inp),
          '-map','0:v:0','-an','-sn',*hevc_encode_args(c,backend),
          '-f','matroska',str(out)]
    control.partial(out)
    run_cmd(args,log)

def stereo_check(c:dict, src:Path):
    """Verify old combined .mvc really has both eyes, without an HDR/4K encode."""
    info=inspect(c,src)
    if not info['mvc_detected']:
        raise PipelineError('The source has no MVC stereoscopic video track.')
    paths=job_paths(src,'stereo-check',5,c,'native','auto',300)
    paths['work'].mkdir(parents=True,exist_ok=True)
    fps=float(Fraction(info['fps']))
    script,dims=stereo_verified_script(c,src,info,paths['work'],paths['logs'],round(300*fps))
    tell('[PASS] Genuine two-view samples verified. No 4K video has been encoded.')
    tell(f'[PASS] Decoder reports two {dims[0]}x{dims[1]} streams, {dims[2]} frames each at {info["fps"]}.')
    tell(f'[SCRIPT] {script}')

def doctor(c:dict):
    tell('=== Cinema Mastering Pipeline v1.1 — GPU-first tool readiness ===')
    critical=['ffmpeg','ffprobe','mkvmerge','mkvextract']
    stereo=['tsmuxer','vspipe','mvc_plugin']
    for name in critical+stereo:
        p=tool(c,name,False)
        tell(f'[{"OK" if p else "MISSING"}] {name}: {p or c["tools"].get(name)}')
    for name,flags in [('ffmpeg',['-version']),('mkvmerge',['--version'])]:
        p=tool(c,name,False)
        if p:
            try:tell(run_cmd([p,*flags],capture=True).splitlines()[0])
            except Exception as e:tell(f'[ERROR] {name}: {e}')
    tell('For actual MVC test run: python cinema.py run --source "K:\\Movies\\Puss in Boots 3D" --mode free --sample 10 --skip-greek')

def print_inspect(info:dict):
    out={k:v for k,v in info.items() if k not in ('ffprobe','mkv_tracks')}
    tell(json.dumps(out,indent=2,ensure_ascii=False))
    tell('[POLICY] HDR/DV: preserve original bitstream; no AI processing for existing HDR/DV sources.')
    tell('[POLICY] MPC-BE/madVR settings are user-configured; the pipeline records playback recommendations, not renderer settings.')

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--config',type=Path,default=HERE/'config.json')
    cmds=ap.add_subparsers(dest='cmd',required=True)
    cmds.add_parser('doctor')
    ins=cmds.add_parser('inspect');ins.add_argument('--source',required=True)
    ck=cmds.add_parser('stereo-check',help='Validate existing MVC .mvc output without 4K/HDR encoding');ck.add_argument('--source',required=True)
    run=cmds.add_parser('run')
    run.add_argument('--source',required=True)
    run.add_argument('--recipe')
    run.add_argument('--hdr-only',action='store_true')
    run.add_argument('--mode',choices=['passthrough','free','topaz'],default='passthrough')
    run.add_argument('--resolution',choices=['native','4k','8k'],default='4k')
    run.add_argument('--cadence',choices=['auto','progressive','ivtc','deinterlace'],default='auto')
    run.add_argument('--sample',type=float,default=0,help='Sample seconds. Combined 3D clips include sound.')
    run.add_argument('--sample-at',type=float,default=0)
    run.add_argument('--skip-greek',action='store_true',help='Opt out of Greek-subtitle translation checkpoint')
    run.add_argument('--audio-edition')
    run.add_argument('--subtitle-manager',action='store_true')
    run.add_argument('--revision',default='',help='Explicit unique revision for non-destructive repeat jobs (dashboard-generated)')
    run.add_argument('--encoder',choices=['nvenc','x265'],default=None,help='GPU HEVC Main10 (nvenc, default) or CPU x265 (optional archival encode)')
    run.add_argument('--hdr-profile',choices=list(HDR_PEAKS),default='conservative')
    run.add_argument('--hdr-experiment',action='store_true',help='Experimental SDR to HDR10/PQ inverse tone mapping for 2D SDR or MVC')
    run.add_argument('--allow-full-hdr-experiment',action='store_true',help='Explicit permission to process the entire film in experimental HDR, not just a sample')
    rs=cmds.add_parser('resume');rs.add_argument('--source',required=True);rs.add_argument('--job-id');rs.add_argument('--subtitle-ticket')
    st=cmds.add_parser('status');st.add_argument('--source',required=True);st.add_argument('--job-id')
    qu=cmds.add_parser('queue');qu.add_argument('--library',default=None);qu.add_argument('--mode',choices=['passthrough','free','topaz'],default='passthrough');qu.add_argument('--execute',action='store_true');qu.add_argument('--skip-greek',action='store_true')
    a=ap.parse_args()
    c=config(a.config)
    if a.cmd=='doctor':doctor(c);return
    if a.cmd=='queue':
        root=Path(a.library or c['library_root'])
        files=sorted((p for p in root.rglob('*.mkv') if not any(x.startswith('_') for x in p.relative_to(root).parts[:-1]) and not p.name.startswith('_')))
        tell(f'[QUEUE] {len(files)} MKV sources under {root}')
        for f in files:
            tell('  '+str(f))
            if a.execute:
                args=argparse.Namespace(source=str(f),mode=a.mode,resolution='native',cadence='auto',sample=0.0,sample_at=300.0,skip_greek=a.skip_greek,hdr_experiment=False,allow_full_hdr_experiment=False,encoder=None)
                state=start(c,args)
                if state.get('status') not in ('completed',):
                    tell(f'[QUEUE HALTED] {state["status"]} — resolve manual checkpoint before next title.');break
        return
    src=resolve_source(a.source)
    if a.cmd=='inspect':print_inspect(inspect(c,src));return
    if a.cmd=='stereo-check':stereo_check(c,src);return
    if a.cmd=='run':
        state=start(c,a)
        tell(f'[JOB] {state["status"]}')
        return
    job=find_existing_job(src,c,a.job_id)
    if a.cmd=='status':
        for k in ('id','mode','encoder','status','topaz_input','topaz_expected','greek','outputs','warning'):
            if k in job:tell(f'{k}: {json.dumps(job[k],indent=2,ensure_ascii=False)}')
        return
    if a.cmd=='resume':
        if a.subtitle_ticket:
            if job['status']!='await_greek' or job.get('sample'):raise PipelineError('Subtitle job is no longer waiting.')
            job['subtitle_ticket']=json.loads(a.subtitle_ticket)
        continue_job(c,job)

def start(c:dict,a)->dict:
    src=resolve_source(a.source)
    recipe=restoration.validate(json.loads(a.recipe)) if getattr(a,'recipe',None) else None
    if recipe and not getattr(a,'revision',''):
        import uuid
        a.revision='master-'+uuid.uuid4().hex[:12]
    if a.sample<0 or a.sample_at<0: raise PipelineError('Sample durations cannot be negative')
    if a.sample and a.mode=='passthrough':raise PipelineError('Use free mode for a sample.')
    if a.hdr_experiment and a.mode not in ('free','topaz'):
        raise PipelineError('--hdr-experiment requires --mode free. Topaz and HDR conversion are independent stages.')
    if a.hdr_experiment and not a.sample and not a.allow_full_hdr_experiment:
        raise PipelineError('Use --sample 10 first. For a FULL HDR experiment pass --allow-full-hdr-experiment explicitly.')
    info=inspect(c,src)
    if a.sample and info.get('duration') and (a.sample>=info['duration'] or a.sample_at+a.sample>info['duration']):
        raise PipelineError('Sample must fit inside the movie and be shorter than its duration.')
    if not recipe and a.mode=='topaz' and a.hdr_experiment and not info['mvc_detected']:
        raise PipelineError('Post-Topaz stereo HDR requires MVC. For paired 2D use Free processing.')
    profile=getattr(a,'hdr_profile','conservative')
    if a.hdr_experiment and not info['mvc_detected']:
        a.revision=(getattr(a,'revision','') or '')+'-pq-'+profile+('-only' if getattr(a,'hdr_only',False) else '')
    if a.hdr_experiment and (info['hdr_detected'] or info.get('dolby_vision_detected')):
        raise PipelineError('HDR experiment only applies to SDR originals, never existing HDR/Dolby Vision.')
    if not recipe and a.mode=='topaz' and a.resolution=='8k':raise PipelineError('Use Free processing for 8K. Topaz-first processing requires 4K.')
    inferred_resolution='native' if a.mode=='passthrough' else ('4k' if a.mode=='topaz' or (info['mvc_detected'] and a.resolution=='native') else a.resolution)
    if recipe:
        if a.mode=='passthrough' or (a.mode=='topaz' and a.resolution=='native'):raise ValueError('Select a render size for Topaz.')
        if info.get('hdr_detected') or info.get('dolby_vision_detected'):raise ValueError('HDR/DV sources require passthrough.')
        inferred_resolution=a.resolution if a.resolution!='native' or not info['mvc_detected'] else '4k'
    backend=(getattr(a,'encoder',None) or encoder_backend(c)) if a.mode!='passthrough' else 'x265'
    paths=job_paths(src,a.mode,a.sample,c,inferred_resolution,a.cadence,a.sample_at,a.hdr_experiment,backend,getattr(a,'revision',''))
    archived=paths['output']/(paths['work'].name + '.manifest.json')
    if archived.exists():
        previous=read_json(archived)
        if previous.get('source_analysis',{}).get('source')==file_descriptor(src) and previous.get('status')=='completed':
            tell(f'[SKIP] Completed and archived: {archived}')
            return previous
    if paths['job'].exists():
        previous=read_json(paths['job'])
        if previous.get('source_analysis',{}).get('source',{}).get('path')==str(src.resolve()):
            if previous.get('status')=='completed':
                tell(f'[SKIP] Already completed: {paths["job"]}');return previous
            raise PipelineError(f'Job already exists at {paths["job"]}. Use resume, not run, to continue.')
    if a.mode!='passthrough' and info['hdr_detected'] and not info['mvc_detected']:
        raise PipelineError('HDR/Dolby Vision content: only --mode passthrough is safe in this version. Original is kept for madVR/HDR10 or DV renderer.')
    paths['output'].mkdir(parents=True,exist_ok=True)
    job={'subtitle_manager':getattr(a,'subtitle_manager',False),'hdr_profile':profile,'version':'1.1','id':paths['work'].name,'created_utc':now(),'source_analysis':info,
         'mode':a.mode,'resolution':inferred_resolution,'cadence':a.cadence,'sample':a.sample,
         'sample_at':a.sample_at,'skip_greek':a.skip_greek,'hdr_experiment':a.hdr_experiment,
         'encoder':backend,'revision':getattr(a,'revision',''),'status':'new',
         'playback':{
             'default_player':'MPC-BE',
             'renderer':('stereo-3D-compatible-path (verify, not guaranteed madVR)' if info['mvc_detected'] else
                         'DV-aware renderer OR madVR HDR10 base comparison' if info['dolby_vision_detected'] else 'madVR'),
             'hdr_policy':'preserve original HDR/DV; no pixel changes',
             'audio':'pass through original bitstreams when remuxing; configure LAV bitstream in MPC-BE',
         }}
    if recipe:job['recipe']=recipe
    elif getattr(a,'hdr_only',False) and a.hdr_experiment and not info['mvc_detected']:job['hdr_only']=True
    if info['mvc_detected'] and a.mode!='passthrough':
        job['sdr_eyes']=not (recipe and recipe.get('staged') and a.hdr_experiment)
        if getattr(a,'audio_edition',None):
            selected=Path(a.audio_edition)
            if selected.resolve().parent!=paths['output'].resolve() or not selected.is_file():raise PipelineError('Invalid audio edition.')
            job['audio_edition']=file_descriptor(selected)
    with ssd.session(src,job,paths,SIZES.get(job['resolution'],(info.get('width'),info.get('height'))),new=True):
        paths['work'].mkdir(parents=True,exist_ok=True)
        save_job(job,paths)
        _continue_job(c,job)
    return job

if __name__=='__main__':
    try:main()
    except KeyboardInterrupt:
        print('[INTERRUPTED] Original source untouched. Job files retained for diagnosis.', file=sys.stderr)
        sys.exit(130)
    except (PipelineError, FileNotFoundError, PermissionError, ValueError) as e:
        print(f'[ERROR] {e}',file=sys.stderr)
        sys.exit(1)
