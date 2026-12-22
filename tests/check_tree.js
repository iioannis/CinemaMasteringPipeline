const fs=require('fs'),assert=require('assert'),html=fs.readFileSync('ui/index.html','utf8'),ids={};
const mock=()=>({dataset:{},setAttribute(){},value:'',checked:false,closest(){return this},querySelectorAll(){return[]},scrollIntoView(){},focus(){},animate(){},querySelector(){return null},classList:{add(){},remove(){},toggle(){}},addEventListener(){},showModal(){this.open=true},close(){this.open=false}});
for(const m of html.matchAll(/\bid="([^"]+)"/g)){assert(!ids[m[1]],m[1]);ids[m[1]]=mock();ids[m[1]].lastElementChild=mock()}
global.document={getElementById:id=>{if(!ids[id])throw Error(id);return ids[id]},querySelectorAll:()=>[],addEventListener(){}}
global.window={addEventListener(){},getSelection:()=>null}
global.localStorage={getItem(){}}
global.fetch=async()=>({ok:true,json:async()=>({tracks:[{kind:'audio',index:0,lang:'eng',codec:'flac',title:'Test'}]})})
let inspect,simulate,finished;
eval(fs.readFileSync('ui/app.js','utf8').replace('  boot();',`  movies=[{id:'m',title:'Demo',meta:{},source_3d:true,jobs:[{id:'abc',eye_width:3840,has_pair:true,status:'completed',mode:'Test',resolution:'4k'}],outputs:[]}];chosenId='m'; tree(movies[0]);finished=()=>{const m=movies[0];m.jobs.push({id:'sbs',parent:'abc',status:'completed',form:'half'});m.outputs.push({name:'finished.mkv',path:'finished.mkv',job_id:'sbs',stereo:'Half SBS',verified:true,subtitle_count:2,audio_count:1,playback:true});tree(m);return ids.movieTree.innerHTML};inspect=()=>lanes;simulate=()=>{showSbs(movies[0],{id:'abc',eye_width:3840,hdr_experiment:true});return ids.movieTree.innerHTML};`));
(async()=>{
const graph=simulate();assert(graph.includes('eyeFork'));assert(graph.includes('Verified eyes'));assert(!graph.includes('Greek subtitles'));
assert.equal((graph.match(/data-route="layout"/g)||[]).length,8);
assert(!graph.includes('reusable'));
await ids.movieTree.onclick({target:{closest:()=>({dataset:{route:'layout',path:'abc|seq60'}})}});
assert.equal(ids.sbsForm.value,'seq60');
assert.equal(ids.sbsForm.innerHTML.match(/Experimental/g).length,7);
assert(!ids.sbsForm.innerHTML.includes('disabled'));
assert(ids.movieTree.innerHTML.includes('Sequential 60 [Experimental]'));
const click=(el,path)=>el.onclick({target:{closest:()=>({dataset:{route:'new',path}})}});
await click(ids.movieTree,'4k|stereo|seq60');
assert.equal(inspect()[0].form,'seq60');assert(ids.lanes.innerHTML.includes('3840 px'));
await click(ids.planTree,'8k|stereo|full');
assert.equal(inspect()[1].form,'full');
await click(ids.planTree,'4k|right|half|hdr');
assert(ids.planTree.innerHTML.includes('Planned outputs'));assert(inspect()[2].hdr);assert.equal(inspect()[2].view,'right')
assert(ids.lanes.innerHTML.includes('reduced to 4K'));
assert(!/\stitle="/.test(ids.lanes.innerHTML+ids.movieTree.innerHTML+ids.planTree.innerHTML))
const result=finished();
assert(result.includes('data-route="captions" data-path="finished.mkv"'));
assert(result.indexOf('data-route="captions"')>result.indexOf('Create 3D MKV'));
assert(result.includes('data-route="playback"'));
console.log('PASS tree, tooltip, 3D and 2D branch actions')
})()
