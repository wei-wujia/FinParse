// Execute the production task renderer against a small DOM fixture.
// The transport is isolated; this test cannot submit production work.
const test=require('node:test'),assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
const source=['workbench-core.js','process-tasks.js','result-review.js','app.js'].map(n=>fs.readFileSync(require.resolve('../app/assets/'+n),'utf8')).join('\n');
const ui=require('../app/assets/ui-model.js');
function fixture(){
 const controls=new Map(),document={activeElement:null};
 class Element{
  constructor(tag,text=''){this.tagName=tag.toUpperCase();this.dataset={};this.children=[];this.text=text;this.open=false;this.style={};this.value='';}
  append(...nodes){this.children.push(...nodes);}
  replaceChildren(...nodes){this.children=nodes;}
  get textContent(){return this.text+this.children.map(n=>n.textContent||'').join('');}
  set textContent(value){this.text=String(value);this.children=[];}
  getAttribute(name){return name==='href'?this.href??null:null;}
  focus(){document.activeElement=this;}
  scrollIntoView(){this.scrolled=true;}
  querySelectorAll(selector){
   const match=n=>selector.split(',').some(part=>{
    const attr=part.match(/^([a-z]*)\[data-([a-z-]+)(?:="([^"]*)")?\]$/);
    if(attr){const key=attr[2].replace(/-([a-z])/g,(_,c)=>c.toUpperCase());return (!attr[1]||n.tagName===attr[1].toUpperCase())&&Object.hasOwn(n.dataset,key)&&(attr[3]===undefined||n.dataset[key]===attr[3]);}
    return n.tagName===part.toUpperCase();
   });
   const out=[];const walk=n=>{for(const child of n.children){if(match(child))out.push(child);walk(child);}};walk(this);return out;
  }
  querySelector(selector){return this.querySelectorAll(selector)[0]||null;}
 }
 const $=id=>{if(!controls.has(id))controls.set(id,new Element('div'));return controls.get(id);};
 const state={jobs:Array.from({length:25},(_,i)=>({job_id:'job-'+String(i).padStart(2,'0'),created_at:'2026-10-13T00:'+String(i).padStart(2,'0'),mode:'rules',status:'completed',exports:['batch.json'],items:[{announcement_id:'doc',run_id:'run',status:'completed',artifacts:{result:true,export_json:true,excel:true}}]})),runs:[{run_id:'run'}],catalog:[],taskPage:2,jobOpened:new Map(),selected:new Set(['doc']),submitting:false};
 const requests=[];
 const context={state,$,document,window:{scrollY:20,scrollTo(){}},CSS:{escape:s=>s},FinUI:ui,el:(tag,text)=>new Element(tag,text),modeNames:{rules:'规则'},statusBadge:s=>new Element('span',s),stamp:s=>s,fileURL:s=>'/files/'+s,hrefFor:(a,r)=>'#/results?doc='+a+'&run='+r,empty(){},taskMatches:j=>(!$('taskSearch').value||j.job_id.includes($('taskSearch').value))&&(!$('taskStatus').value||j.status===$('taskStatus').value),updateSelection(){},toast(){},message(){},location:{hash:''},poll:async()=>{},api:async(path,body)=>{assert.equal(path,'/api/jobs');requests.push({path,body});const job={job_id:'created',created_at:'2026-10-14',mode:'rules',status:'queued',items:[]};state.jobs.push(job);return job;}};
 vm.createContext(context);
 for(const name of ['taskMatches','drawJobs','startJob']){const start=source.indexOf((name==='startJob'?'async ':'')+'function '+name+'(');assert.ok(start>=0);const tail=source.slice(start+1);const next=tail.search(/^(?:async )?function /m);vm.runInContext(source.slice(start,next<0?source.length:start+1+next),context);}
 return {context,state,$,document,requests};
}
test('poll refresh preserves focused task summary, expanded state and current page',()=>{
 const f=fixture();f.context.drawJobs();const before=f.$('jobs').querySelectorAll('summary')[0];const details=f.$('jobs').querySelectorAll('details[data-job]')[0];details.open=true;before.focus();f.state.jobs[0].message='更新';f.context.drawJobs();
 assert.notEqual(f.document.activeElement,before);assert.equal(f.document.activeElement.dataset.actionKey,before.dataset.actionKey);assert.equal(f.state.taskPage,2);assert.equal(f.$('jobs').querySelectorAll('details[data-job]')[0].open,true);assert.equal(f.requests.length,0);
});
test('poll refresh preserves focused export even when another export is inserted',()=>{
 const f=fixture();f.context.drawJobs();const before=f.$('jobs').querySelectorAll('a')[0];before.focus();const jobId=f.$('jobs').children[0].dataset.jobId;f.state.jobs.find(j=>j.job_id===jobId).exports.unshift('batch.xlsx');f.context.drawJobs();assert.notEqual(f.document.activeElement,before);assert.equal(f.document.activeElement.href,before.href);assert.equal(f.requests.length,0);
});
test('new task excluded by existing filters is revealed and located using isolated transport',async()=>{
 const f=fixture();f.$('taskSearch').value='absent';f.$('taskStatus').value='completed';await f.context.startJob();assert.equal(f.requests.length,1);assert.equal(f.$('taskSearch').value,'');assert.equal(f.$('taskStatus').value,'');assert.equal(f.state.taskPage,1);const row=f.$('jobs').querySelector('[data-job-id="created"]');assert.ok(row);assert.equal(row.scrolled,true);
});

test('mode, status and search filters compose on the production matcher',()=>{
 const f=fixture();f.state.jobs[0].mode='ocr_llm_live';f.state.jobs[1].mode='ocr_rules';
 f.$('taskMode').value='ocr_llm_live';assert.equal(f.state.jobs.filter(f.context.taskMatches).length,1);
 f.$('taskSearch').value='job-01';assert.equal(f.state.jobs.filter(f.context.taskMatches).length,0);
 f.$('taskMode').value='ocr_rules';assert.equal(f.state.jobs.filter(f.context.taskMatches).length,1);
 f.$('taskStatus').value='running';assert.equal(f.state.jobs.filter(f.context.taskMatches).length,0);
});

test('only confirmed historical tests are hidden by default and available by scope',()=>{
 const f=fixture();f.state.jobs[0].task_classification={kind:'historical_test'};
 assert.equal(f.state.jobs.filter(f.context.taskMatches).length,24);
 f.$('taskScope').value='historical_test';assert.equal(f.state.jobs.filter(f.context.taskMatches).length,1);
 f.$('taskScope').value='all';assert.equal(f.state.jobs.filter(f.context.taskMatches).length,25);
});

test('ordinary missing artifacts remain visible in the formal task scope',()=>{
 const f=fixture();f.state.jobs[0].items[0].artifacts={parsed:false,result:false};
 assert(f.context.taskMatches(f.state.jobs[0]));
});

test('new task clears mode and historical-only filters before locating the task',async()=>{
 const f=fixture();f.$('taskMode').value='ocr_llm_live';f.$('taskScope').value='historical_test';
 await f.context.startJob();assert.equal(f.requests.length,1);assert.equal(f.$('taskMode').value,'');assert.equal(f.$('taskScope').value,'formal');
 assert(f.$('jobs').querySelector('[data-job-id="created"]'));
});
