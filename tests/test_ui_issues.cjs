const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync(require.resolve('../app/assets/result-review.js'),'utf8');
const start=source.indexOf('function focusIssueSources('),tail=source.slice(start+1),next=tail.search(/^function /m);
const fn=source.slice(start,next<0?source.length:start+1+next);
function fixture(){
 const nodes=new Map(),state={current:{parsed:{pages:[{blocks:[{block_id:'a',page:1,text:'第一原文'}]},{blocks:[{block_id:'b',page:2,text:'第二原文'}]}]}},refs:[],page:1};
 const $=id=>{if(!nodes.has(id))nodes.set(id,{textContent:'',hidden:true,replaceChildren(...children){this.children=children;}});return nodes.get(id);};
 const context={state,$,el:(tag,text)=>({tag,text}),showPage(){context.displayed=state.page;},pageJump(n){state.page=n;}};
 vm.createContext(context);vm.runInContext(fn,context);return {context,state,$};
}
test('issue links cannot highlight source IDs absent from the loaded document',()=>{
 const f=fixture();f.context.focusIssueSources(['b','outside'],9,'diagnostic_context');assert.equal(JSON.stringify(f.state.refs),'["b"]');assert.equal(f.state.page,2);assert.equal(f.context.displayed,2);
});
test('diagnostic context is visibly distinguished from proven evidence',()=>{
 const f=fixture();f.context.focusIssueSources(['a'],1,'diagnostic_context');assert.match(f.$('evidenceSource').textContent,/尚未证明/);assert.match(f.$('quote').textContent,/第一原文/);assert.equal(f.$('evidenceDetails').hidden,false);
});
test('current issue with two source pages keeps both page buttons',()=>{
 const f=fixture();f.context.focusIssueSources(['a','b'],2,'conflict_comparison');assert.equal(f.$('evidencePages').children.length,2);assert.match(f.$('quote').textContent,/第 1 页/);assert.match(f.$('quote').textContent,/第 2 页/);assert.equal(f.state.page,2);
});
