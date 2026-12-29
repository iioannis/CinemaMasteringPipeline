const assert=require('node:assert/strict'),fs=require('fs');
const s=fs.readFileSync(__dirname+'/../ui/app.js','utf8'),html=fs.readFileSync(__dirname+'/../ui/index.html','utf8');
const parts={},$=id=>{
 assert.equal(html.split('id="'+id+'"').length,2,id);
 return parts[id]??={dataset:{},focus(){},showModal(){this.open=true},close(){this.open=false},checkValidity(){return true},get valueAsNumber(){return Number(this.value)}}
};
const planBusy=false,chosenJob='run',projectFor=()=>null,esc=String,filmGraph=()=>'<button></button>',statusLabel=String,formats=[],confirmRender=()=>true;
let queued;
const enqueue=async(...args)=>{queued=args;return true};
const renderTree=eval(s.slice(s.indexOf('  function showUpscale('),s.indexOf('  const blank=size'))+';tree');
(async()=>{
 for(const stereo of [true,false]){
 const job={id:'run',kind:'pipeline',mode:'free',status:'completed',has_pair:stereo,encoder:'nvenc',resolution:'4k',sample:stereo?0:60,sample_at:120,hdr_experiment:true,sdr_eyes:true};
 const m={id:stereo?'3D':'2D',title:'Film',jobs:[job],source_3d:stereo};
 if(!stereo)m.assessment={width:576,height:256,low:true,preset:"Heavily compressed SD"};
 renderTree(m);
 await $('movieTree').onclick({target:{closest:()=>({dataset:{route:'upscale',path:'run'}})}});
 assert($('rerunDialog').open);assert.equal($('rerunSize').value,'4k');assert.equal($('rerunHDR').checked,true);
 if(!stereo){$("applyAdvice").onclick();$("twoPass").checked=true;$("stageGrade").value="both";$("stageGrade").onchange();assert.equal($("recipedering").value,"2");}
 $('rerunSize').value='8k';await $('rerunSubmit').onclick();
 assert.deepEqual(queued[1],[m.id]);assert.equal(queued[2].resolution,'8k');assert.equal(queued[2].sample,job.sample);
 assert(!$('rerunDialog').open);
 if(!stereo){assert(queued[2].recipe.two_pass);assert(queued[2].recipe.both);}
 job.recipe={staged:true,stop:'hdr',retain:true,model:'Conventional'};
 await $('movieTree').onclick({target:{closest:()=>({dataset:{route:'picture',path:'run|motion'}})}});
 assert($('hdrSettings').disabled&&$('finishSettings').disabled&&!$('motionSettings').disabled);
 $('rerunSample').checked=true;$('rerunAt').value=120;$('rerunEnd').value=135;$('rerunEnd').oninput();
 $('stageRate').value='30';await $('rerunSubmit').onclick();assert.equal(queued[2].recipe.start,'motion');assert.equal(queued[2].sample,15);assert.equal(queued[2].recipe.reuse,'run');
 }
 console.log('2D and retained-eye rerun click and queue passed');
})().catch(err=>{console.error(err);process.exitCode=1});
