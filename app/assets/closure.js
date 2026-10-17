'use strict';
(async()=>{
 if(window.FinAuth)await window.FinAuth.ready;
 if(window.FinAuth?.user?.role!=="admin")return;
 const root=document.getElementById('qualityHistory');if(!root)return;
 const section=document.createElement('section');section.className='panel';section.id='closurePanel';section.classList.add('training-only');
 const heading=document.createElement('h2');heading.textContent='历史问题处理记录';section.append(heading);
 const note=document.createElement('p');note.className='muted';note.textContent='汇总历史遗漏、质押疑难及检查提示。“已修复”表示字段与引用已补齐；“已裁定”表示已有处理结论，可能无需补值。';section.append(note);
 const controls=document.createElement('div');controls.className='quality-controls';
 const group=document.createElement('select'),status=document.createElement('select'),input=document.createElement('input'),refresh=document.createElement('button'),download=document.createElement('a');
 group.setAttribute('aria-label','历史问题来源');status.setAttribute('aria-label','历史问题状态');input.placeholder='公告ID';input.setAttribute('aria-label','历史问题公告ID');
 for(const [select,options] of [[group,[['','全部问题'],['omissions','遗漏问题'],['pledge14','质押疑难'],['historical37','历史提示']]],[status,[['','全部状态'],['已修复','已修复'],['已裁定','已裁定'],['证据不足','证据不足'],['仍遗漏','仍遗漏']]]])for(const [value,text] of options){const o=document.createElement('option');o.value=value;o.textContent=text;select.append(o);}
 refresh.textContent='查询记录';refresh.className='button secondary';download.textContent='导出记录 JSON';download.className='button secondary';download.href='/files/reports/issue-closure-v169.json';download.download='历史问题处理记录_v1.6.9.json';
 controls.append(group,status,input,refresh,download);section.append(controls);
 const summary=document.createElement('p'),list=document.createElement('div');section.append(summary,list);root.append(section);let seq=0;
 async function load(){if(window.FinAuth?.qualityScope!=="training")return;const n=++seq;refresh.disabled=true;try{const q=new URLSearchParams({group:group.value,status:status.value,announcement_id:input.value.trim()});const r=await fetch('/api/closure/summary?'+q);const data=await r.json();if(!r.ok)throw Error(data.error);if(n!==seq)return;summary.textContent=`显示 ${data.selected} / ${data.total} 项 · 更新于 ${new Date(data.time).toLocaleString('zh-CN')}。`;list.replaceChildren();
 for(const [g,c] of Object.entries(data.counts)){if(group.value&&g!==group.value)continue;const p=document.createElement('p');p.textContent=({omissions:'遗漏问题',pledge14:'质押疑难',historical37:'历史提示'}[g])+ '：'+Object.entries(c).map(([s,v])=>`${s} ${v}`).join('；');list.append(p);}
 const details=document.createElement('details'),s=document.createElement('summary');s.textContent='查看问题明细与原文';details.append(s);
 for(const row of data.rows){const d=document.createElement('details'),h=document.createElement('summary'),p=document.createElement('p'),raw=document.createElement('pre');h.textContent=`${row.announcement_id} · ${row.field} · ${row.status} · ${row.id}`;p.textContent=row.reason;raw.textContent=JSON.stringify(row,null,2);d.append(h,p);
 for(const m of row.candidate_mappings||[]){for(const c of m.checks||[]){const detail=document.createElement('p');detail.textContent=`${c.status} · ${m.candidate?.source_event_key||c.event_id}：原候选 ${JSON.stringify(m.candidate?.value)} → 当前 ${JSON.stringify(c.value)}。${c.reason}`;d.append(detail);}}
 const source=document.createElement('details'),label=document.createElement('summary');label.textContent='完整来源及逐字段记录';source.append(label,raw);d.append(source);
 const rid=row.run_id;if(rid){const a=document.createElement('a');a.className='text-button';a.textContent='查看对应运行及原页';a.href=hrefFor(row.announcement_id,rid);d.append(a);}details.append(d);}list.append(details);
 }catch(e){if(n===seq)summary.textContent='历史记录读取失败：'+e.message;}finally{if(n===seq)refresh.disabled=false;}}
 window.addEventListener('qualityscopechange',load);refresh.onclick=load;group.onchange=status.onchange=load;input.onkeydown=e=>{if(e.key==='Enter')load();};window.addEventListener('hashchange',()=>{if(location.hash.startsWith('#/quality'))load();});load();
})();
