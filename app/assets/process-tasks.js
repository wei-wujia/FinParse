function filteredDocs() {
  const q = $("docSearch").value.trim().toLowerCase(),
    kind = $("docTypeFilter").value;
  const source = $("docSourceFilter").value;
  return state.catalog.filter(
    (d) => (!kind || (kind === "unclassified" ? !names[d.doc_type] : d.doc_type === kind)) && (!source || docSource(d) === source) && (!q || searchMatch(d, q)),
  );
}
function docSource(d) {
  return d.origin === "uploaded_development" ? "uploaded" : d.effective_split === "validation" ? "validation" : "train";
}
async function deleteDoc(d,button) {
  $("deleteDocumentName").textContent = displayTitle(d);
  const dialog = $("deleteDocumentDialog");
  dialog.showModal();
  $("confirmDeleteDocument").onclick = async () => {
    const confirm = $("confirmDeleteDocument");
    confirm.disabled = true;
    try {
      await api("/api/document-delete", {id:d.announcement_id});
      state.selected.delete(d.announcement_id);
      state.uploadQueue = state.uploadQueue.filter(q=>q.result?.announcement_id !== d.announcement_id);
      await loadCatalog();drawUploadQueue();dialog.close();toast("已从登记列表删除，原文件与历史结果已保留，操作已记录");
    } catch(e) { toast(e.message,true); }
    finally { confirm.disabled = false; }
  };
}
function processable(d) { return !!names[d.doc_type]; }
function classificationLabel(d) {
  if (!processable(d)) return "类型待确认";
  return d.classification?.method === "manual" ? "人工指定" :
    d.classification?.method === "local_title_ocr" ? "标题OCR识别" :
    d.classification?.method === "native_pdf_title" ? "自动识别" : "已有登记";
}
function typeEditor(d) {
  const box = el("details", undefined, "type-editor");
  box.append(el("summary", processable(d) ? "更正类型" : "选择类型"));
  const select = el("select");
  select.setAttribute("aria-label", "更正公告类型 " + d.announcement_id);
  select.append(option("请选择类型", ""), ...Object.entries(names).map(([k,v]) => option(v,k)));
  select.value = d.doc_type || "";
  const save = el("button", "保存类型", "text-button");
  save.type = "button";
  save.disabled = !select.value;
  select.onchange = () => { save.disabled = !select.value; };
  save.onclick = async () => {
    select.disabled = save.disabled = true;
    try {
      const result = await api("/api/document-type", {id:d.announcement_id,
        doc_type:select.value,revision:d.classification?.revision || 0});
      for (const q of state.uploadQueue) if (q.result?.announcement_id === d.announcement_id) q.result = result;
      await loadCatalog();
      drawUploadQueue();
      message("类型已保存。后续新任务使用此类型，历史结果保持原样。");
    } catch (e) {
      select.disabled = false;
      save.disabled = !select.value;
      message(e.message, true);
    }
  };
  box.append(select,save);
  return box;
}
function drawDocs() {
  const docs = filteredDocs();
  state.docPage = Math.min(
    state.docPage,
    Math.max(1, Math.ceil(docs.length / PAGE_SIZE)),
  );
  const visible = docs.slice(
    (state.docPage - 1) * PAGE_SIZE,
    state.docPage * PAGE_SIZE,
  );
  const rows = visible.map((d) => {
    const tr = el("tr");
    const td = el("td", undefined, "check-col");
    const c = el("input");
    c.type = "checkbox";
    c.value = d.announcement_id;
    c.checked = state.selected.has(c.value);
    c.disabled = !processable(d);
    if (c.disabled) c.title = "请在左侧上传列表确认类型，再勾选处理";
    c.setAttribute("aria-label", "选择公告 " + d.announcement_id);
    c.onchange = () => {
      c.checked ? state.selected.add(c.value) : state.selected.delete(c.value);
      updateSelection();
    };
    td.append(c);
    tr.append(td, docCell(d));
    const type = el("td");
    type.append(processable(d) ? typeBadge(d.doc_type) : el("span", "类型待确认", "badge orange"));
    if (d.origin === "uploaded_development" && d.can_modify !== false) {
      type.append(el("small", classificationLabel(d), "classification-source"));
      type.title = [d.classification?.reason,d.classification?.evidence].filter(Boolean).join("：");
    }
    tr.append(
      type,
      el(
        "td",
        docSource(d) === "uploaded"
          ? "本地上传"
          : d.effective_split === "validation"
            ? "验证样本"
            : "训练样本",
        "source-tag",
      ),
    );
    const action=el("td",undefined,"delete-col");
    if (d.origin === "uploaded_development" && d.can_modify !== false) {
      const remove=el("button","删除","text-button delete-document");
      remove.type="button";remove.setAttribute("aria-label","删除公告 "+displayTitle(d));
      const busy=state.jobs.some(j=>["queued","running"].includes(j.status)&&j.items.some(i=>i.announcement_id===d.announcement_id))||state.runs.some(r=>r.announcement_id===d.announcement_id&&r.status==="running");
      remove.disabled=busy;remove.title=busy?"公告正在排队或处理中":"从登记列表移出，保留原文件与历史结果";
      remove.onclick=()=>deleteDoc(d,remove);action.append(remove);
    } else { action.append(el("span","—","muted"));action.title="固定样本不可删除"; }
    tr.append(action);
    return tr;
  });
  $("docs").replaceChildren(...rows);
  if (!rows.length)
    empty($("docs"), "没有匹配的公告", "调整筛选条件，或登记新的 PDF。", 5);
  pager("doc", state.docPage, docs.length);
  updateSelection();
}
function updateSelection() {
  const visible = filteredDocs().slice(
    (state.docPage - 1) * PAGE_SIZE,
    state.docPage * PAGE_SIZE,
  ).filter(processable);
  const count = visible.filter((d) =>
    state.selected.has(d.announcement_id),
  ).length;
  $("selectVisible").checked = !!visible.length && count === visible.length;
  $("selectVisible").indeterminate = count > 0 && count < visible.length;
  $("selectVisible").disabled = !visible.length;
  $("selectedCount").textContent = state.selected.size;
  $("clearSelected").disabled = !state.selected.size;
  $("run").disabled =
    !state.selected.size ||
    state.submitting ||
    state.catalog.some((d) => state.selected.has(d.announcement_id) && !processable(d)) ||
    state.jobs.some((j) => j.status === "running") ||
    ($("mode").value === "ocr_llm_live" && !state.live?.ready);
}
function modeHelp() {
  const value = $("mode").value;
  const tips = {
    ocr_rules:
      "保留原生文字，缺失区域使用本地 OCR；规则生成保守候选，不发送 API。",
    rules: "仅使用原生文字，不运行 OCR 或 API；扫描页会保留部分失败状态。",
    ocr_llm: "模拟输出仅检查接口与导出，不属于真实模型推理。",
    ocr_llm_live:
      "优先读取PDF文字，必要时OCR；复用符合条件的已有真实响应，需要时调用百炼模型。结果经程序检查与修正。" +
      (!state.live?.ready
        ? " 当前不可用：" +
          (state.live?.reasons || ["读取运行状态中"]).join("；")
        : " 当前模型：" + state.live.model),
  };
  $("modeHelp").textContent = tips[value] + " 每批最多 100 份。";
  $("modeHelp").className =
    "mode-help" + (value === "ocr_llm_live" ? " real" : "");
  updateSelection();
}
function queueFiles(files) {
  for (const file of files) {
    if (
      state.uploadQueue.some(
        (q) =>
          q.file.name === file.name &&
          q.file.size === file.size &&
          q.file.lastModified === file.lastModified &&
          q.kind === $("uploadType").value,
      )
    )
      continue;
    state.uploadQueue.push({
      file,
      kind: $("uploadType").value,
      status: "waiting",
      reason: "",
    });
  }
  drawUploadQueue();
}
function uploadNotice(q) {
  if (q.status === "waiting") return null;
  if (q.status === "uploading") return {kind:"progress", text:"正在识别公告类型…"};
  if (q.status === "failed") return {kind:"warning", text:"登记失败：" + (q.reason || "请核对文件后重试")};
  if (!q.result || !processable(q.result)) return {kind:"warning", text:"自动分类失败，类型待确认"};
  const manual = q.result.classification?.method === "manual" || q.kind !== "auto";
  return {kind:"success", text:(manual ? "人工分类成功：" : "自动分类成功：") + names[q.result.doc_type] + "，已登记"};
}
function drawUploadNotices() {
  const notices = [];
  for (const q of state.uploadQueue) {
    const status = uploadNotice(q);
    if (!status) continue;
    const notice = el("div", undefined, "upload-notice " + status.kind);
    notice.title = q.file.name;
    const symbol = el("span", status.kind === "success" ? "✅" : status.kind === "warning" ? "⚠️" : "", "notice-symbol");
    symbol.setAttribute("aria-hidden", "true");
    const content = el("div", undefined, "notice-content");
    if (state.uploadQueue.length > 1) content.append(el("small", q.file.name, "notice-file-name"));
    const text = el("span", status.text, "notice-text");
    if (status.kind === "success") {
      const boundary = status.text.indexOf("：") + 1;
      text.replaceChildren(el("span", status.text.slice(0, boundary), "notice-phrase"),
                           el("span", status.text.slice(boundary), "notice-phrase"));
    }
    content.append(text);
    notice.append(symbol, content);
    notices.push(notice);
  }
  $("uploadNotices").replaceChildren(...notices);
}
function drawUploadQueue() {
  $("uploadQueue").replaceChildren(
    ...state.uploadQueue.map((q) => {
      const row = el("div", undefined, "upload-file");
      const info = el("div", undefined, "file-info");
      info.append(
        el("div", q.file.name),
        el(
          "small",
          (q.file.size / 1024 / 1024).toFixed(2) +
            " MB",
        ),
      );
      row.append(icon("file"), info);
      if (!q.result) {
        const select = el("select");
        select.setAttribute("aria-label", "分类方式 " + q.file.name);
        select.append(option("自动识别", "auto"), ...Object.entries(names).map(([k,v]) => option(v,k)));
        select.value = q.kind;
        select.disabled = state.uploading;
        select.onchange = () => { q.kind = select.value; q.status = "waiting"; q.reason = ""; drawUploadQueue(); };
        row.append(select);
      } else if (q.result.origin === "uploaded_development" && q.result.can_modify !== false) row.append(typeEditor(q.result));
      const remove = el("button", "移除", "text-button");
      remove.disabled = state.uploading;
      remove.onclick = () => {
        state.uploadQueue.splice(state.uploadQueue.indexOf(q), 1);
        drawUploadQueue();
      };
      row.append(remove);
      return row;
    }),
  );
  drawUploadNotices();
  $("upload").disabled =
    state.uploading ||
    !state.uploadQueue.some((q) => ["waiting", "failed"].includes(q.status));
}
async function uploadFiles() {
  state.uploading = true;
  drawUploadQueue();
  let passed = 0, confirmed = 0, pending = 0, failed = 0;
  for (const q of state.uploadQueue.filter((q) =>
    ["waiting", "failed"].includes(q.status),
  )) {
    q.status = "uploading";
    q.reason = "";
    drawUploadQueue();
    try {
      if (!q.file.name.toLowerCase().endsWith(".pdf"))
        throw Error("仅接受 PDF 文件");
      if (q.file.size > 25 * 1024 * 1024) throw Error("文件超过 25 MB");
      const bytes = new Uint8Array(await q.file.arrayBuffer());
      let data = "";
      for (let i = 0; i < bytes.length; i += 16384)
        data += String.fromCharCode(...bytes.subarray(i, i + 16384));
      const r = await api("/api/upload", {
        filename: q.file.name,
        base64: btoa(data),
        doc_type: q.kind,
      });
      q.status = r.deduplicated ? "duplicate" : "done";
      q.result = r;
      q.reason = r.classification?.reason || "沿用已有登记类型";
      if (processable(r)) { state.selected.add(r.announcement_id); confirmed++; }
      else { state.selected.delete(r.announcement_id); pending++; }
      passed++;
    } catch (e) {
      q.status = "failed";
      q.reason = e.message;
      failed++;
    }
    drawUploadQueue();
  }
  state.uploading = false;
  drawUploadQueue();
  if (passed) {
    await loadCatalog();
    message("已登记 " + passed + " 份，" + confirmed + " 份已勾选" + (pending ? "；另有 " + pending + " 份类型待确认，请先选择类型。" : "，可开始处理。") + (failed ? " " + failed + " 份登记失败，原因见左侧列表。" : ""), failed > 0);
  } else message("文件登记未完成，逐文件原因见左侧列表。", true);
}
async function startJob() {
  if (state.submitting) return;
  state.submitting = true;
  updateSelection();
  try {
    if (!state.selected.size) throw Error("请先选择公告");
    if (state.selected.size > 100) throw Error("每批最多 100 份，请减少选择");
    const job = await api("/api/jobs", {
      ids: [...state.selected],
      mode: $("mode").value,
    });
    toast("任务已建立，可在任务中心查看进度");
    location.hash = "#/tasks";
    await poll();
    let jobIndex = state.jobs
      .filter(taskMatches)
      .sort(FinUI.newest)
      .findIndex((j) => j.job_id === job.job_id);
    if (jobIndex < 0) {
      $("taskSearch").value = "";
      $("taskStatus").value = "";
      $("taskMode").value = "";
      $("taskScope").value = "formal";
      jobIndex = state.jobs
        .filter(taskMatches)
        .sort(FinUI.newest)
        .findIndex((j) => j.job_id === job.job_id);
    }
    state.taskPage = Math.floor(Math.max(0, jobIndex) / 10) + 1;
    drawJobs();
    const row = $("jobs").querySelector(
      '[data-job-id="' + CSS.escape(job.job_id) + '"]',
    );
    row?.scrollIntoView({ block: "center" });
  } catch (e) {
    message(e.message, true);
    toast(e.message, true);
  } finally {
    state.submitting = false;
    updateSelection();
  }
}
function taskMatches(j) {
  const q = $("taskSearch").value.trim().toLowerCase(),
    filter = $("taskStatus").value;
  const mode = $("taskMode").value, scope = $("taskScope").value || "formal";
  const test = j.task_classification?.kind === "historical_test";
  return (
    (scope === "all" || (scope === "historical_test" ? test : !test)) &&
    (!mode || j.mode === mode) &&
    (!q ||
      [j.job_id, ...j.items.map((i) => i.announcement_id)].some((v) =>
        String(v).toLowerCase().includes(q),
      )) &&
    (!filter ||
      (filter === "attention"
        ? !["running", "completed", "pending", "queued"].includes(j.status)
        : j.status === filter))
  );
}
function drawJobs() {
  const all = state.jobs.filter(taskMatches).sort(FinUI.newest),
    page = FinUI.paginate(all, state.taskPage, 10);
  state.taskPage = page.page;
  const list = page.items,
    container = $("jobs");
  for (const d of container.querySelectorAll("details[data-job]"))
    state.jobOpened.set(d.dataset.job, d.open);
  const retained = state.jobOpened;
  const scroll = window.scrollY;
  const focused = document.activeElement?.dataset?.actionKey;
  const nodes = list.map((j) => {
    const card = el("article", undefined, "job-card");
    card.dataset.jobId = j.job_id;
    const historicalTest = j.task_classification?.kind === "historical_test";
    if (historicalTest) card.append(el("p", "历史测试任务，未生成抽取结果", "historical-test-label"));
    else if (j.task_classification?.warning) card.append(el("p",j.task_classification.warning,"historical-test-label"));
    const summary = el("div", undefined, "job-summary");
    const label = el("div");
    const title = el("div", undefined, "job-title");
    title.append(
      el("span", modeNames[j.mode] || j.mode),
      historicalTest ? el("span","原登记："+(statusNames[j.status]||j.status),"badge neutral") : statusBadge(j.status),
    );
    label.append(
      title,
      el("div", stamp(j.created_at) + " · " + j.job_id, "job-id"),
    );
    const progress = el("div", undefined, "job-progress");
    const finished =
      j.finished_count ??
      j.items.filter((i) => !["pending", "running"].includes(i.status)).length;
    progress.append(el("span", finished + " / " + j.items.length + " 份"));
    const track = el("div", undefined, "progress-track"),
      fill = el("div", undefined, "progress-fill");
    fill.style.width =
      (j.items.length ? (finished / j.items.length) * 100 : 0) + "%";
    track.append(fill);
    progress.append(track);
    summary.append(label, progress);
    card.append(summary);
    const actions = el("div", undefined, "job-action-row");
    if (historicalTest) {
      const original=el("a","原任务 JSON","text-button");
      original.href=fileURL("jobs/"+j.job_id+"/job.json");actions.append(original);
    }
    if (j.can_resume !== false && !historicalTest && !["running", "completed", "pending", "queued"].includes(j.status)) {
      const resume = el("button", "续跑未完成项", "button secondary");
      resume.dataset.actionKey = "resume-" + j.job_id;
      resume.onclick = async () => {
        resume.disabled = true;
        try {
          await api("/api/resume", { job_id: j.job_id });
          toast("未完成项已进入续跑，成功项保持不变");
          await poll();
        } catch (e) {
          toast(e.message, true);
        } finally {
          resume.disabled = false;
        }
      };
      actions.append(resume);
    }
    for (const f of j.exports || []) {
      const link = el(
        "a",
        f.endsWith(".xlsx")
          ? "批量 Excel"
          : f === "batch.json"
            ? "任务 JSON"
            : "结果 JSON",
        "text-button",
      );
      link.href = fileURL("jobs/" + j.job_id + "/" + f);
      actions.append(link);
    }
    card.append(actions);
    const details = el("details");
    details.dataset.job = j.job_id;
    details.open = retained.get(j.job_id) ?? j.status === "running";
    details.ontoggle = () => state.jobOpened.set(j.job_id, details.open);
    details.append(el("summary", "公告明细 · " + j.items.length + " 份"));
    const taskMessage = FinUI.taskMessage(j);
    if (taskMessage) details.append(el("div", taskMessage, "job-message"));
    for (const i of j.items) {
      const item = el("div", undefined, "job-item"),
        left = el("div", undefined, "job-item-details");
      const meta = state.catalog.find(
        (d) => d.announcement_id === i.announcement_id,
      );
      const first = el("div", undefined, "row");
      first.append(
        el(
          "span",
          (meta?.sec_name ? meta.sec_name + " · " : "") + i.announcement_id,
        ),
        statusBadge(i.status),
      );
      left.append(first);
      if (j.current_document === i.announcement_id && j.status === "running")
        left.append(el("small", j.message || "正在处理"));
      if (i.error) left.append(el("small", i.error, "job-item-error"));
      else if (i.status === "partial_failure")
        left.append(
          el(
            "small",
            "解析存在未完成区域，请打开结果查看页码及原因。",
            "job-item-error",
          ),
        );
      if (i.model_response_source) {
        const responseLabel = FinUI.modelResponseLabel({...i,mode:j.mode});
        if (responseLabel !== "本次调用取得的模型响应")
          left.append(el("small", responseLabel));
      }
      if (i.new_api_calls !== undefined) {
        const requests = el("small", FinUI.modelRequestText(i));
        requests.title = "按运行记录统计的新模型请求次数，可含分块、重试或修复请求；响应复用不计新增。失败或发送不确定时以原始调用记录为准。";
        left.append(requests);
      }
      if (i.previous_attempts?.length) {
        const previous = el("details");
        previous.append(
          el("summary", "历史尝试 " + i.previous_attempts.length + " 次"),
          el("pre", JSON.stringify(i.previous_attempts, null, 2)),
        );
        left.append(previous);
      }
      item.append(left);
      const found = state.runs.find((r) => r.run_id === i.run_id);
      const artifactText = historicalTest ? "历史测试任务，未生成抽取结果" : i.artifacts?.result ? "" : FinUI.artifactLabel(i.artifacts);
      if (artifactText) left.append(el("span", artifactText, "artifact-label"));
      const itemActions = el("div", undefined, "job-item-actions");
      if (found) {
        const link = el(
          "a",
          i.artifacts?.result
            ? "查看结果 →"
            : i.artifacts?.parsed
              ? "查看原文与解析 →"
              : "查看原因 →",
          "text-button",
        );
        link.href = hrefFor(i.announcement_id, i.run_id);
        itemActions.append(link);
      }
      for (const [key, name, label] of [
        ["export_json", "export.json", "JSON"],
        ["excel", "result.xlsx", "Excel"],
      ])
        if (i.artifacts?.[key]) {
          const a = el("a", label, "text-button");
          a.href = fileURL("runs/" + i.run_id + "/" + name);
          itemActions.append(a);
        }
      item.append(itemActions);
      details.append(item);
    }
    card.append(details);
    let summaryIndex = 0;
    for (const control of card.querySelectorAll("a,button,summary"))
      if (!control.dataset.actionKey)
        control.dataset.actionKey =
          j.job_id +
          "|" +
          control.tagName +
          "|" +
          (control.getAttribute("href") || String(summaryIndex++));
    return card;
  });
  container.replaceChildren(...nodes);
  $("taskTotal").textContent = all.length + " 个任务";
  const formalScope = ($("taskScope").value || "formal") === "formal";
  $("taskScopeNote").hidden = formalScope;
  $("taskScopeNote").textContent = formalScope
    ? ""
    : "历史测试任务保留原登记状态，仅验证恢复流程，未生成抽取结果；不计正式任务。";
  $("taskRange").textContent = all.length
    ? "共 " + all.length + " 个 · 当前 " + page.start + "—" + page.end + " 个"
    : "共 0 个";
  $("taskPage").textContent = page.page + " / " + page.pages;
  $("taskPrev").disabled = page.page <= 1;
  $("taskNext").disabled = page.page >= page.pages;
  if (!nodes.length)
    empty(
      container,
      "暂无匹配任务",
      state.jobs.length
        ? "调整搜索、状态、抽取方式或任务范围。"
        : "返回公告处理，选择文件并开始处理。",
    );
  if (focused)
    container
      .querySelector('[data-action-key="' + CSS.escape(focused) + '"]')
      ?.focus({ preventScroll: true });
  window.scrollTo({ top: scroll });
}
