const fs=require('node:fs'),assert=require('node:assert/strict');
const script=fs.readFileSync(__dirname+'/../ui/app.js','utf8');
const nodes={},$=id=>nodes[id]??={};
const opts=()=>'',esc=String,item=()=>'',flag=()=>'',button=()=>'',showCat=()=>{},notice=()=>{},go=f=>f;
const fields=()=>({tone:'mpc-be64.exe',pass:'mpc-hc64.exe'});
let saved;
const cat=async(action,body)=>{
  assert.equal(action,'playback');
  if(body){saved=body.routing;return}
  return {routing:{profile:'legacy'},profiles:{legacy:['Existing','default'],native:['Native','pass'],pc:['PC','tone'],stereo:['3D','tone'],envy:['Envy','pass'],future:['Custom','custom']}};
};
const openSettings=eval(script.slice(script.indexOf('  async function playbackSettings()'),script.indexOf("  $('playbackSettings').onclick"))+';playbackSettings');
(async()=>{
  $('catalog').close=()=>{};
  $('routeProfile').value='legacy';
  $('routeCustom').value='pass';
  await openSettings();
  assert.equal($('routePlayers').hidden,true);
  for(const p of ['native','pc','stereo','envy','future']){
    $('routeProfile').value=p;
    $('routeProfile').onchange();
    assert.equal($('tonePath').hidden,['envy','future'].includes(p));
    assert.equal($('passPath').hidden,['pc','stereo'].includes(p));
    assert.equal($('customPolicy').hidden,p!=='future');
    if(p==='envy')assert.match($('routePreview').innerHTML,/Envy tone mapping/);
    await $('saveRouting').onclick();
    assert.equal(saved.profile,p);
  }
  $('routeCustom').value='tone';
  $('routeCustom').onchange();
  assert.equal($('tonePath').hidden,false);
  console.log('Playback profiles, route previews and save actions passed');
})().catch(e=>{console.error(e);process.exitCode=1});
