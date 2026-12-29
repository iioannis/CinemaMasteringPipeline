const assert=require('node:assert/strict'),fs=require('fs');
const text=fs.readFileSync(__dirname+'/../ui/app.js','utf8');
const nodes={}, $=id=>nodes[id]??={value:'',checked:false,close(){},showModal(){},querySelectorAll(){return []}};
const opts=items=>items.map(([id,name])=>name).join('|'),esc=String,lookup=()=>({title:'Film'});
let calls=[];
const refresh=async()=>{},confirm=()=>true,notice=()=>{},pageTo=()=>{};
const api=async(_,body)=>{
 calls.push(body);
 return {fields:{cut:'Theatrical',_inherit:true},defaultsRevision:'source',outputs:['4K'],
 editions:[{id:'x',linked:true,revision:'first',file:'A.mkv',fields:{}},{id:'y',linked:false,revision:'other',file:'B.mkv',fields:{}}]};
};
const edit=eval(text.slice(text.indexOf("  let credential="),text.indexOf('  async function playbackSettings('))+';editMovie');
(async()=>{
 await edit('m');
 assert.match($('catBody').innerHTML,/Movie defaults · 1 linked/);
 assert.match($('catBody').innerHTML,/Save movie defaults/);
 $('followNew').checked=true;
 await $('saveCat').onclick();assert.equal(calls.at(-1).action,'save');
 await edit('m','x');
 assert.match($('catBody').innerHTML,/Keep independent/);
 await $('unlinkCat').onclick();assert.equal(calls.at(-2).action,'unlink');
 await edit('m','y');
 await $('followCat').onclick();
 assert.equal(calls.at(-2).action,'follow');assert.equal(calls.at(-2).confirmed,true);
 assert.equal(calls.at(-2).defaultsRevision,'source');
 console.log('Movie review, unlink and follow controls passed');
})().catch(e=>{console.error(e);process.exitCode=1});
