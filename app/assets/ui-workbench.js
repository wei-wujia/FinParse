'use strict';
// Layout and status presentation only. Processing stays behind existing buttons.
(()=>{
 let activeQuality='overview',layoutFrame;
 const sections={overview:'qualityOverview',pending:'qualityPending',history:'qualityHistory',usage:'qualityUsage'};
 function qualityTab(key,focus=false){activeQuality=key;for(const [name,id] of Object.entries(sections))document.getElementById(id).hidden=name!==key;for(const b of document.querySelectorAll('[data-quality-tab]')){const on=b.dataset.qualityTab===key;b.setAttribute('aria-selected',String(on));b.tabIndex=on?0:-1;if(on&&focus)b.focus();}}
 for(const b of document.querySelectorAll('[data-quality-tab]')){
  b.onclick=()=>qualityTab(b.dataset.qualityTab);
  b.onkeydown=e=>{const keys=Object.keys(sections),i=keys.indexOf(activeQuality);let n;if(e.key==='ArrowRight')n=(i+1)%4;else if(e.key==='ArrowLeft')n=(i+3)%4;else if(e.key==='Home')n=0;else if(e.key==='End')n=3;else return;e.preventDefault();qualityTab(keys[n],true);};
 }
 qualityTab('overview');
 function layout(){cancelAnimationFrame(layoutFrame);layoutFrame=requestAnimationFrame(()=>{const split=document.getElementById('reviewSplit');if(!split||!split.getClientRects().length)return;const title=document.getElementById('reviewTitle');document.getElementById('titleToggle').hidden=title.scrollHeight<=title.clientHeight+1&&!title.classList.contains('expanded');const top=split.getBoundingClientRect().top;split.style.setProperty('--review-height',Math.max(innerWidth<=768?360:320,innerHeight-top-18)+'px');});}
 window.updateReviewStatus=function(){
  if(!state.current)return;const selected=state.compare?finalKey():document.getElementById('stage').value;
  const audit=state.current.stage_checks?.stages?.[selected],parsed=state.current.parsed;
  const failed=parsed.reliability?.failed_pages||parsed.pages.filter(p=>['partial_failure','failed','ocr_required'].includes(p.parse_status)).map(p=>p.page);
  const errors=Object.values(audit?.errors_by_category||{}).reduce((n,es)=>n+(es?.length||0),0);
  const labels={passed:'当前阶段检查通过',quality_failed:'当前阶段检查未通过',partial_failure:'当前阶段部分解析失败',not_checkable:'当前阶段不可检查'};
  const host=document.getElementById('reviewStatusLine');host.hidden=false;host.replaceChildren();
  for(const [text,cls] of [['必需解析失败 '+new Set(failed).size+' 页',failed.length?'orange':'neutral'],[labels[audit?.status]||'当前阶段待检查',audit?.status==='passed'?'green':'orange'],['待处理 '+errors+' 项',errors?'orange':'neutral']])host.append(el('span',text,'badge '+cls));
  const checks=document.getElementById('reviewChecks');checks.hidden=false;
  checks.querySelector('summary').textContent='检查与处理详情 · '+(stageNames[selected]||selected)+' · 原文范围、失败页与完整追溯';
  const title=document.getElementById('reviewTitle'),toggle=document.getElementById('titleToggle');toggle.hidden=title.scrollHeight<=title.clientHeight+1&&!title.classList.contains('expanded');
  layout();
 };
 const toggle=document.getElementById('titleToggle');toggle.onclick=()=>{const on=document.getElementById('reviewTitle').classList.toggle('expanded');toggle.setAttribute('aria-expanded',String(on));toggle.textContent=on?'收起标题':'展开完整标题';layout();};
 const observer=new ResizeObserver(layout);observer.observe(document.getElementById('reviewWorkspace'));observer.observe(document.getElementById('reviewChecks'));observer.observe(document.getElementById('reviewSummary')||document.querySelector('.review-summary'));
 window.addEventListener('resize',layout);window.addEventListener('hashchange',layout);document.getElementById('reviewChecks').addEventListener('toggle',layout);
})();
