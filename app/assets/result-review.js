function fileURL(path) {
  return "/files/" + path.split("/").map(encodeURIComponent).join("/");
}
const auditReasonLabels = {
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
function auditReasonText(issue) {
  const reason = issue?.reason || issue?.reasons?.join("；") || JSON.stringify(issue);
  const match = String(reason).match(/(?:^|\/)([a-z][a-z0-9_]*):\s*([a-z][a-z0-9_]*)$/i);
  if (!match) return auditReasonLabels[reason] || reason;
  const [, field, code] = match;
  const fieldLabel = state.current?.result.field_labels?.[field] || field;
  return auditReasonLabels[code] ? fieldLabel + "：" + auditReasonLabels[code] : reason;
}
function allRecords() {
  const records = state.runs.map((r) => ({
    ...r,
    meta: state.catalog.find((d) => d.announcement_id === r.announcement_id) ||
      state.history.find((d) => d.announcement_id === r.announcement_id) || {
        announcement_id: r.announcement_id,
        title: r.announcement_id,
      },
  }));
  for (const h of state.history)
    records.push({
      announcement_id: h.announcement_id,
      doc_type: h.doc_type,
      run_id: "",
      mode: "historical",
      status: "historical",
      started_at: "",
      meta: h,
    });
  return records;
}
function resultRecords() {
  return FinUI.selectRuns(allRecords(), {
    mode: $("resultMode").value,
    status: $("resultStatus").value,
    kind: $("resultType").value,
    query: $("resultSearch").value.trim().toLowerCase(),
    matches: searchMatch,
  });
}
function drawResults() {
  const records = resultRecords();
  state.resultPage = Math.min(
    state.resultPage,
    Math.max(1, Math.ceil(records.length / PAGE_SIZE)),
  );
  const nodes = records
    .slice((state.resultPage - 1) * PAGE_SIZE, state.resultPage * PAGE_SIZE)
    .map((r) => {
      const tr = el("tr");
      tr.append(docCell(r.meta));
      const type = el("td");
      type.append(typeBadge(r.doc_type));
      const run = el("td");
      run.append(statusBadge(r.status));
      tr.append(
        type,
        run,
        el("td", r.event_count ?? "—", "number-cell"),
        el("td", stamp(r.finished_at || r.started_at), "date-cell"),
      );
      const action = el("td"),
        link = el(
          "a",
          r.status === "failed" ? "查看原因" : "审阅",
          "text-button",
        );
      link.href = hrefFor(r.announcement_id, r.run_id);
      action.append(link);
      tr.append(action);
      return tr;
    });
  $("resultRows").replaceChildren(...nodes);
  if (!nodes.length)
    empty(
      $("resultRows"),
      "暂无匹配结果",
      "调整筛选条件；同一公告的不同运行保留在运行历史中。",
      6,
    );
  pager("result", state.resultPage, records.length);
  $("resultCount").textContent = new Set([
    ...state.runs
      .filter((r) =>
        ["completed", "quality_failed", "partial_failure"].includes(r.status),
      )
      .map((r) => r.announcement_id),
    ...state.history.map((h) => h.announcement_id),
  ]).size;
}
function stagePayload(key) {
  const s = state.current?.result.stages?.[key];
  return s?.payload || s?.candidate?.payload || null;
}
function finalKey() {
  if (state.current?.result.stages?.ai_source_review) return "ai_source_review";
  const keys = Object.keys(state.current?.result.stages || {});
  return keys.includes("final") ? "final" : keys.at(-1);
}
function rawKey() {
  return ["raw_model", "raw", "rules_raw", "original_final"].find((k) => stagePayload(k));
}
function activePayload() {
  return stagePayload(state.compare ? finalKey() : $("stage").value);
}
function activeEvent() {
  return activePayload()?.events?.[Number($("event").value)] || null;
}
function eventName(e, i) {
  return (
    i +
    1 +
    ". " +
    (e.subject_name ||
      e.shareholder_name ||
      e.project_name ||
      e.record_id ||
      "事件") +
    (e.record_id ? " · " + e.record_id : "")
  );
}
function selectedCompareEvent() {
  return state.compare && state.compareManual !== null
    ? stagePayload(rawKey())?.events?.[state.compareManual] || null
    : null;
}
async function loadDocument(aid, run, params) {
  const seq = ++state.loadSeq;
  state.loadAbort?.abort();
  state.loadAbort = new AbortController();
  state.imageAbort?.abort();
  document.getElementById("parseReliability")?.remove();
  state.current = null;
  state.focusEvidence = false;
  $("pageViewport").scrollTo({ top: 0, left: 0 });
  $("fieldsScroll").scrollTo({ top: 0 });
  state.activeKey = aid + "|" + run;
  state.pageKey = null;
  state.run = run;
  state.refs = [];
  state.field = null;
  state.compare = false;
  state.compareManual = null;
  $("reviewTitle").textContent = "读取结果…";
  $("reviewMeta").textContent = "";
  $("reviewTags").replaceChildren();
  $("reviewChecks").open = false;
  $("reviewChecks").hidden = true;
  $("reviewStatusLine").hidden = true;
  document.getElementById("failureTriage")?.remove();
  $("reviewTitle").classList.remove("expanded");
  $("titleToggle").setAttribute("aria-expanded", "false");
  $("titleToggle").textContent = "展开完整标题";
  $("reviewFailure").hidden = true;
  $("reviewBody").hidden = true;
  $("jsonlink").hidden = true;
  $("excellink").hidden = true;
  $("historyExport").hidden = true;
  $("stage").replaceChildren();
  $("stage").disabled = true;
  $("compareToggle").disabled = true;
  $("resultNotice").textContent = "正在加载所选公告与原文…";
  fillRunHistory(aid, run);
  const info = state.runs.find((r) => r.run_id === run);
  if (
    run &&
    info &&
    ["failed", "blocked", "running", "interrupted"].includes(info.status)
  ) {
    if (seq === state.loadSeq) showRunFailure(info);
    return;
  }
  try {
    const p = new URLSearchParams({ id: aid });
    if (run) p.set("run", run);
    const current = await api(
      "/api/document?" + p,
      undefined,
      state.loadAbort.signal,
    );
    if (seq !== state.loadSeq) return;
    if (current.result.document.announcement_id !== aid)
      throw Error("公告与响应不一致，拒绝显示旧结果");
    state.current = current;
    state.reviewInfo = info;
    $("reviewBody").hidden = false;
    $("stage").disabled = false;
    const m = current.result.document;
    const meta =
      state.catalog.find((d) => d.announcement_id === aid) ||
      state.history.find((d) => d.announcement_id === aid) ||
      m;
    const title = displayTitle(meta) || m.title || aid;
    $("reviewTitle").textContent = title;
    $("reviewTitle").title = title;
    $("reviewMeta").textContent =
      (meta.sec_name || meta.company || m.sec_name || "") +
      " · " +
      aid +
      " · " +
      current.parsed.pages.length +
      " 页" +
      (info ? " · " + stamp(info.finished_at || info.started_at) : "");
    const registered = statusBadge(info?.status || "historical");
    registered.prepend(info?.replay_of ? "修正运行状态：" : "运行状态：");
    $("reviewTags").replaceChildren(typeBadge(m.doc_type), registered);
    const source = el(
      "span",
      FinUI.sourceLabel(info),
      "source-tag" +
        (info?.mode === "ocr_llm"
          ? " mock"
          : info?.mode === "ocr_llm_live"
            ? " real"
            : ""),
    );
    $("reviewTags").append(source);
    if (info?.replay_of) {
      $("reviewTags").append(el("span", "程序修正结果", "source-tag"));
      const sourceRun = el("a", "原运行 · " + (statusNames[info.source_run_status] || info.source_run_status), "text-button");
      sourceRun.href = hrefFor(aid, info.replay_of);
      sourceRun.title = "保留来源运行的登记状态；该运行当前阶段复检见其审阅页";
      $("reviewTags").append(sourceRun);
    }
    $("jsonlink").hidden = !run || info?.artifacts?.export_json !== true;
    $("excellink").hidden = !run || info?.artifacts?.excel !== true;
    $("historyExport").hidden = !!run;
    if (run) {
      $("jsonlink").href = fileURL("runs/" + run + "/export.json");
      $("excellink").href = fileURL("runs/" + run + "/result.xlsx");
    }
    $("resultNotice").className =
      "result-notice" +
      (["quality_failed", "partial_failure"].includes(info?.status)
        ? " error"
        : "");
    $("resultNotice").textContent =
      "运行状态：" +
      (statusNames[info?.status] || "历史AI核验") +
      " · " +
      FinUI.sourceLabel(info) +
      "；" +
      FinUI.modelRequestText(info);
    if (info?.replay_of) {
      $("resultNotice").append(document.createTextNode(" 程序修正结果；来源运行状态：" + (statusNames[info.source_run_status] || info.source_run_status) + "。"));
      const original = el("a", "查看原运行", "text-button");
      original.href = hrefFor(aid, info.replay_of);
      $("resultNotice").append(original);
    }
    $("stage").replaceChildren(
      ...Object.keys(current.result.stages).map((k) =>
        option(stageNames[k] || k, k),
      ),
    );
    $("stage").value = finalKey();
    $("compareToggle").disabled = !rawKey() || !stagePayload(finalKey());
    resetEvidence();
    applyReviewParams(params, true);
    window.renderFailureTriage?.(current);
    window.updateReviewStatus?.();
    window.mountResultRepairButton?.(current);
  } catch (e) {
    if (e.name === "AbortError" || seq !== state.loadSeq) return;
    showRunFailure(
      info || {
        announcement_id: aid,
        doc_type: state.history.find((h) => h.announcement_id === aid)
          ?.doc_type,
        status: "failed",
        error: e.message,
      },
    );
  }
}
function fillRunHistory(aid, run) {
  const items = state.runs.filter((r) => r.announcement_id === aid);
  const opts = items.map((r) =>
    option(
      stamp(r.started_at) +
        " · " +
        FinUI.sourceLabel(r) +
        " · " +
        (statusNames[r.status] || r.status) +
        " · " +
        r.run_id.slice(-8),
      r.run_id,
    ),
  );
  if (state.history.some((h) => h.announcement_id === aid))
    opts.push(option("历史 AI 核验 · 归档结果", ""));
  if (!opts.some((o) => o.value === run))
    opts.push(option(run ? "运行 " + run : "归档结果", run));
  $("runHistory").replaceChildren(...opts);
  $("runHistory").value = run;
}
function showRunFailure(info) {
  const meta =
    state.catalog.find((d) => d.announcement_id === info.announcement_id) || {};
  $("reviewTitle").textContent = meta.title || info.announcement_id;
  $("reviewMeta").textContent =
    info.announcement_id + " · " + stamp(info.started_at);
  $("reviewTags").replaceChildren(
    typeBadge(info.doc_type || meta.doc_type || "—"),
    statusBadge(info.status || "failed"),
  );
  $("reviewFailure").hidden = false;
  $("reviewBody").hidden = true;
  empty(
    $("reviewFailure"),
    statusNames[info.status] || "无法读取结果",
    info.error ||
      textOf(
        info.errors ||
          "本次没有可审阅结果。请选择其他运行历史或到任务中心查看原因。",
      ),
  );
  $("resultNotice").textContent =
    "失败记录保持可见，不将未生成结果的运行显示为成功。";
  $("resultNotice").className = "result-notice error";
  $("detail").textContent = JSON.stringify(info, null, 2);
}
function applyReviewParams(params, initial = false) {
  if (!state.current) return;
  const stage = params.get("stage");
  if (stage && state.current.result.stages[stage]) $("stage").value = stage;
  state.compare = params.get("compare") === "1" && !!rawKey();
  if (state.compare) $("stage").value = finalKey();
  const page = Number(params.get("page"));
  state.page =
    Number.isInteger(page) &&
    page >= 1 &&
    page <= state.current.parsed.pages.length
      ? page
      : 1;
  buildEvents(params.get("event"));
  const manual = params.get("compare_event");
  if (state.compare && manual !== null) {
    const n = Number(manual);
    if (
      Number.isInteger(n) &&
      n >= 0 &&
      n < (stagePayload(rawKey())?.events?.length || 0)
    )
      state.compareManual = n;
  }
  $("compareEvent").value =
    state.compareManual === null ? "" : String(state.compareManual);
  drawFields();
  const field = params.get("field");
  if (field && activeEvent()?.evidence?.[field]) {
    selectEvidence(activeEvent(), field, $("stage").value, state.page);
  }
  const sources = (params.get("sources") || "").split(",").filter(Boolean);
  if (sources.length) {
    focusIssueSources(
      sources,
      Number(params.get("page")),
      params.get("location_basis"),
    );
  }
  if (initial || !state.pageKey) showPage();
  else showPage();
}
function focusIssueSources(ids, page, basis) {
  if (!state.current) return;
  const blocks = state.current.parsed.pages
    .flatMap((p) => p.blocks)
    .filter((b) => ids.includes(b.block_id));
  state.refs = blocks.map((b) => b.block_id);
  state.focusEvidence = true;
  $("evidencePanel").hidden = false;
  if (blocks.some((b) => b.page === page)) state.page = page;
  else if (blocks.length) state.page = blocks[0].page;
  $("evidenceSource").textContent =
    basis === "diagnostic_context"
      ? "诊断上下文 · 尚未证明争议字段"
      : "待处理问题原文 · 定位不表示检查通过";
  $("quote").textContent = blocks
    .map((b) => `第 ${b.page} 页 · ${b.block_id}\n${b.text}`)
    .join("\n\n");
  $("evidenceDetails").hidden = false;
  $("evidencePages").replaceChildren(
    ...[...new Set(blocks.map((b) => b.page))].map((p) => {
      const button = el("button", `第 ${p} 页`, "field-evidence-button");
      button.onclick = () => pageJump(p);
      return button;
    }),
  );
  $("evidenceTrace").textContent = JSON.stringify(
    { basis, source_ids: state.refs, location_is_not_field_proof: true },
    null,
    2,
  );
  showPage();
}
function buildEvents(wanted) {
  const events = activePayload()?.events || [];
  const old = wanted ?? $("event").value;
  const options = events.map((e, i) => option(eventName(e, i), i));
  $("event").replaceChildren(...options);
  $("event").disabled = !events.length;
  $("event").value = options.some((o) => o.value === old)
    ? old
    : events.length
      ? "0"
      : "";
  const rawEvents = stagePayload(rawKey())?.events || [];
  $("compareEvent").replaceChildren(
    option("请选择原始事件（不按行序配对）", ""),
    ...rawEvents.map((e, i) => option(eventName(e, i), i)),
  );
  const current = activeEvent();
  const finalEvents = activePayload()?.events || [];
  const matches = rawEvents
    .map((e, i) => (e.record_id && e.record_id === current?.record_id ? i : -1))
    .filter((i) => i >= 0);
  const unique =
    current?.record_id &&
    finalEvents.filter((e) => e.record_id === current.record_id).length === 1 &&
    matches.length === 1;
  state.compareManual = unique ? matches[0] : null;
  $("compareEvent").value =
    state.compareManual === null ? "" : String(state.compareManual);
  $("compareHint").textContent = unique
    ? "已按唯一事件 ID 对应。差异高亮仅用于审阅，不修改结果。"
    : "";
  $("compareHint").hidden = !unique;
}
function resetEvidence() {
  state.field = null;
  state.refs = [];
  document
    .querySelectorAll(".field-row.selected")
    .forEach((e) => e.classList.remove("selected"));
  $("evidencePages").replaceChildren();
  $("evidenceSource").textContent = "";
  $("quote").textContent = "";
  $("evidencePanel").hidden = true;
  $("evidenceDetails").hidden = true;
  drawRects();
}
function stageChange() {
  state.compare = false;
  state.compareManual = null;
  $("compareToggle").setAttribute("aria-pressed", "false");
  buildEvents("0");
  resetEvidence();
  drawFields();
  writeReviewRoute();
}
function drawValue(td, event, field, evidenceKey) {
  if (!event) {
    td.append(el("span", "未选择对应事件", "null-value"));
    return;
  }
  const value = event[field];
  td.append(
    el(
      "div",
      raw(value),
      value === null || value === undefined
        ? "null-value"
        : value === false
          ? "value-false"
          : "",
    ),
  );
  if (value === null || value === undefined)
    td.append(
      el(
        "div",
        event.null_reasons?.[field] || "历史未提供具体原因，保留待核。",
        "null-reason",
      ),
    );
  td.title = "原标准值：" + raw(value);
  td.tabIndex = 0;
  td.setAttribute(
    "aria-label",
    (state.current.result.field_labels[field] || field) +
      "：" +
      raw(value) +
      "，查看原文证据",
  );
  td.onclick = () => selectEvidence(event, field, evidenceKey);
  td.onkeydown = (e) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      selectEvidence(event, field, evidenceKey);
    }
  };
}
function drawFields() {
  if (!state.current) return;
  const payload = activePayload(),
    event = activeEvent(),
    compareEvent = selectedCompareEvent();
  $("compareToggle").setAttribute("aria-pressed", String(state.compare));
  $("compareBar").hidden = !state.compare;
  $("stage").disabled = state.compare;
  $("fields").closest("table").classList.toggle("comparing", state.compare);
  const head = el("tr");
  for (const label of state.compare
    ? [
        "字段",
        stageNames[rawKey()] || "原始结果",
        "最终结果",
        "证据",
      ]
    : ["字段", "字段值", "原文证据"])
    head.append(el("th", label));
  $("fieldsHead").replaceChildren(head);
  $("fieldCount").textContent =
    (state.current.result.fields?.length || 0) + " 个字段";
  $("scopeSummary").textContent =
    "范围：" +
    (payload?.scope_label || "未生成范围判断") +
    " · " +
    (payload?.scope_reason || "历史范围理由缺失，保留待核。");
  const audit =
    state.current.stage_checks?.stages?.[
      state.compare ? finalKey() : $("stage").value
    ];
  if (audit) {
    const labels = {
      passed: "本阶段检查通过",
      quality_failed: "本阶段质量检查未通过",
      partial_failure: "必需原文部分解析失败",
      not_checkable: "本阶段不可检查",
    };
    const notice = el(
      "div",
      labels[audit.status] || audit.status,
      "result-notice" + (audit.status === "passed" ? "" : " error"),
    );
    for (const [cat, es] of Object.entries(audit.errors_by_category || {})) {
      if (es?.length)
        notice.append(
          el(
            "p",
            ({
              format: "格式",
              evidence: "证据",
              business: "业务",
              parse: "原文解析",
            }[cat] || cat) +
              "：" +
              es
                .slice(0, 8)
                .map(auditReasonText)
                .join("；") +
              (es.length > 8 ? "（共" + es.length + "项，见详细记录）" : ""),
          ),
        );
    }
    $("scopeSummary").append(notice);
  }
  window.renderParseReliability?.(state.current, state.reviewInfo);
  window.updateReviewStatus?.();
  if (event?.temporal_scope)
    $("scopeSummary").append(
      el("p", "事件时间口径：" + event.temporal_scope, "result-notice"),
    );
  $("detail").textContent = JSON.stringify(
    {
      current_stage_checks: state.current.stage_checks,
      selected_event: event,
      table_relations:
        state.current.parsed.table_structure ||
        state.current.parsed.multitype_structure,
      native_cell_recovery: state.current.parsed.native_cell_recovery,
      scope_label: payload?.scope_label,
      scope_reason: payload?.scope_reason,
      selected_stage: state.compare ? finalKey() : $("stage").value,
      stage:
        state.current.result.stages[
          state.compare ? finalKey() : $("stage").value
        ],
      processing: state.current.result.processing,
      source_trace: state.current.result.source_trace,
      parse_summary: state.current.parsed.pages.map((p) => ({
        page: p.page,
        status: p.parse_status,
        review_flags: p.review_flags,
        regions: p.regions,
      })),
    },
    null,
    2,
  );
  $("fields").replaceChildren();
  if (!event) {
    const mode = state.runs.find((r) => r.run_id === state.run)?.mode;
    let title = "当前阶段未识别事件";
    if (mode === "ocr_llm") title = modeNames.ocr_llm + " · 零事件";
    else if (payload?.scope_label?.includes("非目标"))
      title = "非目标公告 · 零事件";
    else if (!payload) title = "当前阶段未生成有效结果";
    else if (payload?.scope_label?.includes("待")) title = "范围待核 · 零事件";
    empty(
      $("fields"),
      title,
      payload?.scope_reason ||
        "请查看处理状态与范围说明，零事件不表示业务质量已通过。",
      state.compare ? 4 : 3,
    );
    return;
  }
  const rows = state.current.result.fields.map((f) => {
    const row = el("tr", undefined, "field-row");
    row.dataset.field = f;
    const changed =
      state.compare &&
      compareEvent &&
      JSON.stringify([event[f], event.null_reasons?.[f]]) !==
        JSON.stringify([compareEvent[f], compareEvent.null_reasons?.[f]]);
    if (changed) row.classList.add("changed");
    if (state.field === f) row.classList.add("selected");
    row.append(el("td", state.current.result.field_labels[f] || f));
    if (state.compare) {
      const original = el("td");
      drawValue(original, compareEvent, f, rawKey());
      row.append(original);
    }
    const value = el("td");
    drawValue(value, event, f, state.compare ? finalKey() : $("stage").value);
    row.append(value);
    const evidence = el("td"),
      ev = event.evidence?.[f] || {},
      pages = array(ev.page).filter(
        (p) =>
          Number.isInteger(p) &&
          p >= 1 &&
          p <= state.current.parsed.pages.length,
      );
    if (pages.length) {
      for (const pg of [...new Set(pages)]) {
        const b = el("button", "第 " + pg + " 页", "field-evidence-button");
        b.setAttribute(
          "aria-label",
          (state.current.result.field_labels[f] || f) + "的第" + pg + "页证据",
        );
        b.onclick = () =>
          selectEvidence(
            event,
            f,
            state.compare ? finalKey() : $("stage").value,
            pg,
          );
        evidence.append(b);
      }
    } else
      evidence.append(
        el(
          "span",
          event[f] === null ? "未披露 / 见空值原因" : "无有效肯定证据",
          event[f] === null ? "evidence-missing" : "evidence-error",
        ),
      );
    row.append(evidence);
    row.onclick = (e) => {
      if (!e.target.closest("button,td[tabindex]"))
        selectEvidence(event, f, state.compare ? finalKey() : $("stage").value);
    };
    return row;
  });
  $("fields").append(...rows);
}
function selectEvidence(event, field, key, page) {
  const ev = event?.evidence?.[field] || {};
  state.field = field;
  state.refs = array(ev.block_ids);
  state.focusEvidence = true;
  document
    .querySelectorAll(".field-row")
    .forEach((r) => r.classList.toggle("selected", r.dataset.field === field));
  const pages = [...new Set(array(ev.page))].filter(
    (p) =>
      Number.isInteger(p) && p >= 1 && p <= state.current.parsed.pages.length,
  );
  $("evidenceSource").textContent = stageNames[key] || key;
  $("evidencePanel").hidden = false;
  $("quote").textContent =
    array(ev.quotes).map(textOf).join("\n\n") ||
    (event[field] === null
      ? event.null_reasons?.[field] || "该字段为空，历史未记录原因。"
      : "该字段没有有效原文引文，保留待核。");
  $("evidencePages").replaceChildren(
    ...pages.map((pg) => {
      const b = el("button", "第 " + pg + " 页", "field-evidence-button");
      b.onclick = () => {
        state.page = pg;
        writeReviewRoute();
        showPage();
      };
      b.dataset.page = pg;
      return b;
    }),
  );
  const blocks = state.current.parsed.pages.flatMap((p) =>
    p.blocks
      .filter((b) => state.refs.includes(b.block_id))
      .map((b) => ({
        page: p.page,
        block_id: b.block_id,
        bbox: b.bbox,
        source: b.source,
        confidence: b.confidence,
      })),
  );
  const trace = array(state.current.result.source_trace).filter(
    (x) => x.field === field || x.record_id === event.record_id,
  );
  $("evidenceTrace").textContent = JSON.stringify(
    {
      field,
      event_id: event.record_id,
      stage: key,
      evidence: ev,
      blocks,
      related_source_trace: trace,
      rule_protocol_changes: array(
        state.current.result.processing?.rule_protocol_changes,
      ),
      rule_structure_trace: array(
        state.current.result.processing?.rule_structure_adaptation
          ?.evidence_adapter_trace,
      ).filter((x) => x.record_id === event.record_id && x.field === field),
    },
    null,
    2,
  );
  $("evidenceDetails").hidden = false;
  if (pages.length) state.page = page && pages.includes(page) ? page : pages[0];
  writeReviewRoute();
  showPage();
  if (window.innerWidth < 900) setReviewTab("original");
}
function drawRects() {
  const box = $("imagebox");
  box.querySelectorAll(".rect").forEach((e) => e.remove());
  const page = state.current?.parsed.pages[state.page - 1];
  if (!page) return;
  for (const block of page.blocks.filter(
    (b) =>
      state.refs.includes(b.block_id) &&
      Array.isArray(b.bbox) &&
      b.bbox.length === 4,
  )) {
    const [x0, y0, x1, y1] = block.bbox;
    if (
      !page.width ||
      !page.height ||
      [x0, y0, x1, y1].some((v) => !Number.isFinite(v))
    )
      continue;
    const rect = el("div", undefined, "rect");
    rect.style.left = (x0 / page.width) * 100 + "%";
    rect.style.top = (y0 / page.height) * 100 + "%";
    rect.style.width = ((x1 - x0) / page.width) * 100 + "%";
    rect.style.height = ((y1 - y0) / page.height) * 100 + "%";
    rect.dataset.blockId = block.block_id;
    box.append(rect);
  }
  if (state.focusEvidence && !box.hidden && box.querySelector(".rect")) {
    const rect = box.querySelector(".rect"),
      viewport = $("pageViewport"),
      r = rect.getBoundingClientRect(),
      v = viewport.getBoundingClientRect();
    viewport.scrollBy({
      top: r.top - v.top - 70,
      left:
        r.left < v.left
          ? r.left - v.left - 20
          : r.right > v.right
            ? r.right - v.right + 20
            : 0,
    });
    state.focusEvidence = false;
  }
}
function pageControls() {
  const total = state.current?.parsed.pages.length || 0;
  $("pageInput").value = state.page;
  $("pageInput").max = total;
  $("pageTotal").textContent = "/ " + total;
  $("pageNo").textContent = "第 " + state.page + " 页 / 共 " + total + " 页";
  $("prev").disabled = state.page <= 1;
  $("next").disabled = state.page >= total;
  const page = state.current?.parsed.pages[state.page - 1];
  $("pageSource").textContent = page
    ? {
        native: "原生文字",
        ocr: "本地 OCR",
        ocr_complete: "OCR 已完成",
        parsed: "已解析",
        partial_failure: "部分失败",
        ocr_required: "需要 OCR",
      }[page.parse_status] ||
      page.parse_status ||
      "原文页面"
    : "";
  $("evidencePages")
    .querySelectorAll("button")
    .forEach((b) =>
      b.classList.toggle("active", Number(b.dataset.page) === state.page),
    );
}
async function showPage() {
  if (!state.current) return;
  pageControls();
  drawRects();
  const aid = state.current.result.document.announcement_id,
    key = aid + "|" + state.run + "|" + state.page;
  if (state.pageKey === key) return;
  state.pageKey = key;
  state.imageAbort?.abort();
  state.imageAbort = new AbortController();
  const request = state.imageAbort;
  const p = new URLSearchParams({ id: aid, page: state.page });
  if (state.run) p.set("run", state.run);
  $("imageState").hidden = false;
  $("imageState").className = "image-state";
  $("imageState").textContent = "正在载入原文页…";
  $("imagebox").hidden = true;
  try {
    const r = await fetch("/api/page?" + p, { signal: request.signal });
    if (!r.ok) {
      let reason = "原文页读取失败";
      try {
        reason = (await r.json()).error || reason;
      } catch {}
      throw Error(reason);
    }
    const blob = await r.blob();
    if (state.pageKey !== key || request.signal.aborted) return;
    const previous = state.imageURL;
    state.imageURL = URL.createObjectURL(blob);
    $("pageImage").onload = () => {
      if (state.pageKey !== key) return;
      $("imageState").hidden = true;
      $("imagebox").hidden = false;
      drawRects();
      if (previous) URL.revokeObjectURL(previous);
    };
    $("pageImage").onerror = () => {
      if (state.pageKey === key) imageError("原文图片无法显示，请重试。", key);
    };
    $("pageImage").alt =
      (state.current.result.document.title || aid) +
      "，第 " +
      state.page +
      " 页";
    $("pageImage").src = state.imageURL;
    applyZoom();
  } catch (e) {
    if (e.name !== "AbortError" && state.pageKey === key)
      imageError(e.message, key);
  }
}
function imageError(reason, key) {
  $("imageState").hidden = false;
  $("imageState").className = "image-state error";
  $("imageState").replaceChildren(el("p", reason));
  const retry = el("button", "重新载入原页", "button secondary");
  retry.onclick = () => {
    if (state.pageKey === key) {
      state.pageKey = null;
      showPage();
    }
  };
  $("imageState").append(retry);
  const m = state.catalog.find(
    (d) => d.announcement_id === state.current?.result.document.announcement_id,
  );
  if (m?.filename) {
    const a = el("a", "下载原 PDF", "button secondary");
    a.href = fileURL("data/pdfs/" + m.filename);
    a.style.marginLeft = "8px";
    $("imageState").append(a);
  }
}
function pageJump(n) {
  if (!state.current) return;
  const total = state.current.parsed.pages.length;
  if (!Number.isInteger(n) || n < 1 || n > total) {
    toast("页码须在 1—" + total + " 之间", true);
    pageControls();
    return;
  }
  state.page = n;
  writeReviewRoute();
  showPage();
}
function applyZoom() {
  state.zoom = Math.max(1, Math.min(3, state.zoom));
  $("imagebox").style.width = state.zoom * 100 + "%";
  $("zoomLabel").textContent =
    state.zoom === 1 ? "适合宽度" : Math.round(state.zoom * 100) + "%";
  $("zoomOut").disabled = state.zoom <= 1;
  $("zoomIn").disabled = state.zoom >= 3;
  try {
    localStorage.setItem("notice-ui-zoom", state.zoom);
  } catch {}
  if (state.refs.length) {
    state.focusEvidence = true;
    drawRects();
  }
}
function setSplit(value) {
  const percent = Math.max(30, Math.min(65, value));
  document.documentElement.style.setProperty("--field-width", percent + "%");
  $("splitHandle").setAttribute("aria-valuenow", Math.round(percent));
  try {
    localStorage.setItem("notice-ui-split", percent);
  } catch {}
}
function setReviewTab(tab) {
  $("reviewSplit").classList.toggle("show-original", tab === "original");
  document.querySelectorAll("[data-review-tab]").forEach((b) => {
    b.classList.toggle("active", b.dataset.reviewTab === tab);
    b.setAttribute("aria-pressed", String(b.dataset.reviewTab === tab));
  });
}
