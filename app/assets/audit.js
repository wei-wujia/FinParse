"use strict";
let auditPageNumber=1,auditRequest=0,auditTimer;
function auditQuery() {
  return new URLSearchParams({q:$("auditSearch").value,action:$("auditAction").value,outcome:$("auditOutcome").value,page:String(auditPageNumber)});
}
async function loadAudit() {
  const ticket=++auditRequest;
  const query=auditQuery();
  $("auditStatus").textContent="正在读取操作记录…";
  $("auditStatus").hidden=false;
  try {
    const data=await api("/api/audit?"+query);
    if(ticket!==auditRequest)return;
    auditPageNumber=data.page;
    const outcomes={success:"成功",denied:"已拒绝",failed:"失败",started:"尚无完成记录"};
    const rows=data.rows.map(r=>{
      const tr=el("tr"),target=el("td"),label=r.result?.title||r.subject.filename||r.subject.id||r.subject.job_id||r.subject.ids?.join("、")||"请求内容";
      target.append(el("div",label,"doc-title"));
      target.append(el("small",r.reason||(r.result?.restored?"重新上传，已恢复登记":r.result?.deduplicated?"重复上传，复用已有登记":r.action==="delete"?"已移出登记；原文件与历史结果保留":r.result?.announcement_id||r.result?.job_id||"")));
      const outcome=el("td");outcome.append(el("span",outcomes[r.outcome]||r.outcome,"badge "+(r.outcome==="success"?"green":r.outcome==="started"?"neutral":"orange")));
      const details=el("td"),button=el("button","查看","text-button");button.type="button";
      button.onclick=()=>{$("auditDetailContent").textContent=JSON.stringify(r,null,2);$("auditDetailDialog").showModal();};details.append(button);
      const actionCell=el("td",data.actions[r.action]||r.action);actionCell.append(el("small",r.actor_id?r.actor:"历史操作"));
      tr.append(el("td",new Date(r.time).toLocaleString("zh-CN")),actionCell,target,outcome,details);return tr;
    });
    $("auditRows").replaceChildren(...rows);
    if(!rows.length)empty($("auditRows"),"暂无匹配操作", "操作审计启用后的记录会在此显示。",5);
    $("auditStatus").textContent="";
    $("auditStatus").hidden=true;
    $("auditRange").textContent="共 "+data.total+" 项操作";$("auditPage").textContent=data.page+" / "+data.pages;
    $("auditPrev").disabled=data.page<=1;$("auditNext").disabled=data.page>=data.pages;
    $("auditExport").href="/api/audit/export?"+query;
  } catch(e) {if(ticket===auditRequest){$("auditStatus").hidden=false;$("auditStatus").textContent="读取失败："+e.message;$("auditRows").replaceChildren();$("auditExport").removeAttribute("href");}}
}
document.addEventListener("DOMContentLoaded",()=>{
  for(const id of ["auditSearch","auditAction","auditOutcome"])
    $(id).addEventListener(id==="auditSearch"?"input":"change",()=>{auditPageNumber=1;clearTimeout(auditTimer);auditTimer=setTimeout(loadAudit,180);});
  $("auditRefresh").onclick=loadAudit;
  $("auditPrev").onclick=()=>{auditPageNumber--;loadAudit();};
  $("auditNext").onclick=()=>{auditPageNumber++;loadAudit();};
});
