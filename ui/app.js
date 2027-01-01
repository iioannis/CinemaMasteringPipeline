(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const fmt = n => Number(n||0).toLocaleString('en-GB');
  const duration = n => {
    if (!Number.isFinite(Number(n)) || n==null || n<0) return 'ETA unavailable';
    n = Math.round(n); const h=Math.floor(n/3600),m=Math.floor(n%3600/60);
    return (h ? `${h}h ` : '')+`${m}m remaining (estimate)`;
  };
  let movies=[], state=null, selected=new Set(), chosenId=null, chosenJob=null;
  let activePage='overview', detail=null, settings=null, detailLoading=false, uiBusy=false, logVisible=true, lastConsole='';
  let lastChangedTime=0;
  const palettes={reusable:['↻','reusable'],done:['✓','done'],active:['◉','active'],waiting:['⌛','waiting'],skipped:['—','skipped'],failed:['!','failed'],pending:['○','pending']};
  const statusLabel=s=>({cancelled:'Cancelled',packaging:'Creating 3D MKV + audio',completed:'Complete',await_topaz:'Awaiting Topaz',await_greek:'Awaiting Greek',running:'Running',pending:'Queued',waiting:'Action needed',failed:'Failed',interrupted:'Interrupted',new:'Not completed'})[s]||s||'Not run';
  const projectFor=id=>state?.projects?.find(p=>p.members.includes(id));
  const cancelButton=t=>singleCancel(t)+(['running','pending','waiting','interrupted'].includes(t.status)?'<button class="btn btn-subtle" data-workflow="'+esc(t.id)+'">Cancel workflow</button>':'');
  async function stopWork(action,id){
    if(['cancel_workflow','cancel_all'].includes(action)&&!window.confirm(action==='cancel_all'?'Stop all jobs and tools and pause the queue?':'Stop all unfinished jobs for this project or movie and pause the queue?'))return;
    try{await api('/api/queue',{action,id});await refresh()}catch(e){notice(e.message,'error')}
  }
  $('cancelAll').onclick=()=>stopWork('cancel_all');
  $('cancelScan').onclick=()=>stopWork('cancel_scan');
  document.addEventListener('click',e=>{
    if(e.target.dataset.workflow)stopWork('cancel_workflow',e.target.dataset.workflow);
    if(e.target.dataset.op)stopWork('cancel_operation',e.target.dataset.op);
  });
  $('saveProject').onclick=async()=>{
    let ids=[...selected];if(!ids.length)return;
    const first=lookup(ids[0]),old=ids.map(projectFor).find(Boolean);
    const clean=m=>m.title.toLowerCase().replace(/[._-]/g,' ').replace(/\b(uhd|4k|3d|2d|blu ?ray|1080p|2160p|hdr10|atmos|hevc|dtsx)\b/g,'').replace(/\s+/g,' ').trim();
    if(ids.length===1&&!old&&clean(first))ids=movies.filter(m=>clean(m)===clean(first)&&!projectFor(m.id)).map(m=>m.id);
    const name=window.prompt((old?'Replace membership of '+old.name:'Create project')+' with these sources?\n'+ids.map(id=>lookup(id).folder+' / '+lookup(id).title).join('\n')+'\nProject name',old?.name||first.title);
    if(!name)return;
    try{await api('/api/projects',{name,id:old?.id,members:ids});await refresh();notice('Saved '+name+'. Open the edition planner on the picture source.')}catch(e){notice(e.message,'error')}
  };
  const singleCancel=t=>t.status==='running'?`<button class="btn btn-outline cancel-task" data-canceljob="${esc(t.id)}" ${t.cancel_requested?'disabled':''}>${t.cancel_requested?'Cancelling…':'Cancel job'}</button>`:'';
  const statePill=(s)=>{
    const cl=({cancelled:'dim',completed:'green',await_topaz:'amber',await_greek:'amber',running:'green',waiting:'amber',failed:'red',interrupted:'red',pending:''})[s]||'';
    return `<span class="pill ${cl}">${esc(statusLabel(s))}</span>`;
  };
  async function api(url, data) {
    const init = data === undefined ? {} : {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)};
    init.headers={...init.headers,'X-Cinema':credential};
    const response=await fetch(url,init);
    if(response.status===403&&credential){credential='';location.replace('/watch')}
    let payload={};try{payload=await response.json();}catch(e){throw new Error('Invalid server response');}
    if(!response.ok){const err=new Error(payload.error||`HTTP ${response.status}`);err.status=response.status;err.conflicts=payload.conflicts;throw err;}
    return payload;
  }
  function notice(msg,kind='info'){
    const el=$('notice');el.hidden=false;el.className='notice'+(kind==='info'?'':' '+kind);
    el.textContent=msg;lastChangedTime=Date.now();
  }
  function pageTo(which){
    activePage=which;
    document.querySelectorAll('.page').forEach(x=>x.classList.toggle('active',x.id==='page-'+which));
    document.querySelectorAll('.nav-item').forEach(x=>x.classList.toggle('active',x.dataset.page===which));
    const labels={overview:['CONTROL CENTRE','Mastering overview'],library:['COLLECTION','Movie library'],queue:['JOB ORCHESTRATION','Processing queue'],settings:['PREFERENCES','Configuration']};
    $('pageEyebrow').textContent=labels[which][0];$('pageHeading').textContent=labels[which][1];
    if(which==='settings') loadSettings().catch(e=>notice(e.message,'error'));
    if(which==='library') {renderLibrary();renderDetail();}
    if(which==='queue')renderQueue();
  }
  const selecting=()=>!!window.getSelection()?.toString().length;
  let dragging=false,clickTimer;
  document.addEventListener('pointerdown',()=>dragging=true);
  for(const name of ['pointerup','pointercancel','blur'])window.addEventListener(name,()=>dragging=false);
  const pill=(t,cl='',tip='')=>`<span class="pill ${cl}" data-tip="${esc(tip||t)}">${esc(t)}</span>`;
  function sourceTags(m){
    const meta=m.meta||{},out=[];
    if(meta.width)out.push(pill(meta.height>=4320?'8K':meta.width>=3840?'UHD':meta.width>1024?'HD':'SD','violet'));
    const mvc=m.jobs.some(j=>j.mvc_detected);
    if(m.source_3d)out.push(pill(mvc?'MVC 3D':meta.stereo||'3D','aqua'));
    if(m.is_dv)out.push(pill('Dolby Vision','amber'));
    if(m.source_hdr)out.push(pill(meta.colour_transfer==='arib-std-b67'?'HLG':'HDR','amber'));
    return out.join('');
  }
  const trackName=t=>`#${t.number+1} · ${t.language.toUpperCase()} · ${t.label}${t.title?' · '+t.title:''}${t.default?' · Default':''}`;
  function audioTags(m){
    const tracks=m.meta?.audio||[];
    return [...new Set(tracks.map(t=>t.label))].map(l=>pill(l,'sound',tracks.filter(t=>t.label===l).map(trackName).join(' / '))).join('')||'—';
  }
  const lang=c=>({el:'Greek',ell:'Greek',gre:'Greek',en:'English',eng:'English',und:'Unknown',fra:'French',fre:'French',spa:'Spanish',deu:'German',ger:'German',ita:'Italian',por:'Portuguese',jpn:'Japanese'})[c]||c.toUpperCase();
  const greekOutput=m=>m.outputs.some(o=>o.verified&&o.embedded_greek);
  function subTags(m){
    const tracks=m.meta?.subs;
    let labels=[];
    if(tracks){
      const codes=[...new Set(tracks.map(t=>t.code))].sort((a,b)=>Number(b==='el')-Number(a==='el'));
      for(const code of codes){
        const list=tracks.filter(t=>t.code===code);
        labels.push(pill(lang(code)+(list.every(t=>t.forced)?' · forced only':''),code==='el'?'green':'',list.map(t=>[t.title,t.codec,t.forced?'Forced':''].filter(Boolean).join(' · ')).join(' / ')));
      }
    }
    if(greekOutput(m))labels.push(pill('Greek · output','sound',m.outputs.filter(o=>o.embedded_greek).map(o=>o.name).join(' / ')));
    return labels.join('')||(tracks?'None':'—');
  }
  $('test3d').onclick=()=>$('labDialog').showModal();
  $('displayLab').onclick=async()=>{
    try{await api('/api/display-lab',{});$('labStatus').textContent='Display lab opened on the Windows PC.';}
    catch(e){$('labStatus').textContent=e.message;}
  };
  $('makeTest').onclick=async()=>{
    $('makeTest').disabled=true;
    $('labStatus').textContent='Generating a stereo test with x265. Please wait…';
    try{const r=await api('/api/diagnostic',{rate:$('labRate').value,form:$('labForm').value,swap:$('labSwap').checked});$('labStatus').textContent='Open '+r.path;}
    catch(e){$('labStatus').textContent=e.message;}
    finally{$('makeTest').disabled=false;}
  };
  let sbsJob,audioIds=[];
  function sbsSize(){
    const w=sbsJob.width>4096&&/^(seq|full)/.test($('sbsForm').value)?3840:sbsJob.width,h=Math.round(w*9/16),full=$('sbsForm').value.startsWith('full'),tb=$('sbsForm').value.endsWith('_tb');
    const seq=$('sbsForm').value.startsWith('seq');
    $('motionRow').hidden=!seq||sbsJob.staged;
    $('topazHelp').textContent=seq&&$('motion').value==='topaz'?'Export both eyes separately in Topaz at '+({seq47952:'23.976',seq48:'24',seq5994:'29.97',seq60:'30'})[$('sbsForm').value]+' fps. Preserve duration and size. Replace each eye filename ending .mkv with .'+$('sbsForm').value+'.topaz.mkv in the same folder.':'';
    if(!seq)$('motion').value='repeat';
    const form=$('sbsForm').value;
    if(form.startsWith('fp')){
      $('sbsSize').textContent=(form==='fp1080'?'1920 × 2205 · 45 blank rows · 4:4:4':'3840 × 4410 · 90 blank rows')+' · x265 · Raster only. Requires a matching display timing. No HDMI 3D signalling.';return;
    }
    if(['titan','plain_tb'].includes(form)){
      $('sbsSize').textContent=w+' × '+h+' · square pixels · no stereo flag. Reset MPC aspect ratio to default and choose '+(tb?'Top and Bottom':'Side by Side')+' on the Titan.';return;
    }
    if(seq){$('sbsSize').textContent='Experimental · '+w+' × '+h+' per eye. Use matching HDMI refresh. Try a sample first.';return;}
    $('sbsSize').textContent=`${full&&!tb?2*w:w} × ${full&&tb?2*h:h} combined · ${full||tb?w:w/2} × ${full||!tb?h:h/2} per eye · ${sbsJob.encoder.toUpperCase()}`;
  }
  function showSbs(m,j){
    sbsJob={staged:!!j.recipe?.staged,action:'sbs',movie_ids:[m.id],job_id:j.id,width:j.eye_width||(j.resolution==='8k'?7680:3840),encoder:$('encoder').value};
    $('sbsSource').textContent=m.title+' · '+j.id+(sbsJob.width>4096?' · Full and sequential use 4K per eye.':'');
    $('sbsInfo').textContent=(j.sample?'Preview with source audio.':'Copies the original soundtrack, subtitles and chapters.')+(j.hdr_experiment&&!j.sdr_eyes?' HDR stays PQ. Use SDR eyes for the Titan in 3D.':'');
    $('sbsForm').innerHTML=opts(formats,'half');$('sbsForm').value='half';$('swapEye').checked=false;
    $('motion').value='repeat';
    if(clipKey!==m.id+'|'+j.id){
      clipKey=m.id+'|'+j.id;clipOn.checked=false;
      startField.value=j.sample?j.sample_at||0:0;lenField.value=Math.min(j.sample||300,300);
    }
    syncClip();sbsSize();$('sbsDialog').showModal();
  }
  $('motion').onchange=$('sbsForm').onchange=sbsSize;
  let clipKey;
  const clipOn=$('clipOn'),startField=$('sbsClipStart'),lenField=$('clipLen'),endField=$('clipEnd');
  function syncClip(fromEnd=false){
    $('clipBox').hidden=!clipOn.checked;
    const start=startField.valueAsNumber;
    if(fromEnd)lenField.value=endField.valueAsNumber-start;
    else endField.value=start+lenField.valueAsNumber;
    const valid=[startField,lenField,endField].every(f=>Number.isSafeInteger(f.valueAsNumber)&&f.checkValidity());
    const clock=n=>[Math.floor(n/3600),Math.floor(n/60)%60,n%60].map(x=>String(x).padStart(2,'0')).join(':');
    $('clipRead').textContent=valid?clock(start)+' – '+clock(endField.valueAsNumber):'Enter whole seconds with end after start.';
    $('queueSbs').disabled=clipOn.checked&&!valid;
    $('sbsInfo').hidden=clipOn.checked;
  }
  startField.oninput=lenField.oninput=clipOn.onchange=()=>syncClip();
  endField.oninput=()=>syncClip(true);
  $('oneMin').onclick=()=>{lenField.value=60;syncClip()};
  $('fiveMin').onclick=()=>{lenField.value=300;syncClip()};
  $('queueSbs').onclick=()=>utility($('queueSbs'),$('sbsDialog'),{...sbsJob,clip:clipOn.checked?[+startField.value,+lenField.value]:null,form:$('sbsForm').value,motion:$('motion').value==='motion',topaz_rate:$('motion').value==='topaz',swap:$('swapEye').checked});
  $('copyMovie').onclick=async()=>{
    const m=lookup(chosenId);if(!m)return;
    const text=[m.title,m.path,metadataLabels(m),...(m.meta.audio||[]).map(trackName),...m.outputs.map(o=>o.path)].join('\n');
    try{await navigator.clipboard.writeText(text);notice('Movie details copied.');}
    catch(e){window.prompt('Copy movie details',text);}
  };
  $('createSbs').onclick=()=>{const m=lookup(chosenId),j=m?.jobs.find(j=>j.id===chosenJob);if(j)showSbs(m,j);};
  function showAudio(){
    const [target,donor]=audioIds.map(lookup);
    $('audioTarget').textContent='Keep picture from '+target.path+'\nCopy audio from '+donor.path;
    $('audioTrack').innerHTML=(donor.meta.audio||[]).map(t=>`<option value="${t.number}">${esc(trackName(t))}</option>`).join('');
    $('audioDelay').value='0';$('sameCut').checked=false;
    $('queueAudio').disabled=!$('audioTrack').options.length;
  }
  $('addAudio').onclick=()=>{
    audioIds=[...selected];
    if(audioIds.length!==2||audioIds.some(id=>lookup(id)?.ext!=='.mkv'))return notice('Select the target MKV first, then the soundtrack donor MKV.','warning');
    showAudio();$('audioDialog').showModal();
  };
  $('swapAudio').onclick=()=>{audioIds.reverse();showAudio();};
  $('queueAudio').onclick=()=>{
    if(!$('sameCut').checked)return window.alert('Check the editions use the same cut first.');
    if(!$('audioDelay').reportValidity())return;
    return utility($('queueAudio'),$('audioDialog'),{action:'audio',movie_ids:audioIds,number:Number($('audioTrack').value),offset:Number($('audioDelay').value)});
  };

  function metadataLabels(m){
    const meta=m.meta||{},d=[];
    if(meta.width)d.push(`${meta.width}×${meta.height}`);
    if(m.source_3d)d.push(meta.stereo||'MVC 3D');
    if(meta.hdr_detected)d.push('HDR source');
    if(m.is_dv)d.push('Dolby Vision source');
    if(meta.audio_tracks!=null)d.push(meta.audio_tracks+' audio');
    return d.join(' · ')||'Analysing source…';
  }
  function chips(m){
    let out=[];
    if(m.is_8k)out.push(pill('8K master','violet'));
    if(m.outputs.some(o=>o.stereo))out.push(pill('3D MKV','aqua'));
    for(const l of new Set(m.outputs.filter(o=>o.added_audio).map(o=>o.added_audio)))out.push(pill('+ '+l,'sound'));
    if(m.is_4k)out.push('<span class="pill violet">4K master</span>');
    if(m.is_hdr)out.push(pill('HDR','amber'));
    if(m.is_dv)out.push('<span class="pill">Dolby Vision source</span>');
    if(m.outputs.some(o=>o.is_dv&&o.verified))out.push('<span class="pill green">DV preserved</span>');

    if(m.topaz_done)out.push('<span class="pill green">Topaz ✓</span>');
    return out.join('')||'<span class="pill dim">Original only</span>';
  }
  function lookup(id){return movies.find(m=>m.id===id);}
  function getFiltered(){
    const q=($('searchMovies').value||'').trim().toLowerCase();const f=$('filterMovies').value;
    return movies.filter(m=>{
      const af=$('ageFilter').value,cl=m.classification||{};
      if(af&&af!=='All ratings'&&!(af==='Child-friendly'?cl.friendly:af==='Supervised'?cl.supervision:af===cl.decision||af===cl.rating||cl.filters?.includes(af)))return false;
      const subs=m.meta?.subs,has=subs?.some(t=>t.code==='el');
      if(f==='greek'&&!has&&!greekOutput(m))return false;
      if(f==='nogreek'&&(!subs||has))return false;
      if(q && !(`${(subs||[]).map(t=>lang(t.code)).join(' ')} ${greekOutput(m)?'Greek':''} ${m.title} ${m.folder} ${m.path} ${m.meta?.stereo||''} ${(m.meta?.audio||[]).map(trackName).join(' ')}`.toLowerCase().includes(q)))return false;
      if(f==='unprocessed')return !m.playable;
      if(f==='processed')return m.playable;
      if(f==='3d')return m.source_3d;
      if(f==='atmos')return m.meta?.audio?.some(t=>t.label.includes('Atmos'));
      if(f==='8k')return m.is_8k;
      if(f==='4k')return m.is_4k;
      if(f==='hdr')return m.is_hdr;
      if(f==='dv')return m.is_dv;
      if(f==='no_topaz')return !m.topaz_done;
      if(f==='topaz')return m.topaz_done;
      if(f==='waiting')return m.awaiting_topaz||m.awaiting_greek;
      return true;
    });
  }
  function renderTable(list,checkboxes){
    if(!list.length)return '<p class="empty">No matching movie files. Check your library folder and filters.</p>';
    return `<table class="movie-table"><thead><tr>${checkboxes?'<th><input type="checkbox" disabled aria-hidden="true"/></th>':''}<th>Movie</th><th>Original</th><th>Audio</th><th>Subtitles</th><th>Classification</th><th>Outputs</th><th>State</th><th>Topaz</th></tr></thead><tbody>${list.map(m=>`<tr data-movie="${esc(m.id)}" class="${m.id===chosenId?'selected-row':''}">
      ${checkboxes?`<td><input data-checkmovie="${esc(m.id)}" type="checkbox" ${selected.has(m.id)?'checked':''} aria-label="Select ${esc(m.title)}"/></td>`:''}
      <td><div class="movie-name" data-tip="${esc(m.title)}">${esc(m.title)}</div><div class="movie-sub">${esc(projectFor(m.id)?.name?projectFor(m.id).name+" · ":"")}${esc(m.folder)}</div>${checkboxes&&!m.source_hdr?'<button class="btn btn-outline preview" data-quick="'+esc(m.id)+'">▶ Test 30s</button>':''}</td>
      <td><strong>${esc((m.meta&&m.meta.width)?`${m.meta.width}×${m.meta.height}`:'—')}</strong><div class="badges">${sourceTags(m)}</div></td><td><div class="badges">${audioTags(m)}</div></td><td><div class="badges">${subTags(m)}</div></td>
      <td><button class="btn btn-outline" data-classify="${esc(m.id)}">${m.classification?.count>1?m.classification.count+" editions":esc(m.classification?.rating||"Unrated")+" · "+esc(m.classification?.supervision?"Supervised":m.classification?.decision||"Review")}</button></td><td><div class="badges">${chips(m)}</div></td>
      <td>${m.awaiting_topaz?statePill('await_topaz'):m.awaiting_greek?statePill('await_greek'):m.playable?statePill('completed'):m.processed?pill('Intermediates','violet'):m.has_jobs_in_progress?statePill('new'):'<span class="muted">Not processed</span>'}</td>
      <td>${m.topaz_done?'<span class="pill green">Complete</span>':m.awaiting_topaz?'<span class="pill amber">Pending GUI</span>':'<span class="pill dim">Not done</span>'}</td>
    </tr>`).join('')}</tbody></table>`;
  }
  function renderLibrary(){
    const filtered=getFiltered();$('movieTable').innerHTML=renderTable(filtered,true);
    $('tableFoot').textContent=`${fmt(filtered.length)} of ${fmt(movies.length)} movie sources · Outputs are verified only when a completed job manifest and nonempty file both exist.`;
    $('selectionCount').textContent=`${selected.size} selected`;
    $('selectAll').checked=filtered.length>0&&filtered.every(m=>selected.has(m.id));
  }
  function renderOverview(){
    const done=movies.filter(m=>m.playable).length;
    const topaz=movies.filter(m=>m.topaz_done).length;
    const pending=movies.filter(m=>m.awaiting_topaz||m.awaiting_greek).length;
    const cards=[['MOVIE SOURCES',fmt(movies.length),'◫','Indexed movie files'],
      ['MASTERED FILMS',fmt(done),'✓','At least one validated output'],
      ['AWAITING ACTION',fmt(pending),'⌛','Greek / Topaz handoffs'],
      ['TOPAZ COMPLETED',fmt(topaz),'◇','Verified AI postprocessing']];
    $('statCards').innerHTML=cards.map(a=>`<div class="stat"><span class="symbol">${a[2]}</span><div class="stat-label">${a[0]}</div><strong>${a[1]}</strong><div class="stat-sub">${a[3]}</div></div>`).join('');
    const queue=state?.queue?.items||[];
    const active=queue.find(j=>j.status==='running');
    const ext=movies.find(m=>m.has_jobs_in_progress);
    $('activeEngineStatus').textContent=active?'PROCESSING':ext?'EXTERNAL JOB RECORD':'IDLE';
    let card='<p class="muted">No dashboard-managed processing running. You can queue movies from the library.</p>';
    if(active){const m=lookup(active.source_id);const j=m?.jobs?.[0];
      card=`<div class="overview-active-title">${esc(active.title)}</div><div class="small muted">${esc(active.action.replace('_',' '))} · ${esc(active.action==='publish'?[state.active_progress?.stage,state.active_progress?.speed].filter(Boolean).join(' · '):active.options?.encoder||'')}</div><div class="progress-head"><strong>${state?.active_progress?.overall_percent!=null?state.active_progress.overall_percent+(['edition','greek','sbs','publish'].includes(active.action)?'% of stage':'% overall'):'Working · progress not yet measurable'}</strong><span>${state?.active_progress?.eta_seconds!=null?duration(state.active_progress.eta_seconds):'ETA pending'}</span></div><div class="progress-track"><div class="progress-fill" style="width:${state?.active_progress?.overall_percent??0}%"></div></div><div style="margin-top:16px"><button class="btn btn-outline" data-monitor="${esc(active.source_id)}">Open live inspector</button> ${cancelButton(active)}</div>`;
    }else if(ext){card=`<div class="overview-active-title">${esc(ext.title)}</div><p class="small muted">Existing job record found on disk. Select it to inspect frame progress and timestamps; this dashboard will not take over the process.</p><button class="btn btn-outline" data-monitor="${esc(ext.id)}">View existing job</button>`;}
    $('activeOverview').innerHTML=card;
    const q=queue.filter(j=>['pending','running','waiting'].includes(j.status)).slice(0,6);
    $('miniQueue').innerHTML=q.length?q.map(t=>`<div class="mini-job"><div><div class="name">${esc(t.title)}</div><small>${esc(t.action.replace('_',' '))}</small></div>${statePill(t.status)}</div>`).join(''):'<p class="muted">No scheduled work.</p>';
    $('overviewMovies').innerHTML=renderTable([...movies].sort((a,b)=>a.title.localeCompare(b.title)).slice(0,7),false);
  }
  const clock=n=>[Math.floor(n/3600),Math.floor(n/60)%60,Math.floor(n)%60].map(x=>String(x).padStart(2,'0')).join(':');
  function playButton(id,o){
    if((!o.sample&&!o.playback)||!o.verified)return '';
    const eye=o.name.includes('_left_eye_')?' L':o.name.includes('_right_eye_')?' R':'';
    return `<button class="btn btn-outline preview" data-play="${esc(id)}" data-job="${esc(o.job_id)}" data-name="${esc(o.name)}">▶ ${o.playback?(o.stereo?'Play 3D ':'Play '):''}${o.is_hdr?'HDR':'SDR'}${eye}</button>${['Half SBS','Half TB'].includes(o.stereo)?`<button class="btn btn-outline" data-repair="${esc(id)}" data-job="${esc(o.job_id)}" data-name="${esc(o.name)}">16:9 copy</button>`:''}`;
  }
  function queueClips(t){
    if(t.action==='edition'&&t.status==='completed')return (lookup(t.source_id)?.outputs||[]).filter(o=>o.job_id==='edition-'+t.id).map(o=>playButton(t.source_id,o)).join('');
    if(!t.options?.sample||t.status!=='completed')return '';
    return (lookup(t.source_id)?.outputs||[]).filter(o=>o.revision?.startsWith('gui-'+t.id)).map(o=>playButton(t.source_id,o)).join('');
  }
  let logTask='',logRequest=0,logBusy=false;
  function showQueueLog(id){
    const panel=$('selectedQueueLog');
    if(id!==logTask){
      logTask=id;logRequest++;logBusy=false;
      $('queueLogLines').textContent='Waiting for output…';
      $('queueLogStatus').textContent='';
    }
    panel.hidden=!id;
    if(!id)return;
    $('queueLogTitle').textContent='TASK LOG · '+id;
    panel.scrollIntoView({block:'nearest'});
    return updateQueueLog();
  }
  async function updateQueueLog(){
    if(!logTask||logBusy)return;
    const id=logTask,request=++logRequest;
    logBusy=true;
    try{
      const d=await api('/api/queue-log?id='+encodeURIComponent(id));
      if(request!==logRequest||selecting())return;
      const view=$('queueLogLines');
      const follow=view.scrollHeight-view.scrollTop-view.clientHeight<35;
      const top=view.scrollTop;
      const html=d.lines.map(l=>'<div class="log-line '+esc(l.level)+'">'+esc(l.message)+'</div>').join('')||'Waiting for output…';
      if(view.innerHTML!==html){
        view.innerHTML=html;
        view.scrollTop=follow?view.scrollHeight:top;
      }
      $('queueLogStatus').textContent='Updated '+new Date().toLocaleTimeString();
    }catch(err){
      if(request===logRequest)$('queueLogStatus').textContent='Log unavailable · '+err.message;
    }finally{if(request===logRequest)logBusy=false}
  }
  function renderQueue(){
    const q=state?.queue||{items:[],paused:false};
    $('navQueueBadge').textContent=fmt(q.items.filter(t=>['pending','running','waiting'].includes(t.status)).length);
    $('pauseQueue').disabled=q.paused;$('resumeQueue').disabled=!q.paused||q.items.some(t=>t.cancel_requested&&t.status==='running');
    $('queueStatusBar').innerHTML=`<strong>${q.paused?'Queue paused':'Queue running'}</strong> · ${q.items.filter(t=>t.status==='pending').length} pending · ${q.items.filter(t=>t.status==='running').length} active · ${q.items.filter(t=>t.status==='failed').length} failed. <span class="muted">Pause after current lets the active job finish. Cancel job stops it and pauses the queue.</span>`;
    const rows=[...q.items].reverse();
    updateQueueLog();
    $('queueTable').innerHTML=rows.length?rows.map(t=>`<div class="queue-row"><div class="task-name"><strong>${esc(t.title)}${t.options?.sample?' · '+clock(t.options.sample_at)+' · '+t.options.sample+'s':''}</strong>${queueClips(t)}${branchProgress(t)}<small>${esc(t.message||'')}${t.started_utc?' · '+esc(t.started_utc):''}</small></div><span class="task-label">${esc(t.action.replace('_',' '))}</span>${statePill(t.status)}<div class="task-actions"><button class="btn btn-subtle" data-queuelog="${esc(t.id)}">Log</button><button class="btn btn-subtle" data-monitor="${esc(t.source_id)}">Movie</button>${cancelButton(t)}${t.status==='pending'?`<button class="btn btn-subtle" data-qremove="${esc(t.id)}">Remove</button>`:''}</div></div>`).join(''):'<p class="empty">Queue is empty. Select films in Movie Library and choose Run selected or Prepare Topaz batch.</p>';
  }
  function renderDetail(){
    if(!chosenId || !lookup(chosenId)){
      $('movieDetailEmpty').hidden=false;$('movieDetail').hidden=true;$('detailTitle').textContent='Select a movie';return;
    }
    const m=lookup(chosenId);
    $('movieDetailEmpty').hidden=true;$('movieDetail').hidden=false;
    $('detailTitle').textContent=m.title;$('detailSubtitle').textContent=m.path;
    const info=m.meta||{};
    const fields=[['SOURCE RESOLUTION',info.width?`${info.width}×${info.height}`:'Unknown'],['SOURCE CODEC',info.codec||'Pending'],
      ['FRAME RATE',info.fps||'—'],['COLOUR',info.colour_transfer||'—'],['AUDIO',info.audio_tracks==null?'—':info.audio_tracks+' tracks'],
      ['SUBTITLES',info.subtitle_tracks==null?'—':info.subtitle_tracks+' tracks']];
    $('detailMeta').innerHTML=fields.map(v=>`<div class="meta-cell"><div class="m-label">${v[0]}</div><div class="m-value" data-tip="${esc(v[1])}">${esc(v[1])}</div></div>`).join('');
    $('branchHistory').innerHTML=(state?.queue?.items||[]).filter(t=>t.action==='edition'&&t.source_id===m.id).slice(-12).map(t=>`<div class="flowline"><strong>${esc(t.options.label)}</strong> → ${statePill(t.status)} ${branchProgress(t)} ${cancelButton(t)} <button class="btn btn-subtle" data-queuelog="${esc(t.id)}">Log</button></div>`).join('');
    const choices=m.jobs;
    if(!chosenJob||!choices.some(j=>j.id===chosenJob))chosenJob=choices[0]?.id||null;
    $('jobPicker').hidden=!choices.length;
    $('jobPicker').innerHTML=choices.map(j=>`<option value="${esc(j.id)}" ${j.id===chosenJob?'selected':''}>${esc(j.mode)} · ${esc(j.id.slice(-12))} · ${esc(statusLabel(j.status))}</option>`).join('');
    const job=choices.find(j=>j.id===chosenJob);tree(m);

    $('startRestore').hidden=!!(m.source_hdr||m.is_dv);
    $('createSbs').hidden=!(job?.has_pair&&job.status==='completed');
    $('audioList').textContent=[...(info.audio||[]).map(trackName),...(info.subs||[]).map(t=>['Subtitles',lang(t.code),t.title,t.codec,t.forced?'Forced':''].filter(Boolean).join(' · '))].join('\n');
    $('resumeJobBtn').hidden=!(job&&job.kind==='pipeline'&&job.status!=='completed');
    $('finaliseTopazBtn').hidden=!(job&&job.kind==='topaz_post'&&['await_topaz','encoding','packaging'].includes(job.status));
    $('outputList').innerHTML=m.outputs.length?m.outputs.map(o=>`<div class="output-item"><div><div class="filename">${esc(o.name)}</div>${playButton(m.id,o)}<div class="subnote">${o.sample?clock(o.sample_at)+' · '+o.sample+'s · ':''}${esc(o.size_gb)} GiB · ${o.verified?'Validated output manifest':'Unverified file'}${o.video_only?' · Video only · no audio':o.audio_count?' · '+o.audio_count+' audio tracks':''}</div></div><div class="badges">${o.playback?pill('Playback MKV','green'):''}${o.stereo?pill(o.stereo,'aqua'):''}${o.added_audio?pill(o.added_audio,'sound'):''}${o.is_8k?pill('8K','violet'):''}${o.is_4k?'<span class="pill violet">4K</span>':''}${o.is_hdr?'<span class="pill amber">HDR*</span>':''}${o.is_topaz?'<span class="pill green">Topaz</span>':''}${!o.verified?'<span class="pill red">Unverified</span>':''}</div></div>`).join(''):'<p class="small muted">No verified mastered output yet.</p>';
    $('provenance').textContent=job?`Job: ${job.id}\nMode: ${job.mode}\nEncoder: ${job.encoder||'—'}\nStatus: ${job.status}\nGreek: ${job.greek_status||'—'}${job.greek_default==null?'':job.greek_default?' · default':' · selectable'}\nTopaz: ${job.topaz_completed?'Completed':job.status==='await_topaz'?'Awaiting handoff':'Not completed'}\n${job.hdr_experiment?'Experimental HDR: yes':'HDR experiment: no'}`:'No prior pipeline runs. Original video is preserved.';
    if(job?.checkpoints)$('provenance').textContent+=Object.entries(job.checkpoints).map(([name,ds])=>'\n'+name+' · '+ds.map(d=>d.path).join(' · ')).join('');
    if(job && job.warning){$('statusWarning').hidden=false;$('statusWarning').textContent=job.warning;}
    else {$('statusWarning').hidden=true;}
    // These are fallback stages. Live stages will replace them via the job API.
  }
  async function loadDetail(){
    if(!chosenId||detailLoading||!lookup(chosenId))return;
    detailLoading=true;
    const requestedId=chosenId,requestedJob=chosenJob;
    try{
      const url=`/api/job?movie_id=${encodeURIComponent(requestedId)}${requestedJob?'&job_id='+encodeURIComponent(requestedJob):''}`;
      const d=await api(url);
      if(chosenId!==requestedId || (requestedJob&&chosenJob!==requestedJob))return;
      if(dragging||selecting())return;
      detail=d;chosenJob=d.job.id;
      $('copyHandoffBtn').hidden=!d.handoff;
      tree(d.movie);
      const prog=d.progress||{};
      const percent=prog.overall_percent;
      $('progressText').textContent=percent==null?statusLabel(d.job.status):`${percent.toFixed(1)}% overall · ${statusLabel(d.job.status)}`;
      $('progressFill').style.width=(percent==null?0:percent)+'%';
      $('progressEta').textContent=prog.eta_seconds!=null?duration(prog.eta_seconds):'';
      if(prog.frame!=null){$('progressText').textContent=`${percent.toFixed(1)}% overall · ${fmt(prog.frame)}/${fmt(prog.frames_total)} frames · ${prog.fps} fps`;}
      if(prog.stalled_warning){$('statusWarning').hidden=false;$('statusWarning').textContent='No recent frame progress in the processing log (10+ minutes). Inspect the log and running processes before deciding whether it has stalled.';}
      if(d.job.status==='await_topaz'&&d.handoff){$('statusWarning').hidden=false;$('statusWarning').textContent=`Topaz handoff ready: ${d.handoff} — open this text file in Windows Explorer, export from the Topaz GUI, then select ${d.job.kind==="topaz_post"?"Finalise Topaz":"Resume job"}.`;}
      $('consoleSource').textContent=d.job.id;
      const messages=d.logs||[];
      if(prog.frame!=null)messages.unshift({level:'info',stream:'Live progress',message:`${fmt(prog.frame)} / ${fmt(prog.frames_total)} frames · ${prog.fps} fps · ${prog.eta_seconds!=null?duration(prog.eta_seconds):'ETA pending'}`});
      else if(prog.processed_video_seconds!=null)messages.unshift({level:'info',stream:'Live progress',message:`${prog.processed_video_seconds}s / ${prog.video_duration_seconds}s · ${prog.speed_x||'?'}x realtime`});
      renderConsole(messages);
    }catch(err){if(chosenId===requestedId)notice('Job details: '+err.message,'warning');}
    finally{detailLoading=false;}
  }
  function renderConsole(lines){
    if(!logVisible)return;
    const mode=$('verbosity').value;
    const allowed=(l)=>mode==='debug'||(mode==='info'?l.level!=='debug':mode==='warning'?l.level==='warning'||l.level==='error':l.level==='error');
    const shown=lines.filter(allowed).slice(-180);
    const k=JSON.stringify(shown.slice(-6));
    if(k===lastConsole)return;lastConsole=k;
    $('consoleLines').innerHTML=shown.length?shown.map(l=>`<div class="log-line ${esc(l.level)}"><span class="table-ellipsis">[${esc(l.stream)}]</span> ${esc(l.message)}</div>`).join(''):'<div class="muted">No matching messages at this verbosity level.</div>';
    if($('autoScroll').checked)$('consoleLines').scrollTop=$('consoleLines').scrollHeight;
  }
  const stereoFields={archive:'archive3d',auto:'auto3d',after_topaz:'after3d',keep_eyes:'keep3d',swap:'swap3d',clean_demux:'demux3d',delete_after_topaz:'delete3d',replace:'replace3d'};
  async function storage(data={action:'status'},fill=false){
    try{
      const r=await api('/api/scratch',data);
      if(fill) for(const [k,v] of Object.entries(r.settings)){
        const el=$('ssd'+k);
        el[el.type==='checkbox'?'checked':'value']=v;
      }
      $('ssdSpace').textContent=r.volumes.map(v=>v.path+' · '+(v.free==null?'unavailable':Math.floor(v.free)+' GiB free')+' · '+v.reserve+' GiB reserve').join('   |   ');
      const gib=n=>(n/1073741824).toFixed(2)+' GiB';
      $('ssdJobs').innerHTML=r.jobs.map(j=>'<p><strong>'+esc(j.name)+'</strong> · '+esc(j.state)+' · '+esc(j.stage)+' · estimated stage write '+gib(j.estimate)+'<br>'+j.sizes.map(s=>esc(s.path)+' · '+gib(s.bytes)).join('<br>')+
        (['active','waiting','unavailable'].includes(j.state)?'':' <button data-discard="'+esc(j.id)+'">Discard scratch</button>')+'</p>').join('')||'No managed temporary jobs.';
      if(data.action!=='status')notice('Storage updated.');
    }catch(e){notice(e.message,'error')}
  }
  if($('ssdSave')){
    $('ssdSave').onclick=()=>{
      const settings={};
      for(const k of ['primary','secondary','reserve1','reserve2','days','enabled','keep']){
        const el=$('ssd'+k);
        settings[k]=el.type==='checkbox'?el.checked:el.type==='number'?el.valueAsNumber:el.value.trim();
      }
      if(settings.days>0&&!confirm('Delete failed work older than '+settings.days+' days when a new managed job starts?'))return;
      storage({action:'save',settings},true);
    };
    $('ssdRefresh').onclick=()=>storage();
    $('ssdClean').onclick=()=>storage({action:'clean'});
    $('ssdJobs').onclick=e=>{
      const id=e.target.dataset.discard;
      if(id&&confirm('Permanently discard temporary files for '+id+'? You will lose its resume data.'))storage({action:'discard',id,confirmed:true});
    };
    setInterval(()=>{if(activePage==='settings'&&!document.hidden)storage()},8000);
  }
  async function loadSettings(){
    if($('ssdSave'))storage({action:'status'},true);
    settings=await api('/api/settings');
    $('stereoForm').value=settings.stereo.form;
    for(const [k,id] of Object.entries(stereoFields))$(id).checked=settings.stereo[k];
    $('configRoot').value=settings.library_root||'';$('configScratch').value=settings.scratch_root||'';
    $('configCleanup').checked=!!settings.cleanup_after_success;$('configPauseError').checked=!!settings.pause_on_error;
    $('configEncoder').value=settings.encoder?.backend||'x265';
    $('configX265Preset').value=settings.encoder?.x265?.preset||'slow';
    $('configCrf').value=settings.encoder?.x265?.crf??16;
    $('configNvencPreset').value=settings.encoder?.nvenc?.preset||'p6';
    $('configCq').value=settings.encoder?.nvenc?.cq??16;
    $('configGpu').value=settings.gpu?.vulkan_device_index??0;
    $('toolFields').innerHTML=Object.entries(settings.tools||{}).map(([k,v])=>`<label>${esc(k)}<input class="field" data-tip="${esc(toolHelp[k]||'Executable path for '+k)}" data-tool="${esc(k)}" value="${esc(v)}"/></label>`).join('');
  }
  async function saveSettings(){
    const tools={};document.querySelectorAll('[data-tool]').forEach(x=>tools[x.dataset.tool]=x.value);
    const stereo={form:$('stereoForm').value};
    for(const [k,id] of Object.entries(stereoFields))stereo[k]=$(id).checked;
    if((!stereo.keep_eyes||stereo.delete_after_topaz)&&!confirm('Remove newly generated eye archives after verified packaging? Rebuilding them can require another render.'))return;
    await api('/api/settings',{stereo,library_root:$('configRoot').value,scratch_root:$('configScratch').value,
      cleanup_after_success:$('configCleanup').checked,pause_on_error:$('configPauseError').checked,
      encoder:{backend:$('configEncoder').value,x265:{preset:$('configX265Preset').value,crf:Number($('configCrf').value)},
               nvenc:{preset:$('configNvencPreset').value,cq:Number($('configCq').value)}},
      gpu:{vulkan_device_index:Number($('configGpu').value)},tools});
    $('encoder').value=$('configEncoder').value;notice('Configuration saved. Active external jobs are unchanged.');
  }
  function runOptions(scope=$('scope').value){
    const sample=scope==='full'?0:scope==='quick'?30:Number($('sample').value);
    if(scope!=='full'&&(!Number.isInteger(sample)||sample<1||sample>3600))throw Error('Choose a clip length from 1 to 3600 seconds.');
    let sample_at=0;
    if(scope==='single'){
      const time=$('sampleAt').value.trim();
      if(!/^\d{1,2}:[0-5]\d:[0-5]\d$/.test(time))throw Error('Enter a start time like 00:05:00.');
      sample_at=time.split(':').reduce((n,x)=>60*n+Number(x),0);
    }
    return {scope,sample,sample_at,extra_audio:$('extraAudio').checked,mode:scope==='full'?$('mode').value:'free',resolution:$('resolution').value,encoder:$('encoder').value,
      cadence:$('cadence').value,hdr_only:$('gradeChoice').value==='hdr',hdr_profile:$('hdrProfile').value,hdr_experiment:$('hdrExperiment').checked,skip_greek:scope!=='full'||$('skipGreek').checked};
  }
  function updateScope(){
    const scope=$('scope').value, full=scope==='full';
    $('clipLength').hidden=full;$('clipStart').hidden=scope!=='single';
    $('skipGreek').checked=true;
    $('runSelected').textContent=full?'▶ Run full movie':scope==='multi'?'▶ Render 3 samples':'▶ Render sample';
    try{
      const o=runOptions();
      $('clipHint').textContent=full?'Entire movie from the beginning.':scope==='multi'?`3 × ${o.sample}s video clips near 15%, 50% and 85%.`:`Sample range · ${clock(o.sample_at)} – ${clock(o.sample_at+o.sample)}`;
    }catch(e){$('clipHint').textContent=e.message;}
  }
  $('scope').value='full';
  $('scope').onchange=updateScope;
  $('sample').oninput=$('sampleAt').oninput=updateScope;
  updateScope();
  async function enqueue(action,ids,opt){
    if(!ids.length){notice('Select one or more movies first.','warning');return;}
    let confirm=false,allow_hdr=false;
    for(let i=0;i<3;i++){
      try{
        const r=await api('/api/enqueue',{movie_ids:ids,action,options:opt||{},confirm,allow_hdr});
        if(action==='run' && ['single','multi'].includes(opt?.scope)){
          $('scope').value='full';updateScope();
        }
        selected.clear();notice(`${r.tasks.length} movie job(s) added to the serial queue.`);
        await refresh();pageTo('queue');return true;
      }catch(err){
        if(err.status!==409)throw err;
        const msg=(err.conflicts||[]).join('\n');
        if(!window.confirm('Potential duplicate, existing job or HDR processing warning:\n\n'+msg+'\n\nConfirm to proceed?'))return;
        confirm=true;
        if(/HDR master requires explicit HDR-risk approval/i.test(msg)){
          if(!window.confirm('Topaz HDR experiment: The output may change PQ/BT.2020 colour and must be visually checked. Allow this handoff?'))return;
          allow_hdr=true;
        }
      }
    }
  }
  async function refresh(){
    if(uiBusy||dragging||selecting())return;uiBusy=true;
    try{
      const [s,list]=await Promise.all([api('/api/state'),api('/api/movies')]);
      if(dragging||selecting())return;
      state=s;movies=list.movies||[];
      $('cancelScan').hidden=!s.scan.running;
      document.querySelectorAll('.operations').forEach(el=>el.innerHTML=(s.operations||[]).map(o=>'<div class="flowline">'+esc(lookup(o.movie_id)?.title||o.kind)+' · '+esc(o.message)+' <button class="btn btn-outline" data-op="'+esc(o.id)+'">Cancel '+esc(o.kind)+'</button></div>').join(''));
      $('rootPath').textContent=s.library_root;
      $('navQueueBadge').textContent=fmt(s.queue.items.filter(t=>['pending','running','waiting'].includes(t.status)).length);
      const scan=s.scan;
      $('scanStatus').textContent=scan.running?`Scanning ${fmt(scan.done)} of ${fmt(scan.total)} movie sources`:
         scan.error?'Library error: '+scan.error:`${fmt(movies.length)} source files indexed`;
      // Selected files that moved or disappeared are removed automatically.
      selected=new Set([...selected].filter(id=>movies.some(m=>m.id===id)));
      renderOverview();if(activePage==='library'){renderLibrary();renderDetail();await loadDetail();}
      if(activePage==='queue')renderQueue();
    }catch(err){notice('Dashboard communication: '+err.message,'error');}
    finally{uiBusy=false;}
  }
  document.addEventListener('click',async e=>{
    if(e.target.dataset.classify){try{await editMovie(e.target.dataset.classify)}catch(err){notice(err.message,'error')}return}
    const nav=e.target.closest('[data-page]');if(nav){pageTo(nav.dataset.page);return;}
    const fix=e.target.closest('[data-repair]');
    if(fix){
      if(!confirm('Create a separate plain 16:9 MKV? This copies all streams and needs space for another file.'))return;
      fix.disabled=true;
      try{await api('/api/utility',{action:'repair',movie_ids:[fix.dataset.repair],job_id:fix.dataset.job,name:fix.dataset.name});await refresh();pageTo('queue')}
      catch(err){notice(err.message,'error')}finally{fix.disabled=false}return;
    }
    const play=e.target.closest('[data-play]');
    if(play){try{await launchOutput(play.dataset.play,play.dataset.job,play.dataset.name);}catch(err){notice(err.message,'error');}return;}
    const quick=e.target.closest('[data-quick]');
    if(quick){try{await enqueue('run',[quick.dataset.quick],runOptions('quick'));}catch(err){notice(err.message,'error');}return;}
    const mon=e.target.closest('[data-monitor]');if(mon){chosenId=mon.dataset.monitor;chosenJob=null;lastConsole='';pageTo('library');await loadDetail();return;}
    const target=e.target.closest('[data-movie]');
    if(target && !e.target.matches('input[type="checkbox"]')){
      clearTimeout(clickTimer);
      if(selecting()||e.detail>1)return;
      clickTimer=setTimeout(async()=>{
        if(selecting()||dragging)return;
        chosenId=target.dataset.movie;chosenJob=null;detail=null;lastConsole='';
        for(const row of document.querySelectorAll('[data-movie]'))row.classList.toggle('selected-row',row.dataset.movie===chosenId);
        renderDetail();await loadDetail();
      },240);return;
    }
    const cancel=e.target.closest('[data-canceljob]');
    if(cancel){
      const id=cancel.dataset.canceljob,task=state?.queue?.items.find(t=>t.id===id);
      if(!task||!window.confirm('Cancel '+task.title+'? The current step will stop and the queue will pause. Completed files stay on disk.'))return;
      cancel.disabled=true;
      try{await api('/api/queue',{action:'cancel',id});await refresh();}
      catch(err){cancel.disabled=false;notice(err.message,'error');}
      return;
    }
    const queueRemove=e.target.closest('[data-qremove]');if(queueRemove){
      try{await api('/api/queue',{action:'remove',id:queueRemove.dataset.qremove});await refresh();}catch(err){notice(err.message,'error');}
    }
    if(e.target.closest('[data-hide-log]')){showQueueLog('');return}
    const qlog=e.target.closest('[data-queuelog]');if(qlog){
      if(activePage!=='queue')pageTo('queue');
      await showQueueLog(qlog.dataset.queuelog);
    }
  });
  $('rescanBtn').onclick=async()=>{try{await api('/api/rescan',{});notice('Rescanning movie files and metadata.');}catch(e){notice(e.message,'error');}};
  $('gradeChoice').onchange=()=>{
    $('hdrExperiment').checked=$('gradeChoice').value!=='sdr';
    $('hdrProfile').disabled=!$('hdrExperiment').checked;
  };
  $('hdrExperiment').onchange=()=>{
    $('gradeChoice').disabled=$('hdrExperiment').disabled;
    if(!$('hdrExperiment').checked)$('gradeChoice').value='sdr';
    else if($('gradeChoice').value==='sdr')$('gradeChoice').value='hdr';
    $('gradeChoice').onchange();
  };
  $('mode').onchange=()=>{
    const pass=$('mode').value==='passthrough';
    if(pass){$('resolution').value='native';$('hdrExperiment').checked=false;}
    if(!pass&&($('resolution').value==='native'||$('mode').value==='topaz'))$('resolution').value='4k';
    $('resolution').disabled=$('mode').value!=='free';
    $('hdrExperiment').disabled=pass;
    if($('hdrExperiment').disabled)$('hdrExperiment').checked=false;
    $('hdrExperiment').onchange();
    $('scope').disabled=$('mode').value!=='free';
    if($('scope').disabled)$('scope').value='full';
    updateScope();
  };
  $('searchMovies').oninput=renderLibrary;$('filterMovies').onchange=renderLibrary;
  $('selectAll').onchange=e=>{const ids=getFiltered().map(x=>x.id);ids.forEach(x=>e.target.checked?selected.add(x):selected.delete(x));renderLibrary();};
  $('movieTable').onchange=e=>{if(e.target.dataset.checkmovie){const id=e.target.dataset.checkmovie;
      if(e.target.checked)selected.add(id);else selected.delete(id);renderLibrary();}};
  $('clearSelection').onclick=()=>{selected.clear();renderLibrary();};
  function confirmRender(opts){
    if(opts.resolution==='8k'&&!opts.sample&&!window.confirm('8K has four times as many pixels as 4K. Full renders can take substantially more disk space and time. Continue?'))return false;
    if(opts.hdr_experiment && opts.sample===0 && !window.confirm(opts.recipe?.both?'Create both SDR and experimental HDR from the same restoration?':opts.hdr_only?'Create HDR only for 2D? MVC also produces SDR.':opts.recipe?.staged?'Render this branch in HDR only?':'This requests FULL-FILM experimental SDR→HDR conversion. 2D renders both SDR and HDR and requires extra disk space. MVC renders separate SDR and HDR playback versions with automatic packaging. Allow several hours. Proceed?'))return false;
    return true;
  }
  $('runSelected').onclick=async()=>{
    let opts;try{opts=runOptions();}catch(e){notice(e.message,'error');return;}
    if(!confirmRender(opts))return;
    try{await enqueue('run',[...selected],opts);}catch(e){notice(e.message,'error');}
  };
  $('topazSelected').onclick=async()=>{try{await enqueue('topaz_prepare',[...selected],{});}catch(e){notice(e.message,'error');}};
  $('jobPicker').onchange=async e=>{chosenJob=e.target.value;lastConsole='';await loadDetail();};
  $('resumeJobBtn').onclick=async()=>{try{await enqueue('resume',[chosenId],{job_id:chosenJob});}catch(e){notice(e.message,'error');}};
  $('finaliseTopazBtn').onclick=async()=>{try{await enqueue('topaz_finish',[chosenId],{job_id:chosenJob});}catch(e){notice(e.message,'error');}};
  $('copyHandoffBtn').onclick=async()=>{
    if(!detail?.handoff)return;
    try{await navigator.clipboard.writeText(detail.handoff);notice('Topaz handoff path copied.');}
    catch(e){window.prompt('Copy the path to the Topaz handoff file:',detail.handoff);}
  };
  $('verbosity').onchange=()=>{lastConsole='';if(detail)renderConsole(detail.logs||[]);};
  $('toggleConsole').onclick=()=>{logVisible=!logVisible;$('consoleLines').classList.toggle('collapsed',!logVisible);$('toggleConsole').textContent=logVisible?'Hide':'Show';};
  $('pauseQueue').onclick=async()=>{try{await api('/api/queue',{action:'pause'});await refresh();}catch(e){notice(e.message,'error');}};
  $('resumeQueue').onclick=async()=>{try{await api('/api/queue',{action:'resume'});await refresh();}catch(e){notice(e.message,'error');}};
  $('clearHistory').onclick=async()=>{if(!confirm('Clear finished/failed queue history? Pending and running tasks will be preserved.'))return;
    try{await api('/api/queue',{action:'clear'});await refresh();}catch(e){notice(e.message,'error');}};
  $('saveConfig').onclick=async()=>{try{await saveSettings();await refresh();}catch(e){notice(e.message,'error');}};
  const help={
    searchMovies:'Search source titles and folder names.',filterMovies:'Filter the visible library by output or processing state.',
    selectAll:'Select every visible source. Clear selection before building a new batch.',
    mode:'Free uses FFmpeg. Passthrough keeps original video. Topaz-first processing waits for manual exports.',
    encoder:'Choose CPU x265 or NVIDIA hardware HEVC encoding for the next run.',
    resolution:'4K is the default. 8K renders 7680 × 4320 per view. Native keeps the 2D size. MVC uses at least 4K per eye.',
    cadence:'Auto checks interlace flags. Progressive leaves frames alone. IVTC reverses film telecine. Deinterlace processes interlaced video.',
    scope:'Full movie starts at zero. Sample renders one clip. Multiple samples picks three positions per movie.',
    sample:'Length of each preview in seconds, from 1 to 3600.',
    sampleAt:'Start position from the beginning in HH:MM:SS. For example, 00:10:30 starts at ten minutes and thirty seconds.',
    hdrProfile:'Optional SDR expansion. For native SDR, leave the experiment off.',
    gradeChoice:'Choose SDR only, HDR only, or both for conventional 2D. MVC keeps SDR eyes and adds HDR at packaging.',
    skipGreek:'Continue without pausing for a translation. Existing embedded or external Greek subtitles are still detected.',
    jobPicker:'Select the exact run to inspect or update. A Greek remux is listed as a separate job.',
    verbosity:'Filter displayed log lines. The log files are unchanged.',autoScroll:'Keep the newest log entry in view.',
    configRoot:'Folder scanned recursively for movie files, for example K:\\Movies. Pipeline output folders are excluded.',
    configScratch:'Optional working drive for large intermediates. Leave blank for a workspace beside each source.',
    configEncoder:'Initial encoder selection when the dashboard opens. Override per run in the library.',
    configX265Preset:'Slower x265 presets spend more CPU time on compression. Start with slow.',
    configCrf:'x265 constant rate factor. Lower values usually increase quality and file size. Start at 16.',
    configNvencPreset:'NVIDIA speed and compression trade-off. P4 favours speed, P7 spends more time compressing.',
    configCq:'NVENC target quality. Lower values usually use more bits. Start at 16 and compare a sample.',
    configGpu:'Legacy Vulkan device setting. Automatic 3D HDR uses CPU colour conversion. Does not select the NVENC encoder device.',
    extraAudio:'For each 3D movie use the most recent verified Add audio edition as an additional track. Check the cut and sync first.',
    stereoForm:'Half SBS is the default. Match the projector layout. Full layouts double one dimension and require compatible playback.',
    auto3d:'After rendering both eyes create one combined MKV with source sound. HDR adds another version.',
    after3d:'When the manual Topaz exports are finalised, automatically create a new playback film.',
    swap3d:'Reverse view order only if a sample shows reversed depth.',
    keep3d:'Keep both generated video-only eye files for later Topaz and repacking.',
    delete3d:'Overrides Keep SDR eye masters for new Topaz archive outputs only. Previous masters remain.',
    demux3d:'Remove job-specific demux folders after success. Legacy extractions stay untouched.',
    replace3d:'Maintain a current MKV hard link on supported disks. All numbered playback files are retained.',
    configCleanup:'Remove temporary job files after successful validation. Originals, finished films and output manifests are kept.',
    configPauseError:'Stop starting new jobs after a failure until you resume the queue.',
    greekFile:'Choose a UTF-8 SubRip file containing Greek text and ordered cue times.'
  };
  const toolHelp={
    mediainfo:'Optional MediaInfo CLI executable for Atmos, DTS:X and stereo metadata. Leave blank for PATH discovery.',
    tesseract:'Local Tesseract OCR executable. Install English language data for PGS conversion.',
    ffmpeg:'FFmpeg executable for scaling, colour filters and encoding.',
    ffprobe:'FFprobe executable for metadata, timing and output validation.',
    mkvmerge:'MKVToolNix mkvmerge executable for joins, chapters, tracks and subtitle remuxing.',
    mkvextract:'MKVToolNix mkvextract executable for extracting tracks such as text subtitles.',
    tsmuxer:'tsMuxeR executable for identifying and demultiplexing MVC 3D.',
    vspipe:'VapourSynth VSPipe executable for rendering separate views.',
    mvc_plugin:'Path to the VapourSynth MVC decoder DLL.'
  };
  for(const [id,text] of Object.entries(help)){
    const field=$(id);field.dataset.tip=text;
    const label=field.labels?.[0];
    if(label)label.dataset.tip=text;
  }
  const tip=$('fieldHelp');
  function explain(e){
    const node=e.target.closest('[data-tip]');
    if(!node||!node.dataset.tip){tip.hidden=true;return;}
    const r=node.getBoundingClientRect();
    const host=node.closest('dialog')||document.body;
    if(tip.parentNode!==host)host.append(tip);
    tip.textContent=node.dataset.tip;tip.hidden=false;
    tip.style.left=Math.max(8,Math.min(r.left,innerWidth-tip.offsetWidth-12))+'px';
    tip.style.top=(r.bottom+tip.offsetHeight+12<innerHeight?r.bottom+6:Math.max(4,r.top-tip.offsetHeight-6))+'px';
  }
  for(const ev of ['mouseover','focusin'])document.addEventListener(ev,explain);
  for(const ev of ['mouseout','focusout','scroll','click'])document.addEventListener(ev,()=>tip.hidden=true,true);
  let ordered=[],subtitleJob;
  function showParts(){
    $('partsList').innerHTML=ordered.map(id=>`<li>${esc(lookup(id)?.path)}</li>`).join('');
  }
  $('joinParts').onclick=()=>{
    ordered=[...selected];
    if(ordered.length!==2||ordered.some(id=>lookup(id)?.ext!=='.mkv'))return notice('Select exactly two MKV files first.','warning');
    showParts();$('joinDialog').showModal();
  };
  $('swapParts').onclick=()=>{ordered.reverse();showParts();};
  async function utility(button,dialog,payload){
    button.disabled=true;
    try{
      await api('/api/utility',payload);
      dialog.close();selected.clear();chosenJob=null;await refresh();pageTo('queue');
    }catch(err){window.alert(err.message);}
    finally{button.disabled=false;}
  }
  $('confirmJoin').onclick=()=>utility($('confirmJoin'),$('joinDialog'),{action:'join',movie_ids:ordered});
  // Full movie, independent edition jobs. Drafts contain references, never subtitle text.
  let pm,lanes=[],rows=[],base='',donorTracks=[],planBusy=false;
  const plans=(action,extra={})=>api('/api/editions',{action,movie_id:pm.id,...extra});
  const opts=(items,selected)=>items.map(([v,n])=>`<option value="${esc(v)}" ${v===selected?'selected':''}>${esc(n)}</option>`).join('');
  const sizes=[['native','Original · remux'],['1080p','1080p'],['4k','4K'],['8k','8K']];
  const formats=[['half','Half SBS'],['full','Full SBS'],['half_tb','Half top/bottom'],['full_tb','Full top/bottom'],['seq47952','Sequential 47.952'],['seq48','Sequential 48'],['seq5994','Sequential 59.94'],['seq60','Sequential 60'],['titan','Titan SBS'],['plain_tb','Plain TB'],['fp1080','Raster 1080p'],['fp4k','Raster 4K']].map(([k,n])=>[k,n+(['half','titan','plain_tb'].includes(k)?'':' [Experimental]')]);

  const versionChoice=new Map();
  function manageOutputs(m,selection){
    const dialog=$('outputManager'),body=$('managedFiles'),err=$('manageError');
    const all=m.history||[],ids=selection?selection.split(','):[];
    const rows=ids.length?ids.map(id=>all.find(o=>o.output_id===id)).filter(Boolean):all;
    const active=rows.filter(o=>!o.retired&&!o.deleted&&!o.is_stereo_eye);
    const button=(action,label,o)=>'<button type="button" class="btn btn-subtle" data-output-action="'+action+'" data-key="'+o.output_id+'">'+label+'</button>';
    $('manageTitle').textContent=ids.length?'Manage branch':'Output history';
    err.textContent='';
    body.innerHTML=rows.map((o,i)=>'<div class="managedRow"><strong>'+esc(o.name)+'</strong><p>'+
      esc([o.retired?'Retired':'',o.deleted?'Deleted':o.missing?'Missing':'On disk',o.sample?'Sample':'',o.size_gb+' GiB',o.is_stereo_eye?'Protected eye master':''].filter(Boolean).join(' · '))+'</p>'+
      (o.retired?button('restore','Restore branch',o):'')+
      (o.can_delete?button('delete','Delete output',o):'')+'</div>').join('')||'No recorded outputs.';
    if(ids.length&&active.length)body.innerHTML+=button('retire','Retire branch ('+active.length+' versions)',active[0]);
    body.onclick=async e=>{
      const b=e.target.closest('[data-output-action]');if(!b||body.inert)return;
      const o=rows.find(x=>x.output_id===b.dataset.key),action=b.dataset.outputAction;
      const payload={movie_id:m.id,action,ids:[o.output_id]};
      if(action==='delete'){
        if(!window.confirm('Permanently delete this MKV? This bypasses the Recycle Bin.\n\n'+o.path+'\n'+o.size_gb+' GiB\n\n'+(o.links>1?'Other hard links remain and may prevent space being reclaimed.\n':'')+'The source, eye masters and other versions are kept.'))return;
        payload.fingerprint=o.fingerprint;payload.confirm=o.name;
      }else if(action==='retire'){
        payload.ids=active.map(x=>x.output_id);
        if(!window.confirm('Hide these versions from the graph? Files stay on disk. Restore them from Output history.\n\n'+active.map(x=>x.name).join('\n')))return;
      }
      body.inert=true;
      try{
        await api('/api/output-history',payload);dialog.close();await refresh();
        notice(action==='delete'?'Selected MKV deleted.':action==='restore'?'Branch restored.':'Branch retired. Files kept.');
      }catch(ex){err.textContent=ex.message}finally{body.inert=false}
    };
    dialog.showModal();
  }
  function filmGraph(m,leaf,links){
    const stages=detail?.movie?.id===m.id&&detail.job?.id===chosenJob?detail.stages:[];
    const byId=new Map(m.jobs.map(j=>[j.id,j]));
    const history=m.history||[],records=new Map(history.map(o=>[o.path,o]));
    const all=m.outputs.filter(o=>o.verified&&!o.is_stereo_eye&&(!o.video_only||o.sample)&&!records.get(o.path)?.retired)
      .map(o=>({...o,output_id:records.get(o.path)?.output_id}))
      .concat(history.filter(o=>o.missing&&!o.retired&&!o.deleted&&!o.is_stereo_eye));
    const pending=(state?.queue?.items||[]).filter(t=>t.source_id===m.id&&['pending','running','waiting','failed'].includes(t.status));
    const completed=item=>item?.missing?'missing':item?.sample?'sample':'done';
    const box=(label,info='',status='pending',action='',path='',tip='')=>{
      const forkable=['layout','upscale','replan','postAI','finish','picture'].includes(action)||action==='legacy'&&['hdr','topaz'].includes(path);
      const repeat=forkable||['remux','captions'].includes(action);
      const tag=action?'button':'div';
      return '<'+tag+' class="step122 '+esc(status)+(forkable?' forkAction':'')+'" '+(action?'type="button" data-route="'+action+'" data-path="'+esc(path)+'"':'')+' data-tip="'+esc(tip||[label,info].join(' · '))+'"><strong>'+({done:'✓ ',sample:'✓ ',missing:'⚠ ',active:'◉ ',failed:'! ',skipped:'– '}[status]||'')+esc(label)+(repeat?'<span class="repeatIcon" aria-label="Rerun">↻</span>':'')+'</strong><small>'+(status==='sample'?'Sample · ':'')+esc(info)+(action&&!repeat?' ↗':'')+'</small></'+tag+'>';
    };
    const chain=(...nodes)=>'<div class="chain122">'+nodes.filter(Boolean).join('<i></i>')+'</div>';
    const split=rows=>'<div class="split122">'+rows.filter(Boolean).map(row=>'<section>'+row+'</section>').join('')+'</div>';
    const entry=(id,label,info,def,job)=>{
      const s=job?.id===chosenJob?stages.find(x=>x.id===id):null;
      const status=s?.state||def;
      const colour=status==='reusable'?'done':status==='done'&&id!=='demux'?completed(job):status;
      return box(label,info||s?.tool,colour,s?.action==='topaz'||s?.action==='hdr'?'legacy':'',id,s?.reason);
    };
    const key=x=>String(x||'').toLowerCase().replace(/[^a-z0-9]/g,'');
    const format=o=>['flat','left','right'].includes(byId.get(o.job_id)?.view)?undefined:formats.find(([k,n])=>[key(k),key(n.split(' [')[0])].includes(key(o.stereo).replace(/^(half|full)tb$/,'$1topbottom')))?.[0]||byId.get(o.job_id)?.form;
    const byPath=new Map([...history,...all].filter(o=>o.path).map(o=>[o.path,o]));

    const roots=m.jobs.filter(j=>j.has_pair&&j.status==='completed');
    const shown=new Set(),consumed=new Set();
    const queued=t=>box(t.options?.label||t.title,statusLabel(t.status),t.status==='failed'?'failed':'active','log',t.id);
    const layoutName=k=>formats.find(([id])=>id===k)?.[1]||'Choose layout';
    const master=o=>{
      const seen=new Set();
      while(o&&!seen.has(o)){
        seen.add(o);
        const j=byId.get(o.job_id);
        const base=byPath.get(j?.base_path)||(j?.kind==='subtitle_remux'&&all.find(x=>x.job_id===j.parent));
        if(!base||j?.pair_paths?.length)break;
        o=base;
      }
      return o;
    };
    const sourcePair=o=>{
      const j=byId.get(o.job_id);
      return roots.find(r=>r.id===j?.id)||roots.find(r=>r.job_file&&r.job_file===j?.pair_manifest)||roots.find(r=>r.id===j?.parent);
    };
    const stamp=o=>byId.get(o.job_id)?.created_utc||'';
    const selectedVersion=(versions,id)=>{
      versions.sort((a,b)=>stamp(b).localeCompare(stamp(a)));
      return versions.find(v=>v.name===versionChoice.get(id))||versions.find(v=>!v.missing&&!v.sample)||versions.find(v=>!v.missing)||versions[0];
    };
    const result=(versions,create,id)=>{
      const o=selectedVersion(versions,id),status=completed(o);
      const ids=[o,...versions.filter(x=>x!==o)].map(v=>v.output_id).filter(Boolean);
      const lost=versions.filter(v=>v.missing).length;
      const manage=ids.length?'<button type="button" class="twig manageBranch'+(lost?' lost':'')+'" data-route="manage" data-path="'+ids.join(',')+'">'+(lost?lost+' missing · ':'')+'Manage</button>':'';
      const n=o.subtitle_count??o.languages?.length;
      const waiting=pending.filter(t=>versions.some(v=>t.options?.base_path===v.path));
      waiting.forEach(t=>shown.add(t.id));
      const selector=versions.length<2?'':'<label class="versionPick">MKV version<select class="field" aria-label="MKV version" data-version-key="'+esc(id)+'">'+opts(versions.map((v,i)=>[v.name,(v.missing?'Missing · ':i?'':'Latest · ')+(v.sample?v.sample_at+'s + '+v.sample+'s':'Full')+' · '+v.name]),o.name)+'</select></label>';
      const head=manage?'<div class="managedHead">'+create+manage+'</div>':create;
      if(o.missing)return chain(head,selector,box('Missing MKV','Restore file or rerun','missing','job',o.job_id,o.name),...waiting.map(queued));
      return chain(head,selector,
        o.video_only?box('Audio & mux','Video only','skipped'):box('Audio & mux',o.audio_count?o.audio_count+' tracks':'Stream copy',status,o.sample?'':'remux',o.name,'Review tracks or add donor audio · '+o.name),
        box('Verified',o.sample?o.sample+'s':'Inspect run',status,'job',o.job_id,o.name),
        o.playback||o.sample?box('Play',o.size_gb+' GiB',status,'playback',o.name,o.name):'',
        ...waiting.map(queued),
        box('Subtitles',o.sample?'Full MKV only':n?((o.languages||[]).join(', ')||n+' tracks'):'Add language',o.sample||!n?'skipped':'done',o.sample?'':'captions',o.name,o.sample?'Sample · use the full edition':'Add an SRT to '+o.name));
    };
    const picture=(j,key,label,detail,skip=false)=>{
      const order=['restore','finish','hdr','motion','encode'],idx=order.indexOf(key);
      const ready=j.checkpoints?.[order[idx-1]],stop=order.indexOf(j.recipe.stop);
      const state=idx>stop?(ready?'ready':'pending'):skip?'skipped':completed(j);
      const tip=ready?'Start from saved input · '+ready.map(d=>d.path).join(' · '):'No saved input. Restore from source to rebuild.';
      const missing=!ready&&idx<=stop;
      return box(label,idx>stop?'Pending':detail+(missing?' · rebuild':''),state,ready?'picture':missing?'upscale':'',ready?j.id+'|'+key:j.id,tip);
    };
    const upscale=(j,size,colour)=>{
      const r=j.recipe;
      const title=box('Restore & Upscale',[size,r?.staged?'':colour,r?.model==='Conventional'?r.preset:r?.model].filter(Boolean).join(' · '),completed(j),'upscale',j.id,'Render from the original source');
      if(!r)return title;
      const adjustments=['sharp','grain','contrast','saturation'].filter(k=>r[k]).map(k=>k+' '+r[k]).join(', ')||'Neutral';
      if(r.staged)return chain(title,picture(j,'finish','Finishing',r.topaz_finish?'Topaz · '+adjustments:adjustments,!r.topaz_finish&&adjustments==='Neutral'),
        picture(j,'hdr','HDR processing',r.both&&colour==='SDR'?'SDR':j.hdr_experiment?j.hdr_profile:'SDR',!j.hdr_experiment||r.both&&colour==='SDR'),
        picture(j,'motion','Motion processing',r.rate==='source'?'Original timing':r.rate+' fps · '+r.method,r.rate==='source'));
      const finish=box('Finishing',adjustments,completed(j),j.retained?'finish':'job',j.id,j.retained?'Reuse '+j.master_gib+' GiB of restored video. No new upscale.':'No retained master. Run Restore & Upscale with retention to enable finishing reruns.');
      return chain(title,finish);
    };
    function optionalAI(j,stereo){
      if(!j||j.recipe?.staged||j.status!=='completed'||j.kind!=='pipeline'||j.mode!=='free'||j.sample||j.topaz_completed)return '';
      const next=m.jobs.find(x=>x.kind==='topaz_post'&&x.source_manifest&&x.source_manifest===j.job_file);
      if(next&&next.status==='await_topaz')return box('Topaz AI','Awaiting exports','waiting','job',next.id);
      return box('Topaz AI',stereo?'Post · both eyes':'Post · 2D master','ready','postAI',j.id,
        stereo?'Prepare both retained eyes for a separate enhanced 3D edition. Existing MKVs stay playable.':'Prepare the completed 2D master for Topaz. SDR is preferred when available.');
    }
    // Future stages describe the route only. They never enqueue work.
    const futureTracks=(audio='Source tracks')=>chain(
      box('Audio & mux',audio),box('Verify','Playback MKV'),box('Subtitles','Optional'));
    const futureMovie=(stereo,enhanced=false)=>chain(
      box(stereo?'Create 3D MKV':'Create MKV',enhanced?'After Topaz':stereo?'Choose layout':'2D video'),
      futureTracks());
    const futureTopaz=(stereo,node)=>chain(
      node||box('Topaz AI',stereo?'Post · both eyes':'Post · 2D master'),
      futureMovie(stereo,true));
    function futureRender(stereo){
      return chain(box('Decode & analyse',stereo?'MVC cache · both eyes':'2D source'),
        box('Restore & Upscale','Conventional / Topaz','ready','upscale',''),
        box('Finishing','Optional'),box('HDR processing','Optional'),box('Motion processing','Optional'),
        box(stereo?'Create 3D MKV':'Create 2D MKV',stereo?'Choose layout':'Encode video'),futureTracks());
    }
    const pathKey=p=>String(p||'').replaceAll('\\','/').toLowerCase();
    const pairParent=new Map();
    for(const post of m.jobs.filter(x=>x.kind==='topaz_post'&&x.topaz_input?.length===2)){
      const parent=roots.find(j=>j.kind==='pipeline'&&(
        (post.source_manifest&&pathKey(j.job_file)===pathKey(post.source_manifest))||
        post.topaz_input.every(p=>p&&j.outputs?.some(o=>pathKey(o.path)===pathKey(p)))));
      if(parent)pairParent.set(post.id,parent.id);
    }
    function eyeBranch(j,parentId=''){
      const size=j.eye_width===7680?'8K':j.eye_width===3840?'4K':j.resolution?.toUpperCase()||'Original';
      const colour=j.hdr_experiment&&!j.sdr_eyes?'HDR':'SDR';
      const groups=new Map();
      function group(k){
        if(!groups.has(k))groups.set(k,{versions:[],tasks:[]});
        return groups.get(k);
      }
      for(const o of all){
        const original=master(o),k=format(original);
        if(sourcePair(original)!==j||!k||['left','right'].includes(byId.get(original.job_id)?.view))continue;
        group(k).versions.push(o);consumed.add(o);
      }
      for(const t of pending){
        const opt=t.options||{};
        if(!opt.form||['left','right'].includes(opt.view))continue;
        if(opt.job_id===j.id||(opt.manifest&&opt.manifest===j.job_file)||opt.pair_paths?.some(p=>j.outputs?.some(o=>o.path===p))){
          group(opt.form).tasks.push(t);shown.add(t.id);
        }
      }
      if(!groups.size)group('');
      const forms=[...groups].map(([k,{versions,tasks}])=>{
        const current=selectedVersion(versions,j.id+'|'+k);
        const pendingState=tasks.some(t=>t.status!=='failed')?'active':tasks.length?'failed':'ready';
        const create=box('Create 3D MKV',layoutName(k),current?completed(current):pendingState,'layout',j.id+'|'+(k||'half'),'Choose layout or test range · '+size+' '+colour);
        return chain(versions.length?result(versions,create,j.id+'|'+k):create,...tasks.map(queued),
          versions.length?'':futureTracks());
      });
      const playback=forms.length===1?forms[0]:split(forms);
      const ai=optionalAI(j,true);
      const routes=[playback];
      const related=m.jobs.filter(x=>pairParent.get(x.id)===j.id);
      for(const post of related){
        if(roots.includes(post))routes.push(eyeBranch(post,j.id));
        else if(post.status!=='completed'){
          const waiting=post.status==='await_topaz';
          routes.push(futureTopaz(true,box('Topaz AI',waiting?'Awaiting exports':statusLabel(post.status),
            waiting?'waiting':post.status==='failed'?'failed':'active','job',post.id)));
        }
      }
      if(ai&&routes.length===1)routes.push(futureTopaz(true,ai));
      return chain(j.kind==='topaz_post'?box('Topaz AI',size+' · Both eyes','done',parentId?'postAI':'job',parentId||j.id):upscale(j,size,colour),
        '<div class="eyeFork">'+box('Left eye',size+' · '+colour,completed(j))+box('Right eye',size+' · '+colour,completed(j))+'</div>',
        !j.recipe&&j.kind!=='topaz_post'&&(j.topaz_completed||j.mode==='topaz')?box('Topaz AI','Applied',completed(j)):'',
        j.recipe?.staged?'':entry('hdr','HDR per eye',colour,colour==='HDR'?'done':'skipped',j),
        box('Verified eyes','Inspect run',completed(j),'job',j.id,j.id),
        routes.length>1?split(routes):playback);
    }
    const branches=[];
    for(const j of m.jobs.filter(x=>x.picture_only&&x.recipe?.staged)){
      const key=j.recipe.stop,ds=j.checkpoints?.[key];
      branches.push(chain(box('Decode & analyse',j.mvc_detected?'Both eyes':'2D','done'),
        upscale(j,j.resolution.toUpperCase(),''),picture(j,'encode',j.mvc_detected?'Create 3D MKV':'Create 2D MKV','Encode'),
        futureTracks(),box(ds?'Saved '+key:'Missing '+key,ds?ds.length+' FFV1 · inspect':'Rebuild from source',ds?completed(j):'missing','job',j.id,ds?.map(x=>x.path).join(' · '))));
    }
    for(const eye of history.filter(o=>o.is_stereo_eye&&o.missing&&!o.deleted))
      branches.push(box('Missing eye',eye.name,'missing','job',eye.job_id,eye.path));
    if(roots.length){
      const renderings=roots.filter(j=>!pairParent.has(j.id)).map(eyeBranch);
      branches.push(chain(roots.some(j=>j.kind==='pipeline')?box('MVC cache','Extracted','done'):'',renderings.length===1?renderings[0]:split(renderings)));
    }
    const others=new Map();
    for(const o of all)if(!consumed.has(o)){
      const original=master(o);
      if(!others.has(original))others.set(original,[]);
      others.get(original).push(o);
    }
    // Match a post-master job to its actual input, even when the working
    // job.json and the published manifest have different paths.
    const attached=new Set(pairParent.keys()),posts=new Map(),nested=new Set();
    for(const post of m.jobs.filter(x=>x.kind==='topaz_post'&&x.topaz_input?.length===1)){
      const input=[...others.keys()].find(o=>o.path&&pathKey(o.path)===pathKey(post.topaz_input[0]));
      if(!input||input.missing||input.sample||format(input)||m.source_3d)continue;
      const outputs=[...others.keys()].filter(o=>o.job_id===post.id);
      if(!posts.has(input))posts.set(input,[]);
      posts.get(input).push({post,outputs});
      attached.add(post.id);
      outputs.forEach(o=>nested.add(o));
    }
    const finish2D=node=>futureTopaz(false,node);
    const enhancedResult=o=>result(others.get(o),box('Create MKV','Enhanced 2D',completed(selectedVersion(others.get(o),o.path)),'job',o.job_id),o.path);
    for(const [o,versions] of others){
      if(nested.has(o))continue;
      const j=byId.get(o.job_id),k=format(o),size=o.is_8k?'8K':o.is_4k?'4K':j?.resolution?.toUpperCase()||'Original';
      const canRender=j&&!m.source_hdr&&!m.is_dv&&['4K','8K','1080P'].includes(size)&&j.resolution!=='native';
      const status=completed(selectedVersion(versions,o.path));
      const enhanced=j?.kind==='topaz_post'||j?.topaz_completed||j?.mode==='topaz';
      const dims=o.width&&o.height?o.width+' × '+o.height:size==='NATIVE'?'Native':size==='Original'?'Size unknown':size;
      const description=[dims,o.is_dv?'DV':o.is_hdr?'HDR':'SDR'].join(' · ');
      const create=j?.recipe?.staged&&!k?picture(j,'encode','Create 2D MKV',description):k?box('Create 3D MKV',layoutName(k),status,canRender?'replan':'job',o.job_id):box('Create MKV',[enhanced?'Enhanced 2D':j?.branch,description].filter(Boolean).join(' · '),status,'job',o.job_id);
      const ai=!o.missing&&!k&&!o.is_hdr&&!o.sample&&!j?.mvc_detected&&!j?.has_pair&&!m.source_3d?optionalAI(j,false):'';
      const paths=[result(versions,create,o.path)];
      const children=posts.get(o)||[];
      for(const {post,outputs} of children){
        if(outputs.length){
          const node=box('Topaz AI','Applied','done',ai?'postAI':'job',ai?j.id:post.id);
          paths.push(chain(node,...outputs.map(enhancedResult)));
        }else{
          const waiting=post.status==='await_topaz',missing=post.status==='completed';
          paths.push(finish2D(box('Topaz AI',waiting?'Awaiting exports':missing?'Output unavailable':statusLabel(post.status),
            waiting?'waiting':missing||post.status==='failed'?'failed':'active','job',post.id)));
        }
      }
      if(!children.length&&ai)paths.push(finish2D(ai));
      branches.push(chain(j?.recipe?upscale(j,size,o.is_hdr?'HDR':'SDR'):enhanced?box('Topaz AI','Applied','done','job',j.id):canRender?upscale({...j,sample:o.sample||j.sample},size,o.is_hdr?'HDR':'SDR'):'',
        paths.length>1?split(paths):paths[0]));
    }
    let draft;
    try{draft=JSON.parse(localStorage.getItem('cinema-plan-v1-'+m.id))}catch{}
    for(const lane of draft?.lanes||[]){
      const layout=lane.size==='native'?'Remux':lane.view==='left'||lane.view==='right'?'2D '+lane.view:m.source_3d?formats.find(([k])=>k===lane.form)?.[1]:'2D';
      branches.push(chain(box('Draft · '+lane.size.toUpperCase(),'Open draft','ready','draft'),box(layout,lane.hdr?'HDR':'Original colour','ready','draft'),box('Audio & mux','Review','ready','draft'),box('Verify','Playback MKV'),box('Subtitles','Edit tracks','ready','draft')));
    }
    const chosen=byId.get(chosenJob);
    if(chosen?.recipe?.staged&&chosen.status!=='completed'){
      const waiting=chosen.status==='await_topaz';
      branches.push(stages.length?chain(...stages.map(s=>box(s.label,s.state==='waiting'?'Awaiting Topaz':s.tool,s.state,'job',chosen.id))):futureRender(!!m.source_3d));
    }
    if(chosen&&!chosen.recipe?.staged&&!chosen.picture_only&&!history.some(o=>o.job_id===chosen.id&&(o.retired||o.deleted))&&!attached.has(chosen.id)&&chosen.kind!=='sbs'&&!roots.includes(chosen)&&!all.some(o=>o.job_id===chosenJob)&&stages.length){
      const nodes=stages.filter(s=>!['source','probe','subs','right'].includes(s.id)&&(s.id!=='topaz'||s.state!=='skipped')).map(s=>s.id==='left'?split(['left','right'].map(k=>entry(k,k==='left'?'Left eye':'Right eye','',s.state,chosen))):entry(s.id,s.label,'',s.state,chosen));
      if(nodes.length)branches.push(chain(...nodes,box('Subtitles',chosen.sample?'Full MKV only':'Optional',chosen.sample?'skipped':'pending')));
    }
    if(chosen?.status==='await_greek')branches.push(box('Resume translation','Legacy job','active','legacy','subs'));
    for(const t of pending)if(!shown.has(t.id))branches.push(queued(t));
    if(!m.source_hdr&&!m.is_dv&&!m.jobs.some(j=>j.recipe?.staged)&&(!roots.length&&!branches.some(b=>b.includes('data-route="upscale"'))||m.jobs.some(j=>j.kind==='pipeline'&&!j.recipe)))
      branches.push(futureRender(!!m.source_3d));
    branches.push(chain(box('Original','Track-only remux','ready','new','native'),futureTracks('Copy video')));
    if(links)branches.push('<div class="choices">'+links+'</div>');
    const start=box('Source · '+m.title,m.meta_pending?'Inspecting':'Inspected',m.meta_pending?'active':'done');
    return '<div class="graph122">'+chain(start,split(branches))+'</div><div class="choices">'+leaf('Metadata & publication','meta')+leaf('Output history ('+history.length+')','history')+'</div>';
  }
  let captionTarget;
  async function captions(m,o){
    if(!o||o.sample||!o.verified||o.video_only||o.is_stereo_eye)return;
    const inv=await api('/api/editions',{action:'inventory',movie_id:m.id,base:o.name});
    captionTarget={mid:m.id,base:o.name,tracks:inv.tracks};
    $('subMovie').textContent=o.name;
    $('existingSubs').textContent='Existing subtitles · '+(inv.tracks.filter(t=>t.kind==='subtitle').map(t=>t.lang+' '+t.codec).join(', ')||'none');
    for(const k of ['captionFile','captionTitle','captionLang'])$(k).value='';
    $('captionDefault').checked=$('captionStereo').checked=false;
    $('captionDual').hidden=!/sbs|tb|left_right|top_bottom|side.by.side/i.test(o.stereo||'');
    $('captionNote').textContent='';$('subtitleAdd').showModal()
  }
  $('captionQueue').onclick=async()=>{
    const ctx=captionTarget;const btn=$('captionQueue');btn.disabled=true;
    try{
      const language=$('captionLang').value.trim().toLowerCase();
      if(!/^[a-z]{3}$/.test(language))throw Error('Choose a three-letter language code, e.g. ell, eng or fra.');
      const text=await readSrt('captionFile');
      const asset=await api('/api/editions',{action:'asset',movie_id:ctx.mid,text});
      const makeDefault=$('captionDefault').checked;
      const tracks=ctx.tracks.map(t=>t.kind==='subtitle'&&makeDefault?{...t,default:false}:t);
      tracks.push({kind:'subtitle',asset:asset.asset,title:$('captionTitle').value.trim()||lang(language),lang:language,default:makeDefault,forced:false,stereo:!$('captionDual').hidden&&$('captionStereo').checked});
      await api('/api/editions',{action:'queue',movie_id:ctx.mid,base:ctx.base,tracks,branches:[blank('native')]});
      $('subtitleAdd').close();await refresh();notice('Subtitle copy queued. Your existing MKV is preserved.')
    }catch(err){$('captionNote').textContent=err.message}finally{btn.disabled=false}
  };

  $('startRestore').onclick=()=>{const m=lookup(chosenId);if(m)showUpscale(m,{})};
  function showUpscale(m,j={},reuse=false){
    const from=reuse===true?'finish':reuse||'restore';
    const order=['restore','finish','hdr','motion','encode'],idx=order.indexOf(from);
    $('finishSettings').disabled=idx>1;
    $('hdrSettings').disabled=idx>2;
    $('motionSettings').disabled=idx>3;
    $('stageStop').value='encode';
    for(const option of $('stageStop').options||[])option.disabled=order.indexOf(option.value)<idx;
    const presets={'Heavily compressed SD':[3,2,1,0,2],'UHD':[0,0,0,0,0],'Faithful': [0, 0, 0, 0], 'Modern Blu-ray': [0, 1, 0, 0], 'CGI animation': [0, 1, 1, 1], 'Hand-drawn animation': [1, 1, 0, 0], 'Film restoration': [0, 1, 0, 0], 'DVD': [2, 2, 1, 1], 'Compressed': [3, 3, 2, 1], 'Custom': [0, 0, 0, 0]};
    const pre=['block','noise','band','detail','dering'],post=['sharp','grain','contrast','saturation'];
    const r=j.recipe||{},model=$('recipeModel'),preset=$('recipePreset');
    const value=k=>$('recipe'+k);
    $('rerunHeading').textContent=['Restore & Upscale','Finishing','HDR processing','Motion processing','Create MKV'][idx];
    $('sourceSettings').disabled=reuse;
    $('reuseNote').textContent=reuse?'Reusing '+order[idx-1]+' from '+j.id+'. Earlier settings are locked. '+(j.sample?'Available interval '+j.sample_at+'–'+(j.sample_at+j.sample)+' s.':''):'New render from the original source. Existing versions are preserved.';
    model.value=r.model||(j.mode==='topaz'?'Other Topaz':'Conventional');
    preset.value=r.preset||'Faithful';
    $('recipeRetain').checked=r.retain??!!j.sample;
    for(const k of [...pre,...post])value(k).value=String(r[k]||0);
    preset.onchange=()=>{if(preset.value!=='Custom')pre.forEach((k,i)=>value(k).value=String(presets[preset.value][i]||0))};
    for(const k of pre)value(k).onchange=()=>{preset.value='Custom'};

    const dialog=$('rerunDialog'),stereo=!!(j.has_pair||m.source_3d);
    $('stageTopaz').checked=!!r.topaz_finish;
    $('stageRate').value=r.rate||'source';
    $('stageMethod').value=r.method||'repeat';
    $('stageLayout').value=r.layout||'half';
    $('stageLayoutRow').hidden=$('stageSwapRow').hidden=!stereo;
    $('stageSwap').checked=!!r.swap;
    $('rateLabel').textContent=stereo?'FPS per eye · 30 for Sequential 60':'Frame rate';
    $('rerunSource').textContent=m.title+' · '+(stereo?'Both eyes':'2D');
    $('rerunError').textContent='';
    $('rerunSize').value=j.eye_width===7680||j.resolution==='8k'?'8k':j.resolution==='native'&&!stereo?'native':'4k';
    $('rerunNative').disabled=stereo;
    $('rerunEncoder').value=['nvenc','x265'].includes(j.encoder)?j.encoder:$('encoder').value;
    $('singleGrade').hidden=!stereo;
    $('gradeRow').hidden=stereo;
    $('stageGrade').value=!j.hdr_experiment?'sdr':r.both&&idx<=2?'both':'hdr';
    $('stageGrade').onchange=()=>{$('rerunHDR').checked=$('stageGrade').value!=='sdr';$('rerunHDR').onchange()};
    $('rerunHDR').checked=!!j.hdr_experiment;
    $('rerunProfile').value=j.hdr_profile||'conservative';
    $('rerunHDR').onchange=()=>{$('rerunProfile').disabled=!$('rerunHDR').checked};
    $('rerunHDR').onchange();
    $('rerunCadence').value=j.cadence||'auto';
    $('rerunCadence').disabled=stereo;
    const advice=m.assessment||{};
    $('reviewAdvice').hidden=stereo||!!reuse||!advice.preset;
    $('sourceAssessment').textContent=advice.width+' × '+advice.height+' · Suggested preset · '+advice.preset;
    $('applyAdvice').onclick=()=>{preset.value=advice.preset;preset.onchange()};
    const advise=()=>{
      const target=$('rerunSize').value;
      const width=target==='8k'?7680:target==='4k'?3840:advice.width;
      const ratio=width/advice.width;
      $('scaleAdvice').textContent=(ratio>1?'Up to '+ratio.toFixed(1)+'× horizontal enlargement. ':'')+'Based on source dimensions. Compare faces and edges before choosing cleanup strength.';
      $('twoRow').hidden=stereo||!advice.low||!['4k','8k'].includes(target);
      if($('twoRow').hidden&&!reuse)$('twoPass').checked=false;
    };
    $('twoPass').checked=!!r.two_pass;
    $('rerunSize').onchange=advise;
    model.onchange=()=>{
      const ai=model.value!=='Conventional';
      $('rerunNative').disabled=stereo||ai;
      if(ai&&$('rerunSize').value==='native')$('rerunSize').value='4k';
      advise();
      $('modelHint').textContent=ai?'Manual Topaz handoff. Choose this model in Topaz, match the requested size and frame count, export FFV1, then Resume. Start with Faithful to avoid duplicate cleanup.':'Cleanup is applied before Lanczos scaling. Faithful leaves grain and detail untouched.';
      $('rerunSubmit').textContent=reuse?'Queue from '+from:ai?'Prepare Topaz handoff':'Queue new render';
    };
    model.onchange();
    $('rerunSample').checked=!!j.sample;
    $('rerunAt').value=j.sample?j.sample_at||0:0;
    $('rerunLength').value=j.sample||300;
    const syncEnd=()=>$('rerunEnd').value=$('rerunAt').valueAsNumber+$('rerunLength').valueAsNumber;
    $('rerunAt').oninput=$('rerunLength').oninput=syncEnd;
    $('rerunEnd').oninput=()=>$('rerunLength').value=$('rerunEnd').valueAsNumber-$('rerunAt').valueAsNumber;
    syncEnd();
    $('rerunSample').onchange=()=>{$('rerunRange').hidden=!$('rerunSample').checked;
      if(!j.recipe)$('recipeRetain').checked=$('rerunSample').checked;
    };
    $('rerunSample').onchange();
    $('rerunSoundRow').hidden=!stereo;
    $('rerunSound').checked=stereo&&!!j.extra_audio;
    const updateStop=()=>{
      const end=order.indexOf($('stageStop').value);
      $('finishSettings').disabled=idx>1||end<1;
      $('hdrSettings').disabled=idx>2||end<2;
      $('motionSettings').disabled=idx>3||end<3;
      $('encodeSettings').disabled=end<4;
      const both=$('stageGrade').options?.[2];
      if(both)both.disabled=end<4||idx>2;
      if(!stereo&&end<4&&$('stageGrade').value==='both'){$('stageGrade').value='hdr';$('stageGrade').onchange()}
    };
    $('stageStop').onchange=updateStop;updateStop();
    const readPicture=()=>{
      const settings={model:model.value,preset:preset.value,two_pass:$('twoPass').checked,topaz_finish:$('stageTopaz').checked};
      for(const k of [...pre,...post])settings[k]=Number(value(k).value);
      return settings;
    };
    $('compareBox').hidden=stereo||!!reuse;
    $('frameTime').value=j.sample_at||0;
    $('frameNote').textContent='Compare a scene with visible texture. This preview excludes HDR and motion changes.';
    $('wipePanel').hidden=true;
    $('frameOutput').innerHTML='<option value="">Current settings</option>'+(m.outputs||[]).filter(o=>o.verified&&!o.is_hdr&&!o.is_dv&&!o.stereo&&!o.is_stereo_eye).map(o=>'<option value="'+esc(o.name)+'">'+esc(o.name)+'</option>').join('');
    $('frameWipe').oninput=()=>{$('frameAfter').style.clipPath='inset(0 '+(100-Number($('frameWipe').value))+'% 0 0)'};
    const compare=$('compareFrame');
    compare.disabled=false;
    compare.onclick=async()=>{
      const current=compare.onclick;
      compare.disabled=true;$('wipePanel').hidden=true;$('frameNote').textContent='Reading source frames…';
      try{
        const data=await api('/api/source-review',{id:m.id,at:Number($('frameTime').value),output:$('frameOutput').value,recipe:readPicture(),resolution:$('rerunSize').value,cadence:$('rerunCadence').value});
        if(compare.onclick!==current)return;
        $('frameBefore').src=data.before;$('frameAfter').src=data.after;$('frameWipe').oninput();$('wipePanel').hidden=false;
        const metrics=Object.entries(data.metrics).map(([k,n])=>k+' '+Number(n).toFixed(2)).join(' · ');
        $('frameNote').textContent=data.label+(metrics?' · Source measurements over up to 12 frames · '+metrics:'')+'. Inspect visually. Scene detail influences these values.';
      }catch(err){if(compare.onclick===current)$('frameNote').textContent=err.message}
      finally{if(compare.onclick===current)compare.disabled=false}
    };
    const submit=$('rerunSubmit');
    submit.onclick=async()=>{
      const single=$('rerunSample').checked;
      const recipe={topaz_finish:$('stageTopaz').checked,staged:true,start:from,stop:$('stageStop').value,rate:$('stageRate').value,method:$('stageMethod').value,layout:$('stageLayout').value,swap:$('stageSwap').checked,model:model.value,preset:preset.value,retain:$('recipeRetain').checked,reuse:reuse?j.id:''};
      Object.assign(recipe,readPicture(),{both:!stereo&&$('stageGrade').value==='both'&&recipe.stop==='encode'});
      const options={recipe,mode:recipe.model==='Conventional'?'free':'topaz',scope:single?'single':'full',resolution:$('rerunSize').value,
        sample:single?$('rerunLength').valueAsNumber:0,sample_at:single?$('rerunAt').valueAsNumber:0,
        hdr_experiment:order.indexOf(recipe.stop)>=2&&$('rerunHDR').checked,hdr_profile:$('rerunProfile').value,
        encoder:$('rerunEncoder').value,cadence:$('rerunCadence').value,skip_greek:true,extra_audio:recipe.stop==='encode'&&stereo&&$('rerunSound').checked};
      if(single&&(!$('rerunLength').checkValidity()||!$('rerunAt').checkValidity())){
        $('rerunError').textContent='Enter a nonnegative start and a duration of 1–3600 seconds.';return;
      }
      if(reuse&&j.sample&&(!single||options.sample_at<j.sample_at||options.sample_at+options.sample>j.sample_at+j.sample)){
        $('rerunError').textContent='Use a range inside the saved sample.';return
      }
      if(!single&&typeof window!=='undefined'&&!window.confirm('Full lossless processing can use terabytes of scratch space. Check free space before continuing.'))return;
      if(!confirmRender(options))return;
      submit.disabled=true;$('rerunError').textContent='';
      try{if(await enqueue('run',[m.id],options))dialog.close()}
      catch(err){$('rerunError').textContent=err.message}
      finally{submit.disabled=false}
    };
    dialog.showModal();
    (reuse?value('sharp'):$('rerunSize')).focus();
  }

  function tree(m,inside=false){
    const mount=$(inside?'planTree':'movieTree');
    const stereo=m.source_3d||m.jobs.some(j=>j.has_pair);
    const leaf=(text,action,path='',tip='')=>'<button type="button" class="twig" data-route="'+action+'" data-path="'+esc(path)+'" data-tip="'+esc(tip||text)+'">'+esc(text)+'</button>';
    const locked=m.source_hdr||m.is_dv||inside&&base;
    const project=projectFor(m.id);
    let links=(project?.members||[]).filter(id=>id!==m.id&&lookup(id)).map(id=>leaf(lookup(id).title,'source',id,'Open this source in Movie inspector')).join('');
    const fork=(title,rows)=>'<div class="fork"><div class="origin">'+esc(title)+'</div><div class="paths">'+rows.map(row=>'<div class="path">'+row+'</div>').join('')+'</div></div>';
    const arrow='<span class="wire" aria-hidden="true">→</span>';
    const paths=[];
    const next=(size,view,form)=>[size,view,form].join('|');
    const card=(title,buttons)=>'<div class="pathTitle">'+esc(title)+'</div>'+arrow+'<div class="choices">'+buttons+'</div>';
    paths.push(card('Original',leaf('Copy video + select tracks','new','native')));
    if(!locked){
      for(const size of ['4k','8k','1080p']){
        if(stereo){
          paths.push(card('3D · '+size.toUpperCase(),leaf('Create 3D MKV','new',next(size,'stereo','half'))));
        }
        paths.push(card('2D · '+size.toUpperCase(),(stereo?['left','right']:['flat']).map(v=>[false,true].map(hdr=>leaf((v==='flat'?'':v+' eye · ')+(hdr?'HDR [Experimental]':'SDR'),'new',next(size,v,'half')+(hdr?'|hdr':''))).join('')).join('')));
      }
    }
    const selectedPair=m.jobs.find(j=>j.id===chosenJob&&j.has_pair&&j.status==='completed');
    if(!inside&&selectedPair)paths.unshift(card('Retained eyes',leaf('Create 3D MKV · choose layout','pack',selectedPair.id)));
    if(!inside&&links)paths.push(card('Other sources',links));
    const planned=inside?lanes.map((b,i)=>{
      const is3d=stereo&&!['left','right'].includes(b.view)&&b.size!=='native';
      const label=b.size==='native'?'Remux':is3d?formats.find(f=>f[0]===b.form)?.[1]:'2D'+(b.view&&b.view!=='flat'?' · '+b.view:'');
      const focus=(name,key)=>leaf(name,'focus',i+'|'+key);
      const colour=b.hdr||m.jobs.some(j=>j.id===b.pair&&j.hdr_experiment&&!j.sdr_eyes)?'HDR':'SDR';
      return '<div class="pathTitle">#'+(i+1)+' · '+esc(b.size.toUpperCase())+'</div>'+arrow+
        (is3d?'<div class="eyeStack">'+focus('Left eye','pair')+focus('Right eye','pair')+'</div>'+arrow:'')+
        (b.size==='native'?'':focus((b.ai?'Topaz · ':'')+colour,'hdr')+arrow)+focus(label,'form')+arrow+leaf('Audio & mux','tracks',i)+arrow+leaf('Verify','review')+arrow+leaf('Subtitles','tracks',i);
    }):[];
    const runs=inside?'':m.jobs.map(j=>leaf((j.id===chosenJob?'✓ ':'')+(j.branch||j.mode)+' · '+(j.resolution||'')+' · '+statusLabel(j.status),'job',j.id,j.id)).join('');
    const html=!inside?filmGraph(m,leaf,links):(inside&&planned.length?fork('Planned outputs',planned):'')+
      '<div class="mapHead">'+(inside?'Add another branch':'Select a route to configure an edition')+'</div>'+
      fork(project?.name||m.title,paths)+(locked?'<p>Protected or finished source · remux only. Select the original MVC source for new stereo renders.</p>':'')+
      (runs?'<div class="mapHead">Inspect a run</div><div class="choices">'+runs+'</div>':'')+
      '<div class="choices">'+(inside?leaf('Select donor tracks','donor')+leaf('Review queue','review'):leaf('Metadata & publication','meta'))+'</div>';
    if(mount.dataset.html===html&&mount.dataset.movie===m.id)return;
    mount.dataset.movie=m.id;
    mount.dataset.html=html;mount.innerHTML=html;
    mount.onchange=ev=>{
      const key=ev.target.dataset.versionKey;
      if(key){versionChoice.set(key,ev.target.value);tree(m)}
    };
    mount.onclick=async ev=>{
      const b=ev.target.closest('[data-route]');if(!b||planBusy)return;
      const a=b.dataset.route,p=b.dataset.path,[x,y,z,h]=p.split('|');
      const jump=node=>{if(!node)return;node.closest('details')?.setAttribute('open','');node.scrollIntoView({block:'center'});node.focus({preventScroll:true});node.animate([{outline:'2px solid #65dfc2'},{outline:'2px solid transparent'}],1400)};
      if(a==='manage'||a==='history'){manageOutputs(lookup(m.id)||m,a==='manage'?p:'');return}
      if(a==='postAI'){await stageAction(m.id,p,'topaz');return}
      if(a==='draft'){await openPlanner();return}
      if(a==='layout'){const j=m.jobs.find(j=>j.id===x);if(j){showSbs(m,j);$('sbsForm').value=y;sbsSize()}return}
      if(a==='remux'){await openPlanner({base:p});jump($('trackRows'));return}
      if(a==='picture'){showUpscale(m,m.jobs.find(j=>j.id===x),y);return}
      if(a==='finish'){showUpscale(m,m.jobs.find(j=>j.id===x),true);return}
      if(a==='upscale'||a==='replan'){
        const j=m.jobs.find(j=>j.id===x);
        if(a==='upscale'&&j?.kind!=='edition'){
          showUpscale(m,j||{});return
        }
        const lane={...blank(['4k','8k','1080p'].includes(j?.resolution)?j.resolution:'4k'),hdr:!!j?.hdr_experiment,form:j?.form||'half',view:j?.view||(stereo?'stereo':'flat')};
        await openPlanner({lane});jump($('lanes').querySelector('[data-k="'+(a==='replan'?'form':'size')+'"]'));return
      }
      if(a==='log'){pageTo('queue');await showQueueLog(p);return}
      if(a==='legacy'){return stageAction(m.id,chosenJob,x==='subs'?'greek':x)}
      if(a==='captions'||a==='playback'){
        const o=m.outputs.find(o=>o.name===p);
        try{if(a==='captions')await captions(m,o);else await launchOutput(m.id,o.job_id,o.name)}catch(err){notice(err.message,'error')}return
      }
      if(a==='pack'){showSbs(m,selectedPair);return}
      if(a==='source'){chosenId=p;chosenJob=null;detail=null;renderDetail();await loadDetail();return}
      if(a==='job'){chosenJob=p;lastConsole='';renderDetail();await loadDetail();notice('Selected '+(m.jobs.find(j=>j.id===p)?.mode||'run')+'. See details and log below.');return}
      if(a==='meta'){try{await editMovie(m.id)}catch(err){notice(err.message,'error')}return}
      if(a==='focus'){const row=$('lanes').children[+x];jump(row?.querySelector('[data-k="'+y+'"]')||row);return}
      if(a==='tracks'){jump($('trackRows'));return}
      if(a==='donor'){jump($('planDonor'));return}
      if(a==='review'){jump($('summaryPlan'));return}
      if(a==='new'){
        if(!inside){await openPlanner();if(!$('planner').open||!lanes.length)return}
        if(base&&x!=='native')return msg('Choose Original as the picture source before adding a render.');
        const lane={...blank(x),form:z||'half',hdr:h==='hdr'};if(y)lane.view=y;
        if(!inside&&lanes.length===1&&!localStorage.getItem(draftKey()))lanes=[lane];else lanes.push(lane);
        drawLanes();drawTracks();jump($('lanes').lastElementChild);msg('Branch '+lanes.length+' selected. Review the picture, tracks and output before queueing.')
      }
    }
  }
  const blank=size=>({size,form:'half',hdr:false,profile:'conservative',ai:false,encoder:$('encoder').value||'x265',pair:'',swap:false});
  const draftKey=()=> 'cinema-plan-v1-'+pm.id;
  function msg(s){$('planNote').textContent=s;}
  async function handlePlan(fn){
    if(planBusy)return;
    planBusy=true;for(const id of ['queuePlan','planBase','planDonor','anchor','guide','donorIndex','analyseSync','addTrack','exportTrack','planAddAudio'])$(id).disabled=true;msg('Working…');
    try{await fn();}catch(e){msg(e.message);}finally{planBusy=false;for(const id of ['queuePlan','planBase','planDonor','anchor','guide','donorIndex','analyseSync','addTrack','exportTrack','planAddAudio'])$(id).disabled=false;}
  }
  function drawLanes(){
    const pairs=pm.jobs.filter(j=>j.has_pair&&!j.sample&&j.status==='completed');
    const stereo=!!pm.source_3d||!!pairs.length;
    const locked=!!base||pm.source_hdr||pm.is_dv;
    $('lanes').innerHTML=lanes.map((b,i)=>{
      const sel=(k,name,list)=>`<label>${name}<select class="field" data-k="${k}">${opts(list,b[k])}</select></label>`;
      const tick=(k,name)=>`<label><input type="checkbox" data-k="${k}" ${b[k]?'checked':''}/> ${name}</label>`;
      return `<div class="lane" data-i="${i}"><strong>#${i+1} · ${sizes.find(a=>a[0]===b.size)[1]}</strong>${b.size==='native'?'<span class="ready">Video stream copy</span>':
        sel('size','Output',sizes.slice(1))+(stereo?sel('pair','Picture input',[['','From original'],...pairs.map(j=>[j.id,(j.eye_width||'?')+' px · '+(j.sdr_eyes?'SDR':j.hdr_experiment?'HDR':'eyes')+' · '+j.id])]):'')+
        (b.pair?'<span class="reuse">Reuse eyes</span>':tick('ai','Topaz'))+
        sel('encoder','Encoder',[['x265','x265'],['nvenc','NVENC']])+tick('hdr','Expand to HDR')+
        (b.hdr?sel('profile','HDR profile',[['conservative','250 nits'],['balanced','400 nits'],['aggressive','600 nits']]):'')+
        (stereo?sel('view','View',[['stereo','3D · both eyes'],['left','2D · left eye'],['right','2D · right eye']]):'')+
        (stereo&&(!b.view||b.view==='stereo')&&b.size==='4k'?sel('reference','UHD detail · experimental',[['','Off'],...movies.filter(m=>m.id!==pm.id&&!m.source_3d).map(m=>[m.id,m.title+' · '+m.folder])]):'')+
        (b.reference?'<label>Reference delay (ms)<input class="field" type="number" min="-2000" max="2000" data-k="reference_ms" value="'+Number(b.reference_ms||0)+'"></label>'+tick('preview','10s test · retained SDR pair and source audio only')+(b.preview?'<label>Start (s)<input type="number" min="0" class="field" data-k="preview_start" value="'+Number(b.preview_start||0)+'"></label>':''):'')+
        (stereo&&(!b.view||b.view==='stereo')?sel('form','3D output',formats)+tick('swap','Swap eyes'):'')}
        ${b.size==='8k'&&/^(full|seq)/.test(b.form)?'<span class="muted">8K input · reduced to 4K per eye for this layout</span>':''}
        <button class="btn btn-subtle" data-drop="${i}">Remove</button></div>`;
    }).join('');
    tree(pm,true);
    $('moreBranches').innerHTML=sizes.filter(([k])=>!locked||k==='native').map(([k,n])=>`<button class="btn btn-outline" data-size="${k}">+ ${n}</button>`).join('')+'<span class="muted">Add a size twice for separate SDR and HDR editions.</span>';
    summary();
  }
  function summary(){
    const n=(k,i)=>rows.filter(r=>r.kind===k&&!r.omit&&!r.exclude?.includes(i)).length;
    $('summaryPlan').innerHTML=lanes.map((b,i)=>`<div class="flowline"><strong>${i+1} · ${esc(b.size.toUpperCase())}</strong> → ${b.pair?'Retained pair':b.size==='native'?'Copy':b.ai?'Topaz handoff':'Render'} ${b.hdr?'→ HDR':''} ${b.size!=='native'&&(pm.source_3d||b.pair)?['left','right'].includes(b.view)?'→ 2D '+b.view:'→ '+(b.reference?'UHD detail '+(b.preview?'sample ':''):'')+esc(formats.find(a=>a[0]===b.form)?.[1]):''} → <span class="ready">${n('audio',i)} audio · ${n('subtitle',i)} subtitles</span> → MKV → Verify</div>`).join('')||'Add a branch above.';
    $('queuePlan').textContent='Queue '+lanes.length+' edition'+(lanes.length===1?'':'s');
  }
  function drawTracks(){
    $('trackRows').innerHTML=rows.map((r,i)=>{
      const cb=(k,n)=>`<label><input type="checkbox" data-k="${k}" ${r[k]?'checked':''}/> ${n}</label>`;
      return `<div class="trow" data-i="${i}"><label><input type="checkbox" data-k="include" ${r.omit?'':'checked'}/> ${esc(r.kind)} · ${esc(r.codec)} ${r.asset?'<span class="ready">Ready</span>':r.donor?'· Donor '+esc(lookup(r.donor)?.title||'')+' · '+(r.auto_sync?'auto sync':Number(r.offset)+' ms'):'#'+(r.index+1)}</label><input class="field" list="codes" data-k="lang" maxlength="3" aria-label="Language code" value="${esc(r.lang)}"/><input class="field title" data-k="title" placeholder="Track title" aria-label="Track title" value="${esc(r.title)}"/>${cb('default','Default')}${r.kind==='subtitle'?cb('forced','Forced'):''}${r.asset?cb('stereo','Stereo'):''}${lanes.length>1?'<span class="muted">Editions</span>'+lanes.map((b,k)=>`<label data-tip="${esc(b.size)} ${b.hdr?'HDR':'Original colour'}"><input type="checkbox" data-k="edition" data-num="${k}" ${r.exclude?.includes(k)?'':'checked'}/> #${k+1}</label>`).join(''):''}</div>`;
    }).join('');
    summary();
  }
  $('lanes').onchange=e=>{
    const b=lanes[e.target.closest('[data-i]').dataset.i];
    b[e.target.dataset.k]=e.target.type==='checkbox'?e.target.checked:e.target.value;
    if(e.target.type==='number')return;
    if(e.target.dataset.k==='size'){b.pair='';b.reference=''}
    if(['left','right'].includes(b.view)){b.form='half';b.swap=false;b.reference=''}
    if(!b.reference)b.preview=false;
    if(b.pair){
      b.ai=false;
      const pair=pm.jobs.find(j=>j.id===b.pair);
      if(pair?.hdr_experiment&&!pair.sdr_eyes){b.hdr=false;msg('HDR pair selected. PQ will be preserved. For SDR output select SDR eyes or render from the original.');}
    }

    drawLanes();
  };
  $('lanes').onclick=e=>{if(e.target.dataset.drop!=null){const idx=+e.target.dataset.drop;lanes.splice(idx,1);
      for(const r of rows)r.exclude=lanes.length<2?[]:(r.exclude||[]).filter(k=>k!==idx).map(k=>k>idx?k-1:k);
      drawLanes();drawTracks();}};
  $('moreBranches').onclick=e=>{if(e.target.dataset.size){lanes.push(blank(e.target.dataset.size));drawLanes();drawTracks();}};
  $('trackRows').oninput=e=>{
    const k=e.target.dataset.k,r=rows[e.target.closest('[data-i]').dataset.i];
    if(k==='edition'){
      const items=new Set(r.exclude||[]);const idx=+e.target.dataset.num;
      if(e.target.checked)items.delete(idx);else items.add(idx);r.exclude=[...items];
    }else if(k==='include')r.omit=!e.target.checked;
    else r[k]=e.target.type==='checkbox'?e.target.checked:e.target.value;
    if(k==='default'&&r.default){for(const x of rows)if(x!==r&&x.kind===r.kind)x.default=false;drawTracks();}
    summary();
  };
  async function loadBase(saved){
    base=$('planBase').value;
    $('planDonor').value='';donorTracks=[];$('donorIndex').innerHTML='';$('donorIndex').onchange();$('cutCheck').checked=false;
    const inv=await plans('inventory',{base});
    lanes=saved?.lanes||[blank(base||pm.source_hdr||pm.is_dv?'native':'4k')];
    rows=saved?.rows||inv.tracks;
    drawTracks();drawLanes();msg(saved&&!saved.fresh?'Saved draft loaded. Review tracks before queueing.':'');
  }
  $('planBase').onchange=()=>handlePlan(async()=>{try{await loadBase();}catch(e){rows=[];lanes=[];drawLanes();drawTracks();throw e;}});
  $('savePlan').onclick=()=>{try{localStorage.setItem(draftKey(),JSON.stringify({base,rows,lanes}));tree(pm);msg('Saved for this film in this browser.');}catch(e){msg(e.message);}};
  async function openPlanner(request=null){
    if(planBusy||!lookup(chosenId))return;
    pm=lookup(chosenId);
    const project=projectFor(pm.id);
    base='';$('planTitle').textContent=(project?project.name+' / ':'')+pm.title;
    $('linkedSources').innerHTML=(project?'Also queue native copies with their original tracks · ':'')+(project?.members||[]).filter(id=>id!==pm.id&&lookup(id)).map(id=>'<label><input type="checkbox" name="linked" value="'+esc(id)+'"/> '+esc(lookup(id).title)+(lookup(id).source_3d?' · 3D':' · 2D')+'</label>').join('');
    for(const id of ['anchor','guide','syncReport'])$(id).innerHTML='';
    $('autoSync').checked=false;$('donorOffset').value=0;
    rows=[];lanes=[];donorTracks=[];drawLanes();drawTracks();
    for(const k of ['newTrack','timingRef','donorIndex','extractSource'])$(k).value='';
    $('cutCheck').checked=false;$('newLanguage').value='ell';
    $('donorIndex').innerHTML='';$('extractSource').innerHTML='';
    $('planDonor').innerHTML=opts([['','Select donor'],...movies.filter(m=>m.id!==pm.id).map(m=>[m.id,(project?.members.includes(m.id)?'Project · ':'')+m.title+' · '+m.folder])],'');
    const targets=[['','Original · '+pm.title],...pm.outputs.filter(o=>o.verified&&!o.sample&&!o.is_stereo_eye&&!o.video_only).map(o=>[o.name,o.name])];
    let saved;
    try{saved=JSON.parse(localStorage.getItem(draftKey()));}catch{}
    if(request?.base||request?.lane)saved={base:request.base||'',lanes:[request.lane||blank('native')],fresh:true};
    if(!targets.some(t=>t[0]===saved?.base))saved=null;
    $('planBase').innerHTML=opts(targets,saved?.base||'');
    $('planner').showModal();
    await handlePlan(async()=>{
      await loadBase(saved);
      const inv=await api('/api/subtitles',{action:'tracks',movie_id:pm.id});
      $('extractSource').innerHTML=opts(inv.tracks.filter(t=>t.supported).map(t=>[String(t.index),'#'+t.index+' · '+t.lang+' · '+t.codec+' '+t.title]),'');
    });
  }
  $('openPlanner').onclick=openPlanner;
  $('resetDraft').onclick=()=>handlePlan(async()=>{localStorage.removeItem(draftKey());await loadBase();});
  $('exportTrack').onclick=()=>handlePlan(async()=>{
    if(!$('extractSource').value)throw Error('Choose a supported subtitle track.');
    msg('Extracting subtitles. PGS conversion may take several minutes.');
    const r=await api('/api/subtitles',{action:'extract',movie_id:pm.id,index:+$('extractSource').value,ocr_lang:$('ocrLang').value});
    const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([r.text],{type:'application/x-subrip;charset=utf-8'}));a.download=pm.title+'.'+$('extractSource').value+'.srt';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),30000);msg(r.cues+' cues downloaded. Check spelling and timing before translating.');
  });
  $('addTrack').onclick=()=>handlePlan(async()=>{
    const text=await readSrt('newTrack'),reference=$('timingRef').files.length?await readSrt('timingRef'):null;
    const key=$('newLanguage').value.toLowerCase().trim();
    if(!/^[a-z]{3}$/.test(key))throw Error('Use a three-letter language code.');
    const r=await plans('asset',{text,reference});
    rows.push({asset:r.asset,kind:'subtitle',lang:key,title:key==='ell'?'Greek':lang(key),codec:'SRT',default:false,forced:false});
    drawTracks();msg(r.cues+' cues ready. Tracks are embedded during assembly.');$('newTrack').value='';
  });
  $('planDonor').onchange=()=>handlePlan(async()=>{
    $('cutCheck').checked=false;donorTracks=[];$('donorIndex').innerHTML='';
    const id=$('planDonor').value;
    $('autoSync').checked=false;$('syncReport').textContent='';$('donorOffset').value=0;
    if(id)donorTracks=(await plans('inventory',{movie_id:id})).tracks;
    $('donorIndex').innerHTML=opts(donorTracks.map((t,i)=>[String(i),t.kind+' · '+t.lang+' · '+(t.kind==='audio'?lookup(id)?.meta?.audio?.[t.index]?.label||t.codec:t.codec)+' '+t.title]),'');$('donorIndex').onchange();msg('');
  });
  $('donorIndex').onchange=()=>{
    const r=donorTracks[+$('donorIndex').value];
    const sounds=list=>list.filter(t=>t.kind==='audio'&&!t.donor).map(t=>[String(t.index),'#'+(t.index+1)+' '+t.lang+' '+t.codec+' '+t.title]);
    $('anchor').innerHTML=opts(sounds(rows),'');$('guide').innerHTML=opts(sounds(donorTracks),String(r?.kind==='audio'?r.index:0));
    $('autoSync').checked=false;$('donorOffset').value=0;$('syncReport').textContent='';
  };
  $('anchor').onchange=$('guide').onchange=()=>{$('syncReport').textContent='';$('donorOffset').value=0;$('autoSync').checked=false};
  $('analyseSync').onclick=()=>handlePlan(async()=>{
    if(!$('anchor').value||!$('guide').value)throw Error('Choose both soundtracks.');
    const donor=$('planDonor').value;
    $('donorOffset').value=0;$('autoSync').checked=false;
    const r=await plans('sync',{base,donor,a:+$('anchor').value,b:+$('guide').value});
    $('syncReport').textContent=r.status+' · confidence '+r.confidence+'% · spread '+r.spread+' ms · drift '+r.drift+' ms/hour\n'+r.points.map(p=>Math.round(p.time)+'s → '+(p.reliable?p.offset+' ms':'uncertain')).join(' · ');
    if(r.auto){$('donorOffset').value=r.offset;$('autoSync').checked=true}
    msg(r.auto?'Suggested offset '+r.offset+' ms. Add the track to keep this choice.':'No automatic correction. Inspect the releases before adding tracks.');
  });
  $('planAddAudio').onclick=()=>{
    const r=donorTracks[+$('donorIndex').value];if(!r)return msg('Select a donor and track.');
    rows.push({...r,donor:$('planDonor').value,offset:+$('donorOffset').value,auto_sync:$('autoSync').checked,anchor:+$('anchor').value,guide:+$('guide').value,default:false});drawTracks();msg('Donor added. Confirm matching cuts before queueing.');
  };
  $('queuePlan').onclick=()=>handlePlan(async()=>{
    if(!lanes.length)throw Error('Add an edition.');
    if($('newTrack').files.length)throw Error('Validate and add the chosen SRT first.');
    if(lanes.some(b=>b.hdr)&&!window.confirm('Queue experimental HDR expansion for the selected full movies?'))return msg('No editions queued.');
    const r=await plans('queue',{base,remux_members:[...document.querySelectorAll('input[name="linked"]:checked')].map(e=>e.value),tracks:rows.filter(t=>!t.omit),branches:lanes,same_cut:$('cutCheck').checked});
    $('planner').close();await refresh();pageTo('queue');notice(r.count+' editions queued.');
  });
  function branchProgress(t){
    if(t.action==='sbs'&&t.status==='running'){
      const p=t.packing||{},n=p.overall_percent;
      if(n==null)return '<div class="flowline"><progress></progress> '+esc(p.stage||'Preparing 3D MKV')+'</div>';
      return '<div class="flowline"><progress max="100" value="'+Number(n)+'"></progress> '+esc(n)+'% encoded · '+fmt(p.frame)+' / '+fmt(p.total)+' frames · '+(p.fps?esc(p.fps)+' fps · ':'')+(p.speed?esc(p.speed)+' · ':'')+(p.eta_seconds==null?'Estimating time…':'Encode ETA '+clock(p.eta_seconds))+'</div>';
    }
    if(t.action!=='edition'&&!(['greek','publish'].includes(t.action)&&t.status==='running'))return '';
    if(['failed','cancelled','waiting','interrupted'].includes(t.status))return `<button class="btn btn-outline" data-retrybranch="${esc(t.id)}">${t.status==='waiting'?'Check exports':'Retry branch'}</button>`;
    if(t.status!=='running')return '';
    const p=state.active_progress||{},n=p.overall_percent;
    return `<div class="flowline">${esc(p.stage||'Starting')} ${n==null?'':'<progress max="100" value="'+Number(n)+'"></progress> '+n+'%'} ${esc(p.speed||'')} ${p.eta_seconds!=null?duration(p.eta_seconds):''}</div>`;
  }
  document.addEventListener('click',async e=>{
    if(!e.target.dataset.retrybranch)return;
    try{await api('/api/queue',{action:'retry_edition',id:e.target.dataset.retrybranch});await refresh();}catch(err){notice(err.message,'error');}
  });

  const subApi=(action,extra={})=>api('/api/subtitles',{action,movie_id:subtitleJob.movie_ids[0],...extra});
  function resetCheck(){
    $('confirmGreek').disabled=true;
    $('validationStatus').textContent=subtitleJob?.english?'The Greek cue count and timestamps must match the English reference.':'No reference loaded. Only format, Greek text and duration can be checked.';
  }
  async function readSrt(input){
    const f=$(input).files[0];
    if(!f||!f.name.toLowerCase().endsWith('.srt')||f.size>4194304)throw Error('Choose a UTF-8 SRT up to 4 MiB.');
    return new TextDecoder('utf-8',{fatal:true}).decode(await f.arrayBuffer());
  }
  function changeTrack(){
    subtitleJob.english=null;$('downloadEnglish').disabled=true;$('referenceFile').value='';
    const track=subtitleJob.tracks?.find(t=>String(t.index)===$('englishTrack').value);
    const pgs=track?.codec==='hdmv_pgs_subtitle';
    $('extractEnglish').disabled=!track?.supported||(pgs&&!subtitleJob.ocr);
    $('extractEnglish').textContent=pgs?'Convert PGS to SRT':'Extract English SRT';
    $('extractStatus').textContent=!track?.supported?'No supported track selected. You can load an existing English SRT.':
      pgs&&!subtitleJob.ocr?'Configure Tesseract with English data in Advanced executable paths.':
      pgs?'Local English OCR can take several minutes. Review the text before translating.':'Extract the dialogue, translate it and keep all timestamps.';
    resetCheck();
  }
  $('englishTrack').onchange=changeTrack;
  $('subTarget').onchange=()=>{
    const job=subtitleJob.jobs.find(j=>j.id===$('subTarget').value);
    subtitleJob.job_id=job?.id||'original';
    $('subtitleTarget').textContent=!job?'Create a new MKV from the original without re-encoding.':job.status==='await_greek'?'Embedding resumes this paused processing job.':job.has_playback?'Create subtitled copies of the playback MKVs.':job.mvc_detected?'Create a new original-resolution MVC copy.':'Create subtitled copies of the finished outputs without re-encoding.';
    $('confirmGreek').textContent=job?.status==='await_greek'?'Upload and resume':'Embed Greek subtitles';
    $('defaultGreek').checked=false;
  };
  async function openSubtitles(movie,run){
    if(!movie)return;
    const jobs=movie.jobs.filter(j=>['pipeline','sbs'].includes(j.kind)&&!j.sample&&(j.status==='await_greek'||(j.status==='completed'&&j.greek_status==='skipped_by_user')));
    const ctx=subtitleJob={movie_ids:[movie.id],jobs,title:movie.title,tracks:[]};
    $('subTitle').textContent=movie.title;
    $('subTarget').innerHTML='<option value="original">Original film · new copy</option>'+jobs.map(j=>`<option value="${esc(j.id)}">${esc(j.id)} · ${j.has_playback?'Combined 3D':esc(j.resolution)} · ${j.hdr_experiment?'HDR':'SDR / original'} · ${esc(statusLabel(j.status))}</option>`).join('');
    $('subTarget').value=jobs.some(j=>j.id===run)?run:'original';$('subTarget').onchange();
    $('greekFile').value='';$('cleanGreek').checked=true;$('englishTrack').innerHTML='';changeTrack();
    $('extractStatus').textContent='Reading subtitle tracks…';$('greekDialog').showModal();
    try{
      const data=await subApi('tracks');
      if(ctx!==subtitleJob)return;
      ctx.ocr=data.ocr;ctx.tracks=data.tracks;
      $('englishTrack').innerHTML=(data.tracks.some(t=>t.english&&t.supported)?'':'<option value="">Select a track manually</option>')+data.tracks.map(t=>`<option value="${t.index}" ${t.supported?'':'disabled'}>#${t.index} · ${esc(t.lang)} · ${esc(t.title||t.codec)} · ${t.codec==='hdmv_pgs_subtitle'?'PGS':esc(t.codec)}${t.forced?' · Forced':''}</option>`).join('');
      if(!ctx.english)changeTrack();
    }catch(err){if(ctx===subtitleJob)$('extractStatus').textContent=err.message;}
  }
  $('openSubs').onclick=()=>openSubtitles(lookup(chosenId),chosenJob);
  $('extractEnglish').onclick=async()=>{
    const ctx=subtitleJob;
    changeTrack();$('extractStatus').textContent='Extracting…';
    const lock=busy=>{for(const id of ['extractEnglish','englishTrack','referenceFile','validateGreek'])$(id).disabled=busy;};
    lock(true);
    const timer=setInterval(async()=>{try{const p=await subApi('progress');if(ctx===subtitleJob&&p.message&&$('extractEnglish').disabled)$('extractStatus').textContent=p.message;}catch{}},1500);
    try{
      const r=await subApi('extract',{index:Number($('englishTrack').value)});
      if(ctx!==subtitleJob)return;
      ctx.english=r.text;
      $('extractStatus').textContent=`${r.cues} cues ready. ${r.ocr?'Review OCR text and timing. '+r.review+' cues flagged.':''}`;
      $('downloadEnglish').disabled=false;
    }catch(e){if(ctx===subtitleJob)$('extractStatus').textContent=e.message;}
    finally{clearInterval(timer);if(ctx===subtitleJob){lock(false);resetCheck();}}
  };
  $('greekDialog').addEventListener('cancel',e=>{if($('englishTrack').disabled)e.preventDefault();});
  $('downloadEnglish').onclick=()=>{
    const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([subtitleJob.english],{type:'application/x-subrip;charset=utf-8'}));
    a.download=subtitleJob.title+'.en.srt';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),30000);
  };
  $('referenceFile').onchange=async()=>{
    const ctx=subtitleJob;ctx.english=null;resetCheck();$('downloadEnglish').disabled=true;
    try{ctx.english=await readSrt('referenceFile');$('extractStatus').textContent='Saved English reference loaded.';resetCheck();}
    catch(e){$('extractStatus').textContent=e.message;}
  };
  $('greekFile').onchange=resetCheck;
  $('validateGreek').onclick=async()=>{
    const ctx=subtitleJob;resetCheck();
    try{
      const srt=await readSrt('greekFile');
      const r=await subApi('check',{srt,english:ctx.english});
      if(ctx!==subtitleJob)return;
      $('validationStatus').textContent=r.cues+(r.matched?' cues · every timestamp matches.':' cues · format checked only. No English comparison.');
      $('confirmGreek').disabled=false;
    }catch(e){$('validationStatus').textContent=e.message;}
  };
  $('confirmGreek').onclick=async()=>{
    try{
      const ctx=subtitleJob,srt=await readSrt('greekFile');
      if(!ctx.english&&!window.confirm('No English reference loaded. Embed without comparing cue times?'))return;
      await utility($('confirmGreek'),$('greekDialog'),{action:'greek',movie_ids:ctx.movie_ids,job_id:ctx.job_id,english:ctx.english,srt,default:$('defaultGreek').checked,cleanup:$('cleanGreek').checked});
    }catch(err){window.alert(err.message);}
  };
  document.addEventListener('click',async e=>{
    if(e.target.closest('[data-close]')){if(e.target.closest('#greekDialog')&&$('englishTrack').disabled)return window.alert('Please wait for extraction to finish.');e.target.closest('dialog').close();return;}
    const node=e.target.closest('[data-stage]');
    if(!node)return;
    const {film,run,stage}=node.dataset;return stageAction(film,run,stage);
  });
  async function stageAction(film,run,stage){
    const movie=lookup(film),j=movie?.jobs.find(x=>x.id===run);
    if(!j)return notice('Select the movie and job again.','warning');
    if(stage==='plan'){await openPlanner();return;}
    if(stage==='sbs'){showSbs(movie,j);return;}
    if(stage==='greek'){
      await openSubtitles(movie,run);
    }else if(stage==='topaz'){
      if(window.confirm('Prepare a manual Topaz handoff for '+movie.title+'?')){
        try{await enqueue('topaz_prepare',[film],{job_id:run});}catch(err){notice(err.message,'error');}
      }
    }else if(stage==='hdr'){
      selected=new Set([film]);renderLibrary();$('mode').value='free';$('mode').onchange();
      $('scope').value=j.sample?'single':'full';
      if(j.sample){$('sample').value=j.sample;$('sampleAt').value=clock(j.sample_at);}
      $('resolution').value=j.resolution||'4k';$('hdrExperiment').checked=true;$('hdrExperiment').onchange();
      updateScope();$('runOptions').scrollIntoView({block:'center'});
      notice('HDR selected for '+movie.title+'. Review settings before starting the new render.');
    }
  }

  let credential='',catalogMid='',catalogArt={},editing=null;
  const cat=(action,body={})=>api('/api/catalogue',{action,...body});
  const catMsg=t=>$('catMessage').textContent=t;
  const go=fn=>async()=>{try{catMsg('Working…');await fn()}catch(err){catMsg(err.message)}};
  const item=(k,title,v='',choices=null)=>'<label>'+esc(title)+(choices?'<select class="field" id="cat_'+k+'">'+opts(choices.map(t=>[t,t]),String(v))+'</select>':'<input class="field" id="cat_'+k+'" value="'+esc(v||'')+'"/>')+'</label>';
  const flag=(k,label,v)=>'<label><input id="cat_'+k+'" type="checkbox" '+(v?'checked':'')+'> '+label+'</label>';
  const val=k=>$('cat_'+k).value;
  const fields=()=>Object.fromEntries([...$('catBody').querySelectorAll('[id^="cat_"]')].map(e=>[e.id.slice(4),e.type==='checkbox'?e.checked:e.value]));
  const button=(id,t)=>'<button class="btn btn-outline" id="'+id+'">'+t+'</button>';
  function showCat(heading,body){
    $('catHeading').textContent=heading;$('catBody').innerHTML=body;catMsg('');
    if(!$('catalog').open)$('catalog').showModal();$('catalog').scrollTop=0;
  }
  $('catClose').onclick=()=>$('catalog').close();
  const ratings=['Unrated','U','PG','12A','12','15','18','R18'];
  const devices=['Titan','TV','Tablet'];
  function policy(d){
    return '<h3>Private parental review</h3><div class="catgrid">'+item('decision','Child access',d.decision,['Review','Approved','Blocked'])+item('child','Child friendly',d.child,['Unknown','Yes','No'])+item('minimum','Minimum age',d.minimum)+item('notes','Parent notes',d.notes)+['threat','violence','languageAdvice','sexual'].map((k,i)=>item(k,['Threat / scares','Violence','Language','Sexual content'][i],d[k],['Unknown','None','Mild','Moderate','Strong'])).join('')+flag('supervision','Adult supervision only',d.supervision)+flag('family','Include in Family if eligible',d.family)+flag('guests','Allow for guests',d.guests)+flag('trailerApproved','Trailer reviewed separately',d.trailerApproved)+'</div><p>Review follows automatic ratings. Blocked, supervision, minimum age and Child friendly = No override approval. Unrated films require explicit approval.</p>';
  }
  async function editMovie(mid,selection){
    catalogMid=mid;editing=null;
    const r=await cat('load',{mid}),list=r.editions||[],current=list.find(e=>e.id===selection);
    const d=current?current.fields:r.fields;catalogArt=current?{}:{poster:d.poster,fanart:d.fanart};
    const chooser='<label>Editing<select class="field" id="editTarget">'+opts([['','Movie defaults · '+list.filter(e=>e.linked).length+' linked'],...list.map(e=>[e.id,(e.linked?'Linked · ':'Independent · ')+e.file])],current?.id||'')+'</select></label>';
    const existing='<p>'+(current?.linked?'Following movie defaults. Editing shared details or permissions here makes this edition independent.':'Independent review. Link only if you have checked this is the same cut.')+' Changing the cut resets access for review. Re-embedding requires a full temporary copy.</p><div class="bulk-actions">'+(current?.linked?button('unlinkCat','Keep independent'):button('followCat','Use movie defaults'))+button('updateCat','Update existing edition')+button('hashCat','Verify integrity')+button('embedCat','Re-embed saved MKV tags')+'</div>';
    showCat(lookup(mid).title,chooser+'<div class="catgrid">'+Object.entries({title:'Movie title',year:'Year',tmdb:'TMDB ID',imdb:'IMDb ID',original:'Original title',director:'Director',collection:'Collection',genres:'Genres',language:'Original language',plot:'Synopsis',us:'US rating',cut:'Cut',edition:'Edition name',model:'Topaz model',playback:'Playback profile',automation:'Automation preset'}).map(([k,n])=>item(k,n,d[k])).join('')+item('rating','UK · BBFC',d.rating,ratings)+'</div>'+button('lookupMeta','Look up on TMDB')+'<div id="hits"></div><p>This product uses the TMDB API but is not endorsed or certified by TMDB. Check classification against the exact cut.</p>'+policy(d)+(current?existing:'<p>Movie defaults apply to verified same-cut derivatives and linked editions. Independent editions retain their own reviews. Select a filename above to edit one edition.</p><div class="bulk-actions">'+button('saveCat','Save movie defaults')+'</div><h3>Publish a new copy</h3><select class="field" id="catTarget">'+opts([['','Original'],...r.outputs.map(n=>[n,n])],'')+'</select><label><input id="followNew" type="checkbox" '+(d._inherit?'checked':'')+'> Follow saved movie defaults for the same cut</label><p>For a different cut, uncheck this option and review separately. Publishing writes a full library copy.</p><div class="bulk-actions">'+button('publishCat','Publish new edition')+'</div>'));
    $('editTarget').onchange=go(()=>editMovie(mid,$('editTarget').value));
    if(current){
      const ref={mid,id:current.id,revision:current.revision};
      const linkButton=current.linked?'unlinkCat':'followCat';
      $(linkButton).onclick=go(async()=>{
        const question=current.linked?'Keep the current saved rating and permissions independent of future movie changes?':'Confirm this is the same cut as '+r.fields.title+' ('+r.fields.cut+'). Replace this edition’s shared metadata and permissions with saved movie defaults?';
        if(!confirm(question+' Unsaved edits will be discarded.'))return catMsg('Cancelled.');
        await cat(current.linked?'unlink':'follow',{...ref,defaultsRevision:r.defaultsRevision,confirmed:true});
        await refresh();await editMovie(mid,current.id);
      });
      $('updateCat').onclick=go(async()=>{
        const result=await cat('update',{...ref,fields:fields(),...catalogArt});
        $('catalog').close();await refresh();
        notice(result.warnings?.length?'Saved. Artwork unavailable for '+result.warnings.join(', '):result.review?'Cut changed. Review required.':result.linked?'Edition updated. Still linked.':'Independent edition updated. Movie unchanged.');
      });
      for(const [key,a] of [['embedCat','reembed'],['hashCat','verify']])$(key).onclick=go(async()=>{
        if(!confirm((a==='reembed'?'Rewrite the MKV using saved tags? This requires a temporary full copy.':'Read the whole file to verify integrity?')+' Unsaved form edits will be discarded.'))return catMsg('Cancelled.');
        await cat(a,ref);$('catalog').close();await refresh();pageTo('queue');
      });
    }
    if(!current){
      $('followNew').onchange=()=>{
        if($('followNew').checked)return editMovie(mid,'');
        for(const k of ['family','guests','trailerApproved'])$('cat_'+k).checked=false;
        $('cat_decision').value='Blocked';$('cat_rating').value='Unrated';
        catMsg('Review the selected edition separately before publishing.');
      };
      $('catTarget').onchange=()=>{if(!$('followNew').checked)$('followNew').onchange()};
      $('cat_cut').onchange=()=>{
        if(val('cut').trim().toLowerCase()!==(d.cut||'').trim().toLowerCase()){
          $('followNew').checked=false;$('followNew').onchange();
        }
      };
    }
    async function find(id){
      const res=await cat('lookup',{title:val('title'),year:val('year'),tmdb:id});
      if(res.matches){$('hits').innerHTML=res.matches.map(x=>'<button class="btn btn-outline" data-match="'+x.id+'">'+esc(x.title+' '+x.year)+'</button>').join('');catMsg('Select the matching film.');return}
      for(const [k,v] of Object.entries(res))if($('cat_'+k))$('cat_'+k).value=v||'';
      catalogArt={poster:res.poster,fanart:res.fanart};$('hits').innerHTML='';catMsg('UK release ratings found · '+(res.suggestions.join(', ')||'none')+'. Check this specific edition.');
    }
    $('lookupMeta').onclick=go(()=>find(val('tmdb')));
    $('hits').onclick=e=>{if(e.target.dataset.match)go(()=>find(e.target.dataset.match))()};
    if(current)return;
    for(const [key,a] of [['saveCat','save'],['publishCat','publish']])$(key).onclick=go(async()=>{
      if(a==='publish'&&!confirm('Publish this exact edition with the displayed classification and permissions?'))return catMsg('Cancelled.');
      if(a==='save'&&list.some(e=>e.linked)&&!confirm('Update all linked editions for this cut? Other cuts will keep their existing reviews and become independent.'))return catMsg('Cancelled.');
      const result=await cat(a,{mid,fields:fields(),...catalogArt,target:$('catTarget').value,inherit:$('followNew').checked,defaultsRevision:r.defaultsRevision});
      $('catalog').close();await refresh();
      if(a==='publish')pageTo('queue');
      else notice('Movie defaults saved · '+result.updated+' linked editions updated · '+result.detached+' detached.');
    });
  }
  async function playbackSettings(){
    const result=await cat('playback'), d=result.routing;
    showCat('Playback profiles',`
      <p>Applies to Studio samples and Watch on this PC. Changing this setting leaves your masters and queue untouched.</p>
      <div class="catgrid">
      <label>Playback system<select class="field" id="routeProfile">${opts(Object.entries(result.profiles).map(([k,v])=>[k,v[0]]),d.profile)}</select></label>
      <label id="customPolicy">Custom HDR handling<select class="field" id="routeCustom">${opts([['tone','PC tone mapping'],['pass','HDR passthrough']],d.custom||'pass')}</select></label>
      </div>
      <div id="routePreview" aria-live="polite"></div>
      <div id="routePlayers">
      <p>Choose independently configured MPC players. The launcher selects an executable. It cannot change or verify madVR settings. Two copies sharing the same madVR configuration will share its HDR policy.</p>
      <div id="tonePath">${item('tone','PC tone mapping · MPC executable',d.tone)}<p>madVR → HDR → tone map HDR using pixel shaders. Leave HDR output unchecked and Windows HDR off. Use Side by Side on the Titan for SBS.</p></div>
      <div id="passPath">${item('pass','HDR passthrough · MPC executable',d.pass)}<p>Use an independent renderer configured for HDR passthrough. With Envy, verify PQ input and calibrated SDR output before enabling Titan 3D.</p></div>
      <p>Family player · ${esc(result.player||'Not configured')}</p>
      ${flag('automation','Send Home Assistant start and stop events',d.automation)}
      <p>${result.webhook?'Webhook file present.':'Optional setup · see PLAYBACK-PROFILES.md for the local webhook file.'}</p>
      </div>${button('saveRouting','Save playback profile')}`);
    const refreshRoute=()=>{
      const p=$('routeProfile').value;
      const route=p==='future'?$('routeCustom').value:result.profiles[p][1];
      $('customPolicy').hidden=p!=='future';
      $('routePlayers').hidden=p==='legacy';
      $('tonePath').hidden=route!=='tone'&&p!=='native';
      $('passPath').hidden=route!=='pass';
      const target=p==='envy'?'Envy tone mapping':route==='tone'?'PC tone mapping → SDR':'HDR passthrough';
      $('routePreview').innerHTML=p==='legacy'?'<p>Studio uses Windows file associations. Watch uses the Family player.</p>':
        '<h3>Expected output</h3>'+[['SDR','Keep SDR'],['HDR10',target],['HDR10 in 3D',p==='native'?'PC tone mapping → SDR':target]].map(([name,value])=>'<div class="flowline"><b>'+name+'</b> → '+value+'</div>').join('');
    };
    $('routeProfile').onchange=$('routeCustom').onchange=refreshRoute;
    refreshRoute();
    $('saveRouting').onclick=go(async()=>{
      const p=$('routeProfile').value;
      const routing={...fields(),profile:p,custom:$('routeCustom').value};
      if(p==='legacy')routing.automation=false;
      await cat('playback',{routing});
      $('catalog').close();
      notice('Playback saved · '+result.profiles[p][0]);
    });
  }
  $('playbackSettings').onclick=()=>playbackSettings().catch(e=>notice(e.message,'error'));
  async function launchOutput(movie_id,job_id,name){
    const result=await api('/api/play-sample',{movie_id,job_id,name});
    notice(result.message||'Playback requested');
  }
  async function family(){
    const r=await cat('settings'),d=r.settings;
    showCat('Family & library','<p>'+(r.locked?'PIN enabled':'Set a PIN before sharing this PC.')+' · All changes to approvals stay in the local database.</p><div class="catgrid">'+item('age','Genevieve’s age',String(d.age??6))+item('style','Filenames',d.style,['Detailed','Standard','Short'])+item('player','MPC executable path',d.player)+item('volume','Requested child player volume %',String(d.volume??20))+flag('autoPublish','Publish new full masters automatically · requires space for copies',d.autoPublish)+flag('U','Automatically allow U',(d.automatic||['U']).includes('U'))+flag('PG','Automatically allow PG',d.automatic?.includes('PG'))+'<label>New parent PIN (6–12 digits)<input type="password" class="field" id="cat_pin" autocomplete="new-password"></label></div><p>Player volume is a starting request. Set a hardware volume limit separately.</p>'+button('saveFamily','Save settings')+button('recoverLibrary','Restore missing records')+button('exportPreShow','Create missing PreShow files')+'<p>New publications include .playback.json automatically. Add missing files to existing editions without modifying their videos.</p><h3>Published editions</h3>'+r.editions.map((e,i)=>'<div class="flowline">'+esc(e.file)+' · '+esc(e.rating)+' · '+esc(e.policy.decision)+' <button class="btn btn-outline" data-policy="'+i+'">Review</button>'+(e.mid?'<button class="btn btn-outline" data-hash="'+i+'">Check SHA-256</button>':'')+'</div>').join(''));
    $('saveFamily').onclick=go(async()=>{const f=fields();await cat('settings',{...f,automatic:['U','PG'].filter(k=>f[k])});if(f.pin)location.replace('/watch');else await family()});
    $('exportPreShow').onclick=go(async()=>{
      const x=await cat('export-preshow');
      catMsg(x.created+' created · '+x.unchanged+' unchanged · '+x.skipped.length+' skipped. '+x.skipped.map(s=>s.file+' — '+s.reason).join(' | '));
    });
    $('recoverLibrary').onclick=go(async()=>{const x=await cat('restore');await family();catMsg(x.count+' editions restored with child access blocked.')});
    for(const b of $('catBody').querySelectorAll('[data-hash]'))b.onclick=go(async()=>{const e=r.editions[b.dataset.hash];await cat('verify',{mid:e.mid,id:e.id});catMsg('Integrity check queued.')});
    for(const b of $('catBody').querySelectorAll('[data-policy]'))b.onclick=()=>{
      const e=r.editions[b.dataset.policy];
      showCat(e.file+' · '+e.rating,policy(e.policy)+item('device','Preferred device','Titan',devices)+flag('preferred','Make preferred for this device',false)+button('savePolicy','Save independent edition rules'));
      $('savePolicy').onclick=go(async()=>{await cat('policy',{id:e.id,fields:fields(),device:val('device'),preferred:$('cat_preferred').checked});await family()});
    };
  }
  $('family').onclick=go(family);
  $('watch').onclick=async()=>{await api('/api/lock',{});location.replace('/watch')};
  $('ageFilter').onchange=renderLibrary;

  async function boot(){
    const build=$('build');
    if(build.dataset.version!=='1.10.0'||!$('movieTree')||$('sbsForm').options.length!==12){
      alert('Mixed dashboard files. Extract v1.10.0 into a fresh folder.');return;
    }
    build.textContent='v1.10.0 · '+location.port;
    try{await api('/api/state')}catch(err){
      if(err.status===403){
        const modal=$('catalog');showCat('Parent access','<input class="field" type="password" id="unlockPin" placeholder="Parent PIN">'+button('unlock','Unlock'));
        modal.oncancel=e=>e.preventDefault();$('catClose').onclick=()=>location.replace('/watch');
        $('unlock').onclick=go(async()=>{credential=(await api('/api/unlock',{pin:$('unlockPin').value})).token;modal.oncancel=null;modal.close();$('catClose').onclick=()=>modal.close();await boot()});return
      }
    }
    try{const c=await api('/api/settings');$('encoder').value=c.encoder?.backend||'x265';}catch(e){}
    await refresh();setInterval(refresh,3500);
  }
  boot();
})();
