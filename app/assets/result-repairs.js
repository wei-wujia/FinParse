"use strict";
(() => {
  const make=(tag,text,cls)=>{const n=document.createElement(tag);if(text!==undefined)n.textContent=text;if(cls)n.className=cls;return n;};
  const button=(text,run,cls='button secondary')=>{const n=make('button',text,cls);n.type='button';n.onclick=run;return n;};
  function permission(aid){const meta=state.catalog.find(x=>x.announcement_id===aid);return meta?.data_scope==='uploads'&&(meta.can_modify===true||FinAuth.user?.role==='admin');}
  window.resultRepairButton=(doc)=>{
    const b=button('处理问题',()=>open(doc.announcement_id,doc.run_id));b.dataset.repairAid=doc.announcement_id;
    b.disabled=!permission(doc.announcement_id)||!doc.run_id;
    b.title=b.disabled?'仅上传人或管理员可处理上传公告':'';return b;
  };
  window.mountResultRepairButton=(current)=>{
    document.getElementById('reviewRepairButton')?.remove();
    const aid=current.result.document.announcement_id;
    if(!permission(aid)||!state.run)return;
    const b=window.resultRepairButton({announcement_id:aid,run_id:state.run});b.id='reviewRepairButton';
    document.getElementById('reviewTags').append(b);
  };
  window.addEventListener('notice-catalog-updated',()=>{
    for(const b of document.querySelectorAll('[data-repair-aid]'))b.disabled=!permission(b.dataset.repairAid);
    if(state.current)window.mountResultRepairButton(state.current);
  });
  async function open(aid,rid){
    const dialog=make('dialog',undefined,'repair-dialog'),head=make('div',undefined,'repair-heading'),message=make('p','正在读取原文与检查结果…','repair-message');
    head.append(make('h2','处理公告问题'),button('关闭',()=>dialog.close()));dialog.append(head,message);document.body.append(dialog);dialog.showModal();
    let dirty=false,published=false;
    dialog.addEventListener('cancel',e=>{if(dirty&&!confirm('修正尚未保存，确定关闭？'))e.preventDefault();});
    dialog.addEventListener('close',()=>{dialog.remove();if(published){window.dispatchEvent(new Event('result-repaired'));loadCatalog();poll();}});
    const askClose=()=>{if(!dirty||confirm('修正尚未保存，确定关闭？'))dialog.close();};head.lastElementChild.onclick=askClose;
    try{
      const ctx=await api('/api/result-repairs/context?'+new URLSearchParams({id:aid,run:rid}));
      if(!dialog.isConnected)return;
      message.textContent='';dialog.append(make('p',ctx.title,'repair-title'));
      let events=ctx.payload.events.map(e=>({record_id:e.record_id,values:Object.fromEntries(ctx.fields.map(f=>[f.name,e[f.name]===null?null:f.percent?Number((e[f.name]*100).toPrecision(12)):e[f.name]])),
        null_reasons:{...e.null_reasons},sources:Object.fromEntries(ctx.fields.map(f=>[f.name,[...(e.evidence?.[f.name]?.block_ids||[])]])),
        transaction_anchor:ctx.source_trace?.find(t=>t.record_id===e.record_id)?.transaction_anchor||Object.values(e.evidence||{}).map(v=>v.table_location?.match(/transaction_anchor=([^;\s]+)/)?.[1]).find(Boolean)||''}));
      let eventIndex=0,activeField=ctx.fields[0].name,pageIndex=0,token=null,busy=false,autoRequest=null;
      const tools=make('div',undefined,'repair-tools'),auto=button('自动修复并复检',autoFix,'button primary'),manual=button('人工修正',()=>{workspace.hidden=false;editor.focus();});
      tools.append(auto,manual);dialog.append(tools);
      const issues=make('div',undefined,'repair-issues');dialog.append(issues);
      const workspace=make('div',undefined,'repair-workspace'),left=make('section',undefined,'repair-fields'),right=make('section',undefined,'repair-source');
      const picker=make('select'),add=button('补充事件',addEvent),del=button('删除此事件',deleteEvent),eventTools=make('div',undefined,'repair-tools');
      picker.setAttribute('aria-label','修正事件');picker.onchange=()=>{eventIndex=Number(picker.value);drawFields();drawSources();};eventTools.append(picker,add,del);left.append(eventTools);
      const anchorLabel=make('label','对应交易行'),anchor=make('select');anchor.setAttribute('aria-label','对应交易行');anchorLabel.append(anchor);left.append(anchorLabel);
      anchor.onchange=()=>{events[eventIndex].transaction_anchor=anchor.value;change();};
      const editor=make('div');editor.tabIndex=-1;left.append(editor);
      const pageTools=make('div',undefined,'repair-tools'),pages=make('select'),filter=make('input'),selection=make('p',undefined,'muted');
      pages.setAttribute('aria-label','证据页码');for(const [i,p] of ctx.pages.entries()){const o=make('option','第 '+p.page+' 页');o.value=i;pages.append(o);}
      pages.onchange=()=>{pageIndex=Number(pages.value);drawSources();};filter.type='search';filter.placeholder='筛选本页原文';filter.setAttribute('aria-label','筛选本页原文');filter.oninput=drawSources;
      pageTools.append(pages,filter);right.append(make('h3','选择原文证据'),selection,pageTools);
      const preview=make('div',undefined,'repair-page'),image=make('img'),overlay=make('div',undefined,'repair-overlay'),blocks=make('div',undefined,'repair-blocks');
      image.alt='公告原页';preview.append(image,overlay);right.append(preview,blocks);
      workspace.append(left,right);dialog.append(workspace);
      const noteLabel=make('label','修正说明'),note=make('textarea');note.rows=2;note.maxLength=2000;note.setAttribute('aria-label','修正说明');noteLabel.append(note);dialog.append(noteLabel);note.oninput=change;
      const footer=make('div',undefined,'repair-tools repair-footer'),check=button('检查修改',checkChanges,'button primary'),save=button('保存修正记录',saveChanges),link=make('a','查看修正结果','button secondary');
      save.disabled=true;link.hidden=true;footer.append(check,save,link);dialog.append(footer);
      const invalidate=()=>{token=null;save.disabled=true;};
      function change(){dirty=true;invalidate();}
      function showValidation(v){issues.replaceChildren();issues.append(make('strong',v.valid?'完整检查通过':'仍有待处理问题'));for(const text of v.issues||[])issues.append(make('p',text));}
      function setBusy(value){busy=value;for(const b of [auto,manual,check,add,del,picker,anchor,note])b.disabled=value||published;save.disabled=value||!token||published;workspace.inert=value||published;}
      function drawPicker(){picker.replaceChildren();events.forEach((e,i)=>{const o=make('option',(i+1)+'. '+(e.values.shareholder_name||e.values.subject_name||e.values.project_name||'待填写事件'));o.value=i;picker.append(o);});picker.value=eventIndex;}
      function drawFields(){
        drawPicker();editor.replaceChildren();const e=events[eventIndex];anchor.replaceChildren();const blank=make('option','请选择原文交易行');blank.value='';anchor.append(blank);
        for(const [index,row] of ctx.transactions.entries()){const o=make('option',row.subject+' · 第 '+row.page+' 页 · 第 '+(index+1)+' 项');o.value=row.anchor;anchor.append(o);}anchor.value=e.transaction_anchor;
        anchorLabel.hidden=!ctx.transactions.length;
        for(const spec of ctx.fields){
          const f=spec.name,box=make('div',undefined,'repair-field'+(f===activeField?' active':'')),label=make('label',spec.label+(spec.percent?'（%）':'')),nullLabel=make('label',undefined,'repair-null'),isNull=make('input');isNull.type='checkbox';isNull.checked=e.values[f]===null;isNull.setAttribute('aria-label',spec.label+'留空');nullLabel.append(isNull,document.createTextNode('留空'));
          let input;
          if(spec.options||spec.type==='boolean'||spec.type==='bool'){
            input=make('select');const options=spec.options||[true,false];const empty=make('option','请选择');empty.value='';input.append(empty);for(const v of options){const o=make('option',v===true?'是':v===false?'否':v);o.value=String(v);input.append(o);}input.value=e.values[f]===null?'':String(e.values[f]);
          }else{input=make('input');input.type=spec.type==='date'?'date':['number','integer','ratio'].includes(spec.type)||spec.percent?'number':'text';if(input.type==='number'){input.step=spec.type==='integer'?'1':'any';input.min='0';if(spec.percent)input.max='100';}input.value=e.values[f]??'';}
          input.setAttribute('aria-label',spec.label);input.disabled=isNull.checked;label.append(input);
          const why=make('input');why.placeholder='原文未披露、不适用或证据不足的具体原因';why.setAttribute('aria-label',spec.label+'留空原因');why.value=e.null_reasons[f]||'';why.hidden=!isNull.checked;
          why.oninput=()=>{e.null_reasons[f]=why.value;change();};
          input.oninput=()=>{e.values[f]=spec.type==='boolean'||spec.type==='bool'?(input.value===''?'':input.value==='true'):input.value;e.null_reasons[f]=null;change();};
          isNull.onchange=()=>{input.disabled=isNull.checked;why.hidden=!isNull.checked;e.values[f]=isNull.checked?null:input.value;if(isNull.checked)e.sources[f]=[];evidence.disabled=isNull.checked;evidence.textContent='选择证据（'+e.sources[f].length+'）';change();drawSources();};
          const evidence=button('选择证据（'+e.sources[f].length+'）',()=>{activeField=f;const block=ctx.pages.flatMap(p=>p.blocks).find(b=>e.sources[f].includes(b.block_id));if(block)pageIndex=ctx.pages.findIndex(p=>p.page===block.page);drawFields();drawSources();});
          evidence.disabled=isNull.checked;box.append(label,nullLabel,why,evidence);editor.append(box);
        }
      }
      function toggle(id,on){const e=events[eventIndex];if(e.values[activeField]===null)return;e.sources[activeField]=on?[...new Set([...e.sources[activeField],id])]:e.sources[activeField].filter(x=>x!==id);change();drawSources();const fields=editor.querySelectorAll('.repair-field');const idx=ctx.fields.findIndex(f=>f.name===activeField);fields[idx].querySelector('button').textContent='选择证据（'+e.sources[activeField].length+'）';}
      function drawSources(){
        const p=ctx.pages[pageIndex],e=events[eventIndex],spec=ctx.fields.find(f=>f.name===activeField),selected=e.sources[activeField];pages.value=pageIndex;
        selection.textContent='当前字段：'+spec.label+' · 已选 '+selected.length+' 个区块（可跨页选择）';
        image.src='/api/page?'+new URLSearchParams({id:aid,run:rid,page:p.page});overlay.replaceChildren();blocks.replaceChildren();
        for(const b of p.blocks){
          const chosen=selected.includes(b.block_id);
          if(b.bbox){const hit=button('',()=>toggle(b.block_id,!chosen),'repair-hit'+(chosen?' selected':''));hit.setAttribute('aria-label','选择原文：'+b.text);hit.title=b.text;const [x,y,x2,y2]=b.bbox;Object.assign(hit.style,{left:100*x/p.width+'%',top:100*y/p.height+'%',width:100*(x2-x)/p.width+'%',height:100*(y2-y)/p.height+'%'});overlay.append(hit);}
          if(filter.value&&!b.text.includes(filter.value)&&!chosen)continue;
          const label=make('label',undefined,'repair-block'+(chosen?' selected':'')),cb=make('input');cb.type='checkbox';cb.checked=chosen;cb.disabled=e.values[activeField]===null;cb.onchange=()=>toggle(b.block_id,cb.checked);label.append(cb,make('span',b.text));blocks.append(label);
        }
      }
      function addEvent(){const e={record_id:'new-'+crypto.randomUUID(),values:{},sources:{},null_reasons:{},transaction_anchor:''};for(const f of ctx.fields){e.values[f.name]=null;e.sources[f.name]=[];e.null_reasons[f.name]='';}events.push(e);eventIndex=events.length-1;change();drawFields();drawSources();}
      function deleteEvent(){if(events.length<=1){message.textContent='至少保留一条事件，不能通过删除全部结果跳过检查。';return;}if(!confirm('删除这条事件？保存时仍会检查原文交易是否遗漏。'))return;events.splice(eventIndex,1);eventIndex=Math.min(eventIndex,events.length-1);change();drawFields();drawSources();}
      async function checkChanges(){setBusy(true);message.textContent='正在检查修改…';try{const v=await api('/api/result-repairs/check',{id:aid,run:rid,source_signature:ctx.source_signature,events,note:note.value});token=v.operation_id;showValidation(v.validation);message.textContent=v.validation.valid?'检查通过，可以保存修正结果。':'检查未通过；可以继续修改，或保存为待处理修正记录。';}catch(e){message.textContent=e.message;invalidate();}finally{setBusy(false);}}
      async function saveChanges(){if(!token)return;setBusy(true);try{const v=await api('/api/result-repairs/commit',{operation_id:token});complete(v);}catch(e){message.textContent=e.message;}finally{setBusy(false);}}
      function complete(v){published=true;dirty=false;token=null;save.disabled=true;ctx.source_signature='';showValidation(v.validation);message.textContent=v.result_status==='completed'?'修正已保存，完整检查通过。':'修正记录已保存，仍有问题待处理。';link.href=hrefFor(aid,v.run_id);link.hidden=false;auto.disabled=manual.disabled=check.disabled=true;workspace.inert=true;note.disabled=true;link.onclick=()=>dialog.close();window.dispatchEvent(new Event('result-repaired'));poll();}
      async function autoFix(){setBusy(true);autoRequest=autoRequest||crypto.randomUUID().replaceAll('-','');message.textContent='正在本地自动修复与复检…';try{let v=await api('/api/result-repairs/auto',{id:aid,run:rid,source_signature:ctx.source_signature,request_id:autoRequest});while(v.status==='running'&&dialog.isConnected){await new Promise(r=>setTimeout(r,700));v=await api('/api/result-repairs/status?operation_id='+v.operation_id);}if(!dialog.isConnected)return;if(v.status!=='completed')throw Error(v.message||'处理未完成');complete(v);}catch(e){message.textContent=e.message;}finally{if(!published)setBusy(false);}}
      showValidation(ctx.validation);drawFields();drawSources();
    }catch(e){message.textContent='无法打开处理界面：'+e.message;}
  }
})();
