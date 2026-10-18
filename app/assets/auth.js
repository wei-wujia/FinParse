"use strict";
(() => {
  let resolveReady;
  const auth = window.FinAuth = {user:null,csrf:"",qualityScope:"uploads",ready:new Promise(r=>resolveReady=r)};
  let activity=true;
  for(const event of ["pointerdown","keydown","wheel","touchstart"])window.addEventListener(event,()=>activity=true,{passive:true});
  auth.takeActivity=()=>{const value=activity;activity=false;return value?"1":"0";};
  const node=(tag,text,cls)=>{const e=document.createElement(tag);if(text!==undefined)e.textContent=text;if(cls)e.className=cls;return e;};
  const request=async(path,data)=>{
    const response=await fetch(path,{headers:{"X-FinParse-Activity":"1"},...(data?{method:"POST",headers:{"Content-Type":"application/json","X-FinParse":"1","X-FinParse-Origin":location.origin,"X-CSRF-Token":auth.csrf},body:JSON.stringify(data)}:{})});
    const value=await response.json();if(!response.ok)throw Error(value.error||"操作未完成");return value;
  };
  const channel=window.BroadcastChannel?new BroadcastChannel("finparse-identity"):null;
  auth.notify=()=>{const event={nonce:Date.now()+"-"+Math.random()};try{channel?.postMessage(event);localStorage.setItem("finparse-identity",JSON.stringify(event));}catch{}};
  auth.expired=()=>{if(auth.reloading)return;auth.reloading=true;document.documentElement.classList.remove("authenticated");for(const d of document.querySelectorAll("dialog[open]"))d.close();location.reload();};
  if(channel)channel.onmessage=()=>auth.expired();
  window.addEventListener("storage",e=>{if(e.key==="finparse-identity")auth.expired();});
  const field=(form,label,type="text",name="")=>{const wrap=node("label",label),input=node("input");input.type=type;input.name=name;input.required=true;input.autocomplete=type==="password"?"current-password":"username";wrap.append(input);form.append(wrap);return input;};
  const button=(text,fn,kind="secondary")=>{const b=node("button",text,"button "+kind);b.type="button";b.onclick=fn;return b;};
  function brandIdentity(){const brand=node("div",undefined,"auth-brand");brand.append(document.querySelector(".brand-mark").cloneNode(true),document.querySelector(".brand-name").cloneNode(true),node("span",document.querySelector(".brand-caption").textContent.trim(),"auth-brand-caption"));return brand;}
  function loginScreen(initialized,change=false){
    document.querySelector(".auth-screen")?.remove();
    const screen=node("main",undefined,"auth-screen"),card=node("section",undefined,"auth-card"),title=node("h1",change?"修改初始密码":initialized?"账号登录":"初始化管理员");
    card.append(brandIdentity(),title);
    const form=node("form"),message=node("p","","auth-message");message.setAttribute("role","alert");
    const name=change?null:field(form,"账号","text","username");if(name){name.pattern="[A-Za-z0-9_]{3,32}";name.maxLength=32;}
    const password=field(form,change?"初始密码":"密码","password","password");password.maxLength=128;
    const next=change?field(form,"新密码","password","new-password"):null;
    if(!initialized||change){const help=node("p","账号使用3至32位字母、数字或下划线。","muted");form.append(help);(next||password).autocomplete="new-password";}
    const submit=node("button",change?"保存并重新登录":initialized?"登录":"创建管理员","button primary");submit.type="submit";form.append(message,submit);card.append(form);screen.append(card);document.body.append(screen);
    if(initialized&&!change)card.append(button("注册账号",registrationScreen,"secondary auth-register-link"));
    form.onsubmit=async e=>{e.preventDefault();submit.disabled=true;message.textContent="";try{await request(change?"/api/auth/password":initialized?"/api/auth/login":"/api/auth/setup",change?{old_password:password.value,password:next.value}:{username:name.value,password:password.value});auth.notify();if(!change)history.replaceState(null,"",location.pathname+location.search+"#/process");location.reload();}catch(error){message.textContent=error.message;submit.disabled=false;}};
    (name||password).focus();
  }
  function registrationScreen(){
    document.querySelector(".auth-screen")?.remove();
    const screen=node("main",undefined,"auth-screen"),card=node("section",undefined,"auth-card"),form=node("form"),message=node("p","","auth-message");message.setAttribute("role","alert");
    card.append(brandIdentity(),node("h1","注册账号"),node("p","提交后需管理员审批，批准后即可登录。","registration-note"));
    const name=field(form,"账号","text","username");name.pattern="[A-Za-z0-9_]{3,32}";name.maxLength=32;
    const password=field(form,"密码","password","password"),confirmation=field(form,"确认密码","password","confirm-password");
    for(const input of [password,confirmation]){input.maxLength=128;input.autocomplete="new-password";}
    form.append(node("p","账号使用3至32位字母、数字或下划线。","muted"));
    const submit=node("button","提交注册","button primary");submit.type="submit";form.append(message,submit);card.append(form,button("返回登录",()=>loginScreen(true),"secondary auth-register-link"));screen.append(card);document.body.append(screen);
    form.onsubmit=async e=>{e.preventDefault();message.textContent="";if(password.value!==confirmation.value){message.textContent="两次输入的密码不一致";return;}submit.disabled=true;try{const result=await request("/api/auth/register",{username:name.value,password:password.value});form.replaceChildren(node("p",result.message,"registration-success"));form.onsubmit=null;}catch(error){message.textContent=error.message;submit.disabled=false;}};
    name.focus();
  }
  function dialog(title){const d=node("dialog",undefined,"account-dialog runtime-dialog"),header=node("div",undefined,"panel-title");header.append(node("h2",title),button("关闭",()=>d.close()));d.append(header);document.body.append(d);return d;}
  function passwordDialog(){const d=dialog("修改密码"),form=node("form"),old=field(form,"当前密码","password"),next=field(form,"新密码","password");next.maxLength=128;next.autocomplete="new-password";const msg=node("p","","auth-message"),save=node("button","保存并重新登录","button primary");save.type="submit";form.append(msg,save);form.onsubmit=async e=>{e.preventDefault();save.disabled=true;try{await request("/api/auth/password",{old_password:old.value,password:next.value});auth.notify();auth.expired();}catch(error){msg.textContent=error.message;save.disabled=false;}};d.append(form);d.showModal();d.addEventListener("close",()=>d.remove());}
  async function accounts(){
    const d=dialog("账号管理"),list=node("div"),message=node("p","","auth-message"),form=node("form",undefined,"account-create"),review=node("section",undefined,"registration-panel");
    const name=field(form,"新用户账号"),password=field(form,"初始密码","password");password.maxLength=128;password.autocomplete="new-password";const add=node("button","创建用户","button primary");add.type="submit";form.append(add);d.append(message,review,form,list);
    async function load(){const [value,pending]=await Promise.all([request("/api/auth/users"),request("/api/auth/registrations")]);review.replaceChildren();const head=node("div",undefined,"registration-heading");head.append(node("h3","待审批注册 · "+pending.registrations.length),button("刷新",load));review.append(head);
      if(!pending.registrations.length)review.append(node("p","暂无待审批申请","muted"));
      for(const registration of pending.registrations){const row=node("div",undefined,"account-row"),actions=node("div",undefined,"account-actions");row.dataset.registrationId=registration.id;row.append(node("strong",registration.username),node("span",new Date(registration.created_at*1000).toLocaleString("zh-CN")));for(const [label,decision] of [["批准","approve"],["拒绝","reject"]])actions.append(button(label,async()=>{const buttons=[...actions.querySelectorAll("button")];buttons.forEach(b=>b.disabled=true);try{await request("/api/auth/registrations/review",{id:registration.id,decision});message.textContent="";await load();}catch(error){message.textContent=error.message;buttons.forEach(b=>b.disabled=false);}}));row.append(actions);review.append(row);}
      list.replaceChildren();for(const u of value.users){const row=node("div",undefined,"account-row"),actions=node("div",undefined,"account-actions");row.append(node("strong",u.username),node("span",u.role==="admin"?"管理员":u.disabled?"用户 · 已停用":"用户"));if(u.role!=="admin"){
      actions.append(button(u.disabled?"启用":"停用",async()=>{try{await request("/api/auth/users/update",{id:u.id,disabled:!u.disabled});await load();}catch(e){message.textContent=e.message;}}),button("重置密码",()=>{const reset=dialog("重置 "+u.username+" 的密码"),f=node("form"),p=field(f,"新初始密码","password"),m=node("p","","auth-message"),save=node("button","重置","button primary");p.maxLength=128;p.autocomplete="new-password";save.type="submit";f.append(m,save);f.onsubmit=async e=>{e.preventDefault();save.disabled=true;try{await request("/api/auth/users/update",{id:u.id,password:p.value});reset.close();await load();}catch(error){m.textContent=error.message;save.disabled=false;}};reset.append(f);reset.showModal();reset.addEventListener("close",()=>reset.remove());}));}row.append(actions);list.append(row);}}
    form.onsubmit=async e=>{e.preventDefault();add.disabled=true;message.textContent="";try{await request("/api/auth/users/create",{username:name.value,password:password.value});form.reset();await load();}catch(error){message.textContent=error.message;}finally{add.disabled=false;}};
    d.showModal();d.addEventListener("close",()=>d.remove());try{await load();}catch(e){message.textContent=e.message;}
  }
  request("/api/auth/me").then(value=>{
    auth.user=value.user;auth.csrf=value.csrf||"";
    if(!value.user){loginScreen(value.initialized);return;}
    if(value.user.must_change){loginScreen(true,true);return;}
    document.documentElement.classList.add("authenticated");document.body.dataset.role=value.user.role;document.body.dataset.qualityScope="uploads";
    const controls=node("div",undefined,"auth-controls");controls.append(node("span",value.user.username+" · "+(value.user.role==="admin"?"管理员":"用户")),button("修改密码",passwordDialog));
    if(value.user.role==="admin")controls.append(button("账号管理",accounts));
    controls.append(button("退出",async()=>{try{await request("/api/auth/logout",{});}finally{auth.notify();auth.expired();}}));document.querySelector(".topbar-right").append(controls);
    document.querySelectorAll(".history-records").forEach(e=>e.classList.add("training-only"));
    if(value.user.role!=="admin"){
      for(const id of ["taskScope","historyExport"]){const e=document.getElementById(id);if(e)e.hidden=true;}
      for(const id of ["docSourceFilter","resultMode","resultStatus"]){const select=document.getElementById(id);for(const option of [...select.options])if(id==="docSourceFilter"?option.value!==""&&option.value!=="uploaded":["ocr_llm","historical","historical_ai","ai_source_review"].includes(option.value))option.remove();}
    }
    resolveReady(auth.user);
  }).catch(error=>{loginScreen(true);document.querySelector(".auth-message").textContent="登录服务不可用："+error.message;});
})();
