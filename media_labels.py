"""Source stream descriptions. Never infer object audio from a channel count."""
import json,re,subprocess
import cinema as cm

NAMES={'truehd':'TrueHD','eac3':'Dolby Digital Plus','ac3':'Dolby Digital','dts':'DTS','aac':'AAC','flac':'FLAC','opus':'Opus','mp3':'MP3','mlp':'MLP'}

def audio(pj,extra=()):
    result=[]
    for i,st in enumerate(s for s in pj['streams'] if s.get('codec_type')=='audio'):
        code=st.get('codec_name','')
        name='PCM' if code.startswith('pcm') else NAMES.get(code,code.upper() or 'Audio')
        mi=next((m for m in extra if m.get('@type')=='Audio' and str(m.get('StreamOrder'))==str(st.get('index'))),{})
        profile=' '.join(str(v) for v in [st.get('profile',''),st.get('codec_long_name',''),*[mi.get(k,'') for k in ('Format_Profile','Format_AdditionalFeatures','Format_Commercial_IfAny','CommercialName','Format_Commercial')]]).lower()
        tags=st.get('tags',{});title=tags.get('title','')
        if code=='dts':
            if 'dts:x' in profile or 'xll x' in profile:name='DTS:X'
            elif 'master audio' in profile or 'dts-hd ma' in profile or 'xll' in profile:name='DTS-HD MA'
            elif 'dts-hd hra' in profile or 'high resolution' in profile:name='DTS-HD HRA'
            elif 'dts-es' in profile:name='DTS-ES'
            elif 'dts:x' in title.lower():name='DTS:X (title)'
        if code in ('truehd','eac3'):
            if 'atmos' in profile or re.search(r'\bjoc\b',profile):
                name+=' · Atmos'
            elif 'atmos' in title.lower():name+=' · Atmos (title)'
        layout=st.get('channel_layout','')
        match=re.match(r'(\d+\.\d+(?:\.\d+)?)',layout)
        channels=match[1] if match else {'stereo':'2.0','mono':'1.0','quad':'4.0','hexagonal':'6.0','octagonal':'8.0'}.get(layout)
        if not channels:channels={1:'1.0',2:'2.0'}.get(st.get('channels'),str(st.get('channels','?'))+' ch')
        result.append(dict(number=i,index=st.get('index'),codec=code,format=name,layout=channels,
             label=name+' '+channels,language=tags.get('language','und'),title=title,default=bool(st.get('disposition',{}).get('default'))))
    return result

def supplement(c,src):
    path=cm.tool(c,'mediainfo',False)
    if path:
        try:
            r=subprocess.run([path,'--Output=JSON',str(src)],capture_output=True,timeout=40)
            return json.loads(r.stdout.decode('utf-8-sig'))['media']['track']
        except (OSError,ValueError,KeyError,subprocess.TimeoutExpired):pass
    return []

def stereo(c,src,pj,extra):
    v=cm.video_track(pj)
    if any(s.get('codec_name') in ('mvc','h264_mvc') for s in pj['streams']):return 'MVC 3D'
    for m in extra:
        if m.get('@type')=='Video' and ('multiview' in str(m.get('Format_Profile','')).lower() or str(m.get('MultiView_Count'))=='2' and m.get('Format')=='AVC'):return 'MVC 3D'
    mode=v.get('tags',{}).get('stereo_mode','').lower()
    if mode in ('left_right','right_left'):return 'SBS 3D'
    if mode in ('top_bottom','bottom_top'):return 'Top/bottom 3D'
    if src.suffix.lower()=='.mkv' and v.get('codec_name')=='h264':
        if cm.tool(c,'mkvmerge',False) and any(cm.mkv_codec_id(t)=='V_MPEG4/ISO/MVC' for t in cm.identify(c,src).get('tracks',[])):return 'MVC 3D'
        if v.get('width')==1920 and v.get('height')==1080 and cm.tool(c,'tsmuxer',False):
            try:
                if any(t.get('codec')=='V_MPEG4/ISO/MVC' for t in cm.stereo_tracks(c,src)):return 'MVC 3D'
            except (OSError,cm.PipelineError,subprocess.TimeoutExpired):pass
    if mode and mode not in ('mono','2d'):return '3D'
    if any(s.get('side_data_type')=='Stereo 3D' and s.get('type','').lower() not in ('','2d') for s in v.get('side_data_list',[])):return '3D'
    if re.search(r'(?i)(?:^|[\W_])(3d|mvc|hsbs|sbs|htab)(?:$|[\W_])',src.stem):return '3D (filename)'
    return ''
