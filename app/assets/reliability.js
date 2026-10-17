'use strict';
// Read-only status rendering. OCR retries require an explicit button click;
// they always use local OCR + rules and never the real-model mode.
window.renderParseReliability = function(current,info) {
 let host=document.getElementById('parseReliability');
 if(!host){host=document.createElement('section');host.id='parseReliability';host.className='panel';document.getElementById('reviewChecksContent').append(host);}
 host.replaceChildren();
 if(info?.is_reference){const heading=document.createElement('h3');heading.textContent='AI原页复核参考成果';host.append(heading);}
 const doc=current.parsed,report=doc.reliability||current.result.processing?.reliability;
 const failed=report?.failed_pages||doc.pages.filter(p=>['partial_failure','failed','ocr_required'].includes(p.parse_status)).map(p=>p.page);
 if(info?.is_reference||failed.length){const note=document.createElement('p');note.textContent=info?.is_reference?'此版本来自AI逐页核验，独立保存；不代表自动规则或原模型业务质量通过。':'必需区域未完成：第 '+failed.join('、')+' 页。当前只能显示部分失败；原图、识别文字与失败原因均保留。';host.append(note);}
 const findings=report?.findings||[];
 for(const f of findings){const row=document.createElement('div');row.className='result-notice error';row.textContent='第 '+f.page+' 页 · '+f.reason+' ';const link=document.createElement('button');link.textContent='定位原页';link.className='button';link.onclick=()=>pageJump(f.page);row.append(link);
  if(f.image&&state.run){const image=document.createElement('a');image.className='button';image.textContent='查看区域原图';image.target='_blank';image.rel='noopener';image.href='/api/parse-image?'+new URLSearchParams({id:current.result.document.announcement_id,run:state.run,page:f.page,region:f.region_id||0});row.append(image);}host.append(row);}
 const selected=state.compare?finalKey():document.getElementById('stage').value;
 const audit=current.stage_checks?.stages?.[selected];
 const business=audit?{coverage:audit.coverage,errors:audit.errors_by_category?.business||[]}:current.result.processing?.validation?.business;
 if(business?.coverage){const p=document.createElement('p');p.textContent='本阶段独立源事项覆盖 '+business.coverage.accounted_rows+' / '+business.coverage.source_rows+(business.coverage.physical_source_rows!==undefined?'；物理源区块 '+business.coverage.physical_source_rows:'')+'；业务错误 '+business.errors.length+' 项。';host.append(p);
  if(business.errors.length){const detail=document.createElement('details');const s=document.createElement('summary');s.textContent='查看业务错误及来源';const pre=document.createElement('pre');pre.textContent=JSON.stringify(business.errors,null,2);detail.append(s,pre);host.append(detail);}}
 if(failed.length&&state.run&&!info?.is_reference){const retry=document.createElement('button');retry.className='button primary';retry.textContent='仅重试失败页 · 规则抽取（含OCR）';retry.onclick=async()=>{retry.disabled=true;try{const j=await api('/api/retry-pages',{id:current.result.document.announcement_id,run:state.run,pages:failed});location.hash='#/tasks';const p=document.createElement('p');p.textContent='已建立重试任务 '+j.job_id+'；不会调用真实API。';host.append(p);}catch(e){retry.disabled=false;const p=document.createElement('p');p.textContent='重试未启动：'+e.message;host.append(p);}};host.append(retry);}
};
