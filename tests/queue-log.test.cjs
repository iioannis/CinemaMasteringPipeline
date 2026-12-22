const assert=require('node:assert/strict'),fs=require('fs');
const s=fs.readFileSync(__dirname+'/../ui/app.js','utf8');
const fields={},$=id=>fields[id]??={scrollIntoView(){},scrollHeight:100,clientHeight:100,scrollTop:0};
const esc=String,selecting=()=>false,requests=[];
const api=()=>new Promise((resolve,reject)=>requests.push({resolve,reject}));
const [open,refresh]=eval(s.slice(s.indexOf('  let logTask='),s.indexOf('  function renderQueue()'))+';[showQueueLog,updateQueueLog]');
const panel=$('selectedQueueLog'),lines=$('queueLogLines');
async function test(){
 const first=open('A');await refresh();assert.equal(requests.length,1);
 requests.shift().resolve({lines:[{message:'output'}]});await first;
 const failed=refresh();requests.shift().reject(Error('missing'));await failed;
 assert(!panel.hidden&&lines.innerHTML.includes('output'));
 const old=refresh(),next=open('B');
 requests.pop().resolve({lines:[{message:'new'}]});await next;
 requests.shift().resolve({lines:[{message:'old'}]});await old;
 assert(!panel.hidden&&lines.innerHTML.includes('new'));
 const last=refresh();open('');requests.shift().resolve({lines:[]});await last;assert(panel.hidden);
 assert(!s.slice(s.indexOf('  function renderQueue()'),s.indexOf('  function renderDetail()')).includes('logTask='));
 console.log('Log refresh, failed fetch, switch and close passed');
}
test().catch(e=>{console.error(e);process.exitCode=1});
