"use strict";
// Existing local metrics, reorganized by audience. No new metric formulas.
(async () => {
  if(window.FinAuth) await window.FinAuth.ready;
  const root = document.getElementById("qualityMetrics");
  if (!root) return;
  const node = (tag, text, cls) => {
    const n = document.createElement(tag);
    if (text !== undefined) n.textContent = text;
    if (cls) n.className = cls;
    return n;
  };
  const hosts = {
    overview: document.getElementById("qualityOverview"),
    pending: document.getElementById("qualityPending"),
    history: document.getElementById("qualityHistory"),
    usage: document.getElementById("qualityUsage"),
  };
  const dynamic = {};
  for (const [key, host] of Object.entries(hosts)) {
    const d = node("div", undefined, "quality-metric-panels");
    dynamic[key] = d;
    host.prepend(d);
  }
  const controls = node("div", undefined, "quality-controls"),
    type = node("select"),
    mode = node("select");
  type.setAttribute("aria-label", "指标公告类型");
  mode.setAttribute("aria-label", "指标处理模式");
  for (const [s, opts] of [
    [
      type,
      [
        ["", "全部公告"],
        ["pledge", "股权质押"],
        ["bid", "中标"],
        ["equity", "股权变动"],
      ],
    ],
    [
      mode,
      [
        ["", "全部非模拟模式"],
        ["rules", modeNames.rules],
        ["ocr_rules", modeNames.ocr_rules],
        ["ocr_llm_live", modeNames.ocr_llm_live],
      ],
    ],
  ])
    for (const [v, t] of opts) {
      const o = node("option", t);
      o.value = v;
      s.append(o);
    }
  const refresh = node("button", "刷新本地指标", "button secondary"),
    json = node("a", "质量记录 JSON", "button secondary"),
    excel = node("a", "质量记录 Excel", "button secondary");
  refresh.type = "button";
  json.target = excel.target = "_blank";
  json.rel = excel.rel = "noopener";
  json.download = "FinParse_质量记录.json";
  excel.download = "FinParse_质量记录.xlsx";
  const scope=node("select",undefined,"quality-scope");scope.id="qualityScope";scope.setAttribute("aria-label","质量数据范围");
  for(const [value,label] of [["uploads","上传公告"],["training","训练开发"]]){const o=node("option",label);o.value=value;scope.append(o);}
  scope.hidden=window.FinAuth?.user?.role!=="admin";scope.value="uploads";root.append(scope);
  controls.append(type, mode, refresh, json, excel);
  scope.onchange=()=>{window.FinAuth.qualityScope=scope.value;document.body.dataset.qualityScope=scope.value;last=null;for(const d of Object.values(dynamic))d.replaceChildren();document.getElementById("quality-tab-history").textContent=scope.value==="uploads"?"处理记录":"历史记录";window.dispatchEvent(new Event("qualityscopechange"));load();};
  document.getElementById("quality-tab-history").textContent="处理记录";
  root.append(controls);
  const stateLabel = node("p", "正在读取本地检查记录…", "muted");
  stateLabel.setAttribute("role", "status");
  root.append(stateLabel);
  let sequence = 0,
    controller,
    last = null;
  const pct = (m) =>
    m?.rate === null || m?.rate === undefined
      ? "暂无可计算数据"
      : (m.rate * 100).toFixed(1) + "%";
  const ratio = (m) => `${m?.numerator ?? 0} / ${m?.denominator ?? 0}`;
  const date = (s) =>
    s ? new Date(s).toLocaleString("zh-CN") : "原报告未记录时间";
  const labels = {
    core_source_rules: "旧31份源规则基线",
    OCR_source_rules: "既有OCR原文后处理",
    historical_two: "两份历史响应程序回放",
    complex_six_original: "旧6份原始真实流程",
    complex_six_AI: "旧6份AI核验候选",
    stored_response_program: "既有6份响应程序修订",
    stress_resolved: "旧压力批52份分类处理",
    complex_six_live_v1612: "新6份原始真实流程",
    shared_semantic_replay: "新6份已有响应程序回放",
    historical_semantic_replay: "旧6份已有响应程序回放",
    core_source_rules_v1613: "31份核心源规则报告快照",
    stress_source_v1613: "100份压力批源规则报告快照",
    core_current: "31份核心范围 · 本版源规则",
    stress_current: "100份压力范围 · 本版源规则",
    complex_new_program: "新6份复杂公告 · 本版响应回放",
    complex_old_program: "旧6份复杂公告 · 本版响应回放",
    complex_new_original: "新6份复杂公告 · 原始流程历史记录",
    complex_old_original: "旧6份复杂公告 · 原始流程历史记录",
    complex_live_current: "6份复杂训练公告 · 币种提示第二轮",
    complex_live_guidance_v1: "同6份复杂训练公告 · 源位置提示首轮",
    complex_live_previous_v1616: "历史v1.6.16 · 6份复杂训练真实复验",
    complex_live_target_current: "华侨城1份 · 完整引用链复验",
    complex_live_generalization_current: "8份不同模板 · 原始真实复验",
    complex_generalization_program_current: "同8份模板 · 最新程序候选",
    training_expansion_current: "20份训练开发公告 · 当前候选检查",
    program_replay_current: "20份训练开发公告 · 程序回放新运行",
    complex_live_revalidation_current: "v1.6.28历史8份 · 真实模型复验",
    new_announcement_observation: "本版6份新公告 · 首次处理观察",
    new_observation_program: "同6份首跑公告 · 后续程序回放",
  };
  const statusLabel = (s) =>
    statusNames[s] ||
    {
      passed: "检查通过",
      not_run: "未运行",
      not_checkable: "不可检查",
      cancelled: "已取消",
    }[s] ||
    s;
  const issueFieldLabels = {
    events: "事件记录",
    event_type: "事件类型",
    transaction_anchor: "交易行",
    cumulative_pledged_shares: "累计质押股数",
    cumulative_holding_ratio: "累计占持股比例",
    cumulative_total_capital_ratio: "累计占总股本比例",
  };
  const issueReasonLabels = {
    invalid_field_association: "原文证据与对应交易行不一致",
    invalid_reference: "引用的原文位置不存在",
    page_mismatch: "引用页码与原文位置不一致",
    invalid_or_cross_block_quote: "引用文字与原文区块不一致",
    value_not_supported: "字段值缺少原文直接支持",
    missing_null_reason: "空值未说明原文缺失原因",
    unresolved_transaction_row: "无法唯一确定对应的交易行",
    duplicate_transaction_anchor: "多条事件指向同一交易行",
    missing_transaction_rows: "原文中的部分交易行未形成结果",
  };
  const issueFieldLabel = (field, data) =>
    data.field_labels?.[field] || issueFieldLabels[field] || field || "整份公告";
  const issueReasonLabel = (issue, data) => {
    const rawReason =
      issue.reason || issue.message || issue.reasons?.join("；") || "见运行详情";
    const match = String(rawReason).match(/(?:^|\/)([a-z][a-z0-9_]*):\s*([a-z][a-z0-9_]*)$/i);
    if (!match) return issueReasonLabels[rawReason] || rawReason;
    const [, field, code] = match;
    const reason = issueReasonLabels[code];
    return reason ? issueFieldLabel(field, data) + "：" + reason : rawReason;
  };
  function panel(section, title, definition) {
    const p = node("article", undefined, "panel quality-metric-panel");
    p.append(node("h2", title));
    if (definition) {
      const d = node("details");
      d.append(node("summary", "口径与限制"), node("p", definition, "muted"));
      p.append(d);
    }
    dynamic[section].append(p);
    return p;
  }
  function table(parent, headers, rows) {
    const wrap = node("div", undefined, "quality-table-scroll"),
      t = node("table"),
      head = node("thead"),
      tr = node("tr"),
      body = node("tbody");
    for (const h of headers) tr.append(node("th", h));
    head.append(tr);
    for (const row of rows) {
      const r = node("tr");
      for (const value of row) {
        const td = node("td");
        value instanceof Node
          ? td.append(value)
          : (td.textContent =
              value === null || value === undefined ? "未记录" : String(value));
        r.append(td);
      }
      body.append(r);
    }
    t.append(head, body);
    wrap.append(t);
    parent.append(wrap);
  }
  function resultLink(doc, text = "审阅结果与原文 →") {
    const a = node("a", text, "text-button");
    a.href = hrefFor(doc.announcement_id, doc.run_id);
    return a;
  }
  function announcementCell(doc){
    const meta=state.catalog.find(d=>d.announcement_id===doc.announcement_id);
    const company=doc.company&&!['上传文件','公告文件'].includes(doc.company)?doc.company:'';
    const cell=docCell(meta||{...doc,origin:'uploaded_development',display_identity:{company}}),content=node('div',undefined,'quality-announcement');
    content.dataset.announcementId=doc.announcement_id;content.append(...cell.childNodes);return content;
  }
  window.addEventListener('notice-catalog-updated',()=>{
    if(last?.scope.namespace!=='uploads')return;
    for(const cell of document.querySelectorAll('.quality-announcement')){
      const doc=last.documents.find(d=>d.announcement_id===cell.dataset.announcementId);
      if(doc)cell.replaceChildren(...announcementCell(doc).childNodes);
    }
  });
  function batches(parent, entries, retained) {
    const rows = FinUI.uniqueBatches(entries).map(([key, g]) => {
      const name = node("div", labels[key] || "历史批次记录");
      if (g.version)
        name.append(node("small", "v" + g.version, "batch-version"));
      const scope = node("div", undefined, "batch-scope");
      scope.append(
        node(
          "div",
          [g.scope, g.stage].filter(Boolean).join(" · ") ||
            "原报告未记录范围／阶段",
        ),
      );
      const detail = node("details");
      detail.dataset.key = "group-" + key;
      detail.open = retained.has(detail.dataset.key);
      detail.append(
        node("summary", "口径与阶段详情"),
        node(
          "p",
          [g.source_scope, g.status_counts_basis].filter(Boolean).join("；") ||
            "原报告未记录限制",
          "muted",
        ),
      );
      for (const [stage, counts] of Object.entries(g.stage_status_counts || {}))
        detail.append(
          node(
            "p",
            (stageNames[stage] || stage) +
              "：" +
            (Object.entries(counts)
                .map(([s, n]) => statusLabel(s) + " " + n + "份")
                .join("、") || "无此阶段记录"),
          ),
        );
      scope.append(detail);
      const count = node(
        "div",
        g.documents === undefined ? "未记录" : g.documents + "份",
      );
      count.append(
        node(
          "small",
          g.events === undefined ? "事件数未记录" : g.events + "条事件",
          "batch-count-note",
        ),
      );
      count.append(
        node(
          "small",
          Object.entries(g.status_counts || {})
            .map(([s, n]) => statusLabel(s) + " " + n + "份")
            .join(" · "),
          "batch-count-note",
        ),
      );
      const link = node(
        "a",
        g.source ? "查看报告" : "报告未记录",
        "text-button",
      );
      if (g.source) {
        link.href = fileURL(g.source);
        link.target = "_blank";
        link.rel = "noopener";
      }
      return [name, date(g.recorded_at), scope, count, link];
    });
    table(
      parent,
      ["处理批次", "处理时间", "口径与限制", "处理个数", "查看报告"],
      rows,
    );
    const wrapper=parent.lastElementChild;
    wrapper.classList.add("batch-table");
    const headers=[...wrapper.querySelectorAll("th")].map(n=>n.textContent);
    for(const row of wrapper.querySelectorAll("tbody tr"))
      [...row.children].forEach((cell,index)=>cell.dataset.label=headers[index]);
  }
  function renderUsage(data){
    const runtime = panel(
      "usage",
      "运行效率",
    );
    table(
      runtime,
      ["模式", "已结束运行", "耗时中位数", "解析缓存命中"],
      data.runtime.map((r) => [
        modeNames[r.mode] || r.mode,
        r.ended_runs,
        r.elapsed_median_seconds === null
          ? "暂无数据"
          : r.elapsed_median_seconds.toFixed(2) +
            "秒（" +
            r.elapsed_samples +
            "份）",
        pct(r.parse_cache) + "（" + ratio(r.parse_cache) + "）",
      ]),
    );
    const usage = panel(
        "usage",
        "历史API账本",
      ),
      rows = [];
    for (const u of Object.values(data.usage)) {
      if (!u.available) {
        rows.push([u.pool, "读取失败", u.reason, "—", "—"]);
        continue;
      }
      for (const v of u.models)
        rows.push([
          ({ generative: "生成式", embedding: "向量", rerank: "重排序" }[
            v.pool
          ] || v.pool) +
            " · " +
            v.model,
          {
            completed: "已收响应",
            http_success: "已收响应",
            free_exhausted: "免费额度耗尽",
            uncertain: "发送状态不确定",
            sending: "发送中",
            validation_error: "响应校验失败",
          }[v.state] || v.state,
          v.requests,
          v.known_actual_tokens === 0 && v.unknown_usage_requests
            ? "未知"
            : v.known_actual_tokens.toLocaleString() +
              (v.unknown_usage_requests ? " + 未知" : ""),
          v.unknown_usage_requests + " / " + v.uncertain_requests,
        ]);
    }
    table(
      usage,
      [
        "类别／模型",
        "请求状态",
        "记录请求",
        "已知Token",
        "未知用量／不确定发送",
      ],
      rows,
    );
  }
  function renderUploads(data){
    const opened=new Set([...dynamic.pending.querySelectorAll('details[open][data-upload-issue]')].map(d=>d.dataset.uploadIssue));
    for(const host of Object.values(dynamic))host.replaceChildren();
    const core=panel("overview","上传公告概览"),counts=data.processing.status_counts||{},strip=node("div",undefined,"quality-upload-counts");
    const attention=Object.entries(counts).filter(([key])=>!["not_run","running","queued","completed"].includes(key)).reduce((total,[,value])=>total+value,0);
    for(const [label,value] of [["公告总数",data.scope.selected_documents],["未处理",counts.not_run||0],["处理中",(counts.running||0)+(counts.queued||0)],["处理完成",counts.completed||0],["需关注",attention]]){const item=node("span",label);item.append(node("strong",String(value)));strip.append(item);}core.append(strip);
    const list=panel("overview","公告状态");
    table(list,["公告／公司","运行状态","当前检查","结果"],data.documents.map(d=>[announcementCell(d),statusLabel(d.original_run_status||d.status),({missing_result:"结果缺失",uncheckable:"无法检查"}[d.availability]||statusLabel(d.status)),d.run_id?resultLink(d,"审阅"):"待处理"]));
    const pending=panel("pending","上传公告待处理问题");let n=0;
    for(const d of data.documents){
      const issues=d.failure_triage?.issues||[];
      const rows=issues.length?issues:[...(d.structure_errors||[]),...(d.business?.errors||[]),...Object.values(d.model_semantic_errors||{}).flat()];
      if(!rows.length&&!d.check_error&&!['failed','partial_failure','blocked','interrupted'].includes(d.status))continue;n++;
      const section=node("details"),heading=node("summary",undefined,"quality-repair-summary");section.dataset.uploadIssue=d.announcement_id;section.open=opened.has(d.announcement_id);heading.append(announcementCell(d));section.append(heading);
      if(d.run_id&&window.resultRepairButton){const repair=window.resultRepairButton(d),open=repair.onclick;repair.onclick=event=>{event.preventDefault();event.stopPropagation();open();};heading.append(repair);}
      if(d.run_error)section.append(node("p",d.run_error,"quality-warning"));
      if(d.check_error)section.append(node("p",d.check_error,"quality-warning"));
      if(!rows.length)section.append(node("p",statusLabel(d.status)+"；请打开运行详情核对原因。"));
      table(section,["问题","位置","原因","下一步","原文"],rows.map(x=>{const a=resultLink(d,"定位");const pages=x.pages||x.source_pages||[];if(pages.length)a.href+="&page="+pages[0];return[x.label||x.category||"检查问题",issueFieldLabel(x.path||x.field,data),issueReasonLabel(x,data),x.next_action||"核对字段与原文",a];}));
      if(d.run_id)section.append(resultLink(d,"审阅结果"));pending.append(section);
    }
    if(!n)pending.append(node("p","暂无已记录的待处理问题。","muted"));
    const tasks=panel("history","处理任务");
    table(tasks,["创建时间","方式","任务状态","任务"],(data.tasks||[]).map(j=>{const a=node("a","查看任务","text-button");a.href="#/tasks?job="+j.job_id;return[date(j.created_at),modeNames[j.mode]||j.mode,statusLabel(j.status),a];}));
    const history=panel("history","运行与修正记录");
    table(history,["时间","公告／公司","处理方式","状态","结果"],data.history.map(r=>[date(r.started_at),announcementCell(data.documents.find(d=>d.announcement_id===r.announcement_id)||r),["program_replay","program_correction","manual_correction"].includes(r.processing_origin)?FinUI.sourceLabel(r):modeNames[r.mode]||r.mode,statusLabel(r.status),resultLink(r,"审阅")]));
    renderUsage(data);
  }
  window.addEventListener('result-repaired',()=>load());
  function render(data, release) {
    if(data.scope.namespace==="uploads")return renderUploads(data);
    const retained = new Set(
      [...root.parentElement.querySelectorAll("details[open][data-key]")].map(
        (x) => x.dataset.key,
      ),
    );
    for (const d of Object.values(dynamic)) d.replaceChildren();
    const core = panel("overview", "公告处理概览");
    const grid = node("div", undefined, "quality-overview-strip");
    for (const item of FinUI.overviewCounts(data).slice(0, 2)) {
      const c = node("div", undefined, "quality-overview-item"),
        number = node(
          "strong",
          item.value === null ? "未记录" : String(item.value),
        );
      if (item.value !== null) number.append(node("small", item.unit));
      c.append(node("span", item.label), number);
      if (item.help) c.title = item.help;
      grid.append(c);
    }
    core.append(grid);
    const filled = data.evidence?.valid?.denominator;
    core.append(
      node("p", `有值业务字段 ${filled ?? "未记录"} 项`, "field-count"),
    );
    const extra = Object.entries(data.processing.status_counts || {}).filter(
      ([s]) => !["completed", "quality_failed"].includes(s),
    );
    if (extra.length)
      core.append(
        node(
          "p",
          extra.map(([s, n]) => statusLabel(s) + " " + n + "份").join(" · "),
          "muted",
        ),
      );
    const projection = data.current_projection || release?.current_projection;
    const groups = { ...(release?.groups || {}) };
    if (projection) {
      groups.stress_source_v1613 = projection.groups.stress_current;
      groups.shared_semantic_replay = projection.groups.complex_new_program;
      groups.historical_semantic_replay = projection.groups.complex_old_program;
    }
    const overviewKeys = [
      "stress_source_v1613",
      "complex_new_original",
      "shared_semantic_replay",
      "historical_semantic_replay",
      "complex_live_current",
      "complex_live_target_current",
      "complex_live_generalization_current",
      "complex_generalization_program_current",
      "training_expansion_current",
      "program_replay_current",
      "complex_live_revalidation_current",
    ];
    const records = panel("overview", "处理批次记录");
    batches(
      records,
      overviewKeys.map((k) => [k, groups[k]]),
      retained,
    );
    if (!release)
      panel(
        "overview",
        "批次快照暂不可用",
        "核心指标仍按原接口显示；不使用历史数值代替缺失快照。",
      );
    const pending = panel(
      "pending",
      "核心训练集待处理问题",
    );
    let count = 0;
    for (const doc of data.documents) {
      const issues = doc.failure_triage?.issues || [];
      const legacy = [
        ...(doc.structure_errors || []).map((x) => ({
          ...x,
          label: "结构检查",
        })),
        ...(doc.business?.errors || []).map((x) => ({
          ...x,
          label: "业务检查",
        })),
        ...Object.entries(doc.model_semantic_errors || {}).flatMap(([k, es]) =>
          (es || []).map((x) => ({ ...x, label: k })),
        ),
      ];
      const rows = issues.length ? issues : legacy;
      if (!rows.length && !doc.check_error) continue;
      count++;
      const d = node("details");
      d.dataset.key = "pending-" + doc.announcement_id;
      d.open = retained.has(d.dataset.key);
      d.append(
        node(
          "summary",
          `${doc.company || doc.title || doc.announcement_id} · ${doc.announcement_id} · ${rows.length}条检查记录`,
        ),
        node(
          "p",
          `原登记：${statusLabel(doc.original_run_status || doc.status)}；当前复检：${statusLabel(doc.status)}`,
          "muted",
        ),
      );
      table(
        d,
        ["问题类别", "位置", "原因", "下一步"],
        rows.map((x) => [
          x.label || x.category || "检查问题",
          x.path || "整份公告",
          x.reason || x.message || x.reasons?.join("；") || "见原始检查记录",
          x.next_action || "打开结果核对原文与检查详情",
        ]),
      );
      if (doc.check_error)
        d.append(node("p", doc.check_error, "quality-warning"));
      if (doc.run_id) d.append(resultLink(doc));
      pending.append(d);
    }
    if (!count)
      pending.append(
        node(
          "p",
          "当前筛选范围没有已记录的待处理检查项；不代表独立抽取质量通过。",
          "quality-empty",
        ),
      );
    const sp = panel(
      "pending",
      "压力测试待处理问题",
    );
    sp.append(
      node(
        "p",
        groups.stress_source_v1613
          ? Object.entries(groups.stress_source_v1613.status_counts)
              .filter(([s]) => s !== "completed")
              .map(([s, n]) => statusLabel(s) + " " + n + "份")
              .join("；")
          : "报告暂不可用",
      ),
    );
    if (groups.stress_source_v1613) {
      const a = node("a", "查看压力批逐公告报告", "text-button");
      a.href = fileURL(groups.stress_source_v1613.source);
      sp.append(a);
    }
    for (const row of projection?.pending_stress || []) {
      const detail = node("details");
      detail.dataset.key = "stress-" + row.announcement_id;
      detail.open = retained.has(detail.dataset.key);
      detail.append(
        node(
          "summary",
          `${row.announcement_id} · ${statusLabel(row.status)} · ${row.issues.length} 项`,
        ),
        node(
          "p",
          `${row.scope} · ${row.stage} · v${row.version} · ${date(row.recorded_at)}`,
          "muted",
        ),
      );
      table(
        detail,
        ["字段／位置", "当前候选", "原因", "下一步", "原文入口"],
        row.issues.map((x) => {
          const link = node(
            "a",
            x.pages?.length ? `第 ${x.pages.join("、")} 页 →` : "审阅",
            "text-button",
          );
          link.href = x.review_url || hrefFor(row.announcement_id, row.run_id);
          return [
            `${x.path || "整份公告"} · ${x.location_notice || ""}`,
            (x.current_candidates || [])
              .map((candidate) =>
                x.field
                  ? `${data.field_labels?.[x.field] || x.field}：${raw(candidate.value)}`
                  : `${candidate.subject || "主体尚未确定"}；阶段：${candidate.values?.event_status || "待核"}；项目：${candidate.values?.project_name || "尚未确定"}`,
              )
              .join("；"),
            x.reason,
            x.next_action,
            link,
          ];
        }),
      );
      if(row.follow_up){
        const follow=row.follow_up;
        detail.append(node('h3','补证核查 · 仍待核'),node('p',follow.conclusion),node('p','下一步：'+follow.next_action,'muted'));
        if(follow.required_direct_evidence?.length){
          const needed=node('ul');
          for(const criterion of follow.required_direct_evidence)needed.append(node('li',criterion));
          detail.append(node('p','解除待核所需材料：'),needed);
        }
        const links=node('div',undefined,'row');
        for(const source of follow.sources){const link=node('a',source.title,'text-button');link.href=source.url;link.target='_blank';link.rel='noopener noreferrer';links.append(link);}
        detail.append(links,node('small','核查时间 '+date(follow.checked_at)+'；补充材料未自动进入字段证据。','muted'));
      }
      sp.append(detail);
    }
    const history = panel(
      "history",
      "历史成果与阶段边界",
    );
    history.append(
      node(
        "p",
        `历史AI核验成果 ${data.processing.historical_AI_documents}份（单列，不计运行成功） · AI原页复核接入 ${data.AI_source_reviews?.source_review_documents || 0}份。`,
        "muted",
      ),
    );
    batches(
      history,
      Object.entries(groups).filter(([key]) => !overviewKeys.includes(key)),
      retained,
    );
    const details = node("details", undefined, "panel quality-detail");
    details.dataset.key = "documents";
    details.open = retained.has("documents");
    details.append(
      node(
        "summary",
        "逐公告及逐字段检查明细 · " + data.documents.length + "份",
      ),
    );
    for (const doc of data.documents) {
      const section = node("details");
      section.dataset.key = doc.announcement_id;
      section.open = retained.has(doc.announcement_id);
      section.append(
        node(
          "summary",
          `${doc.company || doc.title || doc.announcement_id} · ${doc.announcement_id} · ${statusLabel(doc.status)}`,
        ),
        node(
          "p",
          `运行：${doc.run_id || "未运行"} · 最终候选 · 原登记 ${statusLabel(doc.original_run_status || doc.status)}／当前复检 ${statusLabel(doc.status)}`,
          "muted",
        ),
      );
      if (doc.run_id) section.append(resultLink(doc));
      if (doc.replay_of) {
        section.append(node("p", `当前修正候选：程序回放 · 原运行登记 ${statusLabel(doc.source_run_status)} · 候选登记 ${statusLabel(doc.original_run_status)} · 当前复检 ${statusLabel(doc.status)}`, "muted"));
        const original = node("a", "查看原运行");
        original.href = hrefFor(doc.announcement_id, doc.replay_of);
        section.append(original);
      }
      if (doc.failure_triage?.issues?.length)
        table(
          section,
          ["类型", "位置", "原因", "下一步"],
          doc.failure_triage.issues.map((x) => [
            x.label,
            x.path,
            x.reason,
            x.next_action,
          ]),
        );
      if (doc.check_error)
        section.append(node("p", doc.check_error, "quality-warning"));
      for (const e of doc.structure_errors || [])
        section.append(node("p", e.path + "：" + e.reason, "quality-warning"));
      for (const e of doc.business?.errors || [])
        section.append(
          node("p", "业务 · " + e.path + "：" + e.reason, "quality-warning"),
        );
      for (const [category, items] of Object.entries(
        doc.model_semantic_errors || {},
      ))
        for (const e of items)
          section.append(
            node(
              "p",
              category +
                " · " +
                (e.reason ||
                  e.message ||
                  e.reasons?.join("；") ||
                  JSON.stringify(e)),
              "quality-warning",
            ),
          );
      if (doc.parse_reliability?.valid === false)
        section.append(
          node(
            "p",
            "原文必需区域失败页：" +
              (doc.parse_reliability.failed_pages || []).join("、"),
            "quality-warning",
          ),
        );
      if (doc.zero_events)
        section.append(
          node("p", "零事件不证明没有遗漏；引用率暂无可计算数据。", "muted"),
        );
      if (doc.field_checks?.length)
        table(
          section,
          ["事件", "字段", "引用状态", "页码", "原因"],
          doc.field_checks.map((f) => [
            f.event_id || "#" + f.event_index,
            data.field_labels?.[f.field] || f.field,
            f.valid ? "引用有效" : "引用无效",
            f.pages.join("、"),
            f.reasons.join("；") || "逐字原文与定位检查通过",
          ]),
        );
      details.append(section);
    }
    dynamic.history.append(details);
    const exceptions = node("details", undefined, "panel quality-detail");
    exceptions.dataset.key = "exceptions";
    exceptions.open = retained.has("exceptions");
    exceptions.append(
      node(
        "summary",
        "检查异常与排除记录 · " + data.check_exceptions.length + "项",
      ),
      node(
        "p",
        JSON.stringify(data.processing.excluded_runs) +
          "；模式筛选排除或未运行 " +
          data.scope.filtered_mode_or_unrun +
          "份",
        "muted",
      ),
    );
    for (const x of data.check_exceptions)
      exceptions.append(
        node(
          "p",
          (x.announcement_id || x.run_id || x.source || "记录") +
            "：" +
            x.reason,
          "quality-warning",
        ),
      );
    dynamic.pending.append(exceptions);
    renderUsage(data);
    const retrieval = panel(
      "usage",
      "开发集检索检查",
    );
    if (data.definitions.retrieval)
      retrieval.append(node("p", "口径与限制：" + data.definitions.retrieval, "muted"));
    if (data.retrieval.available) {
      table(
        retrieval,
        ["方法", "公告命中@5", "页面＋区块命中@10"],
        Object.entries(data.retrieval.scores).map(([m, v]) => [
          {
            keyword: "关键词",
            fusion: "关键词＋向量融合",
            rerank: "融合＋重排序",
          }[m] || m,
          pct(v.announcement_top5) + "（" + ratio(v.announcement_top5) + "）",
          pct(v.page_block_top10) + "（" + ratio(v.page_block_top10) + "）",
        ]),
      );
      retrieval.append(
        node(
          "p",
          "冻结检查时间 " +
            date(data.retrieval.checked_at) +
            "；12个跨公告＋6个公告内问题，不随页面筛选。",
          "muted",
        ),
      );
    } else
      retrieval.append(
        node(
          "p",
          "检索检查不可用：" + data.retrieval.reason,
          "quality-warning",
        ),
      );
  }
  let pollTimer;
  const snapshotLabel = node("p", "", "muted quality-snapshot-state");
  snapshotLabel.setAttribute("role", "status");
  root.append(snapshotLabel);
  async function load(recheck = true) {
    const n = ++sequence;
    clearTimeout(pollTimer);
    controller?.abort();
    controller = new AbortController();
    refresh.disabled = true;
    const selected = { doc_type: type.value, mode: mode.value, scope: scope.value };
    if (last && (last.filters.doc_type !== selected.doc_type || last.filters.mode !== selected.mode)) {
      for (const d of Object.values(dynamic)) d.replaceChildren();
      last = null;
    }
    if (!last) stateLabel.textContent = "正在读取已验证快照…";
    json.classList.add("quality-export-pending");
    excel.classList.add("quality-export-pending");
    const q = new URLSearchParams(selected);
    if (selected.scope === "uploads") q.set("background", "1");
    try {
      const envelope = await api("/api/quality/snapshot?" + q + "&refresh=" + (recheck ? "1" : "0"), undefined, controller.signal);
      if (n !== sequence) return;
      const record = envelope.record, state = envelope.verification;
      if (record) {
        last = record.data;
        render(last, last.release_status);
        const pinned = new URLSearchParams({ ...selected, snapshot_record: record.record_id });
        json.href = "/api/quality/export?" + pinned + "&format=json";
        excel.href = "/api/quality/export?" + pinned + "&format=xlsx";
        json.classList.remove("quality-export-pending");
        excel.classList.remove("quality-export-pending");
      }
      if (record) stateLabel.textContent = `快照 v${record.snapshot_version}　更新于：${date(record.checked_at)}　${scope.value==="uploads"?"当前上传范围":"当前训练范围"} ${record.data.scope.selected_documents} / ${record.data.scope.corpus_documents}份、全局账本 ${envelope.current_usage.available ? envelope.current_usage.requests + " 条" : "未记录"}`;
      snapshotLabel.textContent = state.state === "checking" ? "正在复检，当前显示上次快照。" : state.state === "failed" ? `复检失败：${state.error}。保留上次快照。` : "";
      snapshotLabel.hidden = !snapshotLabel.textContent;
      snapshotLabel.dataset.state = state.state;
      if (!record) stateLabel.textContent = state.state === "failed" ? "质量记录复检失败：" + state.error : "正在首次复检；完成后显示当前筛选指标…";
      if (state.state === "checking") pollTimer = setTimeout(() => load(false), 1000);
      else refresh.disabled = false;
    } catch (e) {
      if (n === sequence && e.name !== "AbortError") {
        stateLabel.textContent = "质量记录读取失败：" + e.message;
        refresh.disabled = false;
      }
    }
  }
  type.onchange = mode.onchange = refresh.onclick = () => load(true);
  window.addEventListener("hashchange", () => {
    if (location.hash.startsWith("#/quality")) load();
  });
  setInterval(() => {
    if (
      location.hash.startsWith("#/quality") &&
      !document.hidden &&
      !refresh.disabled
    )
      load();
  }, 30000);
  if (location.hash.startsWith("#/quality")) load();
})();
