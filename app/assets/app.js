function drawIssues() {
  const q = $("issueSearch").value.trim().toLowerCase(),
    status = $("issueStatus").value;
  const records = state.issues.filter(
    (i) =>
      (!status || i.status === status) &&
      (!q ||
        [i.title, i.reason, i.scope, i.id].some((v) =>
          textOf(v || "")
            .toLowerCase()
            .includes(q),
        )),
  );
  const opened = new Set(
    [...$("issues").querySelectorAll("details[open]")].map(
      (d) => d.dataset.issue,
    ),
  );
  const rows = records.map((i) => {
    const card = el("article", undefined, "issue-card"),
      heading = el("div", undefined, "issue-heading");
    heading.append(
      el("h3", i.title),
      el(
        "span",
        i.status,
        "badge " +
          (/已|关闭|解决/.test(i.status) && !/未|待/.test(i.status)
            ? "green"
            : /未|待/.test(i.status)
              ? "orange"
              : "neutral"),
      ),
    );
    card.append(heading, el("p", i.reason || "历史未记录详细原因。"));
    if (i.scope)
      card.append(el("span", "范围：" + textOf(i.scope), "source-tag"));
    const details = el("details");
    details.dataset.issue = i.id;
    details.open = opened.has(i.id);
    details.append(
      el("summary", "来源与更新记录"),
      el(
        "pre",
        JSON.stringify(
          {
            id: i.id,
            evidence: i.evidence,
            updated_at: i.updated_at,
            current_runs: i.current_runs,
            historical_description: i.historical_description_v1610,
            record_scope: i.record_scope,
          },
          null,
          2,
        ),
      ),
    );
    card.append(details);
    return card;
  });
  $("issues").replaceChildren(...rows);
  $("issueTotal").textContent = records.length + " 项记录";
  if (!rows.length) empty($("issues"), "没有匹配记录", "调整状态或搜索条件。");
}
function runtimeInfo() {
  const live = state.live || {};
  const values = [
    ["工作空间", (state.version ? "v" + state.version : "版本未记录") + " · Windows 本地 CPU"],
    ["真实调用", live.ready ? "配置就绪（需主动开始处理）" : "当前不可用"],
    ["当前模型", live.model || "未就绪"],
    ["OCR 引擎", "ONNX PP-OCRv5 mobile · CPU"],
    [
      "运行任务",
      state.jobs.filter((j) => j.status === "running").length + " 个",
    ],
    ["保护模式", "仅已授权免费模型，沿用历史账本"],
  ];
  if (live.reasons?.length)
    values.push(["不可用原因", live.reasons.join("；")]);
  $("runtimeInfo").replaceChildren(
    ...values.map(([k, v]) => {
      const row = el("div", undefined, "runtime-item");
      row.append(el("span", k), el("span", v));
      return row;
    }),
  );
}
async function loadCatalog() {
  const c = await api("/api/catalog");
  state.catalog = c.available;
  state.history = c.history;
  const allowed = new Set(state.catalog.map((d) => d.announcement_id));
  state.selected = new Set([...state.selected].filter((id) => allowed.has(id)));
  $("catalogCount").textContent = state.catalog.filter(processable).length;
  drawDocs();
  drawResults();
  window.dispatchEvent(new Event("notice-catalog-updated"));
}
async function poll() {
  if (state.polling) return;
  state.polling = true;
  try {
    const [s, runs] = await Promise.all([api("/api/status"), api("/api/runs")]);
    if(window.FinAuth?.user && s.viewer && (s.viewer.id!==window.FinAuth.user.id || s.viewer.role!==window.FinAuth.user.role)){window.FinAuth.expired();return;}
    state.version = s.version;
    state.live = s.live;
    state.jobs = s.jobs;
    state.issues = s.issues?.items || [];
    state.runs = runs;
    $("runningCount").textContent = s.jobs.filter(
      (j) => j.status === "running",
    ).length;
    $("navTaskCount").textContent = $("runningCount").textContent;
    $("navTaskCount").hidden = !Number($("runningCount").textContent);
    modeHelp();
    runtimeInfo();
    const hash = JSON.stringify([s.jobs, runs]);
    if (hash !== state.jobHash) {
      state.jobHash = hash;
      drawJobs();
      drawDocs();
    }
    const runHash = JSON.stringify(runs);
    if (runHash !== state.runHash) {
      state.runHash = runHash;
      drawResults();
      if (state.current)
        fillRunHistory(
          state.current.result.document.announcement_id,
          state.run,
        );
    }
    const issueHash = JSON.stringify(state.issues);
    if (issueHash !== state.issueHash) {
      state.issueHash = issueHash;
      const selected = $("issueStatus").value;
      $("issueStatus").replaceChildren(
        option("全部状态", ""),
        ...[...new Set(state.issues.map((i) => i.status))].map((s) =>
          option(s, s),
        ),
      );
      $("issueStatus").value = selected;
      drawIssues();
    }
    state.ready = true;
  } catch (e) {
    message("读取工作空间失败：" + e.message, true);
  } finally {
    state.polling = false;
  }
}
function bind() {
  for (const id of ["mode", "resultMode", "taskMode"])
    for (const option of $(id).options)
      if (modeNames[option.value]) option.textContent = modeNames[option.value];
  window.addEventListener("hashchange", route);
  $("menuToggle").onclick = () => {
    const open = !$("sidebar").classList.contains("open");
    $("sidebar").classList.toggle("open", open);
    $("navOverlay").hidden = !open;
    $("menuToggle").setAttribute("aria-expanded", String(open));
    syncNavAccessibility();
    if (open) $("sidebar").querySelector(".active")?.focus();
  };
  $("navOverlay").onclick = () => {
    navClose();
    $("menuToggle").focus();
  };
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && navClose()) $("menuToggle").focus();
  });
  $("runtimeToggle").onclick = () => {
    runtimeInfo();
    $("runtimeDialog").showModal();
  };
  $("closeRuntime").onclick = () => $("runtimeDialog").close();
  $("dropzone").onclick = () => $("files").click();
  $("dropzone").onkeydown = (e) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      $("files").click();
    }
  };
  $("files").onchange = () => {
    queueFiles($("files").files);
    $("files").value = "";
  };
  for (const event of ["dragenter", "dragover"])
    $("dropzone").addEventListener(event, (e) => {
      e.preventDefault();
      $("dropzone").classList.add("dragging");
    });
  $("dropzone").ondragleave = () => $("dropzone").classList.remove("dragging");
  $("dropzone").ondrop = (e) => {
    e.preventDefault();
    $("dropzone").classList.remove("dragging");
    queueFiles(e.dataTransfer.files);
  };
  $("upload").onclick = uploadFiles;
  $("run").onclick = startJob;
  $("mode").onchange = modeHelp;
  $("docSearch").oninput = $("docTypeFilter").onchange = $("docSourceFilter").onchange = () => {
    state.docPage = 1;
    drawDocs();
  };
  $("selectVisible").onchange = () => {
    const visible = filteredDocs().slice(
      (state.docPage - 1) * PAGE_SIZE,
      state.docPage * PAGE_SIZE,
    );
    for (const d of visible)
      if (processable(d))
      $("selectVisible").checked
        ? state.selected.add(d.announcement_id)
        : state.selected.delete(d.announcement_id);
    drawDocs();
  };
  $("clearSelected").onclick = () => {
    state.selected.clear();
    drawDocs();
  };
  $("docPrev").onclick = () => {
    state.docPage--;
    drawDocs();
  };
  $("docNext").onclick = () => {
    state.docPage++;
    drawDocs();
  };
  for (const id of ["taskSearch", "taskStatus", "taskMode", "taskScope"])
    $(id).addEventListener(id.endsWith("Search") ? "input" : "change", () => {
      state.taskPage = 1;
      drawJobs();
    });
  for (const id of ["resultSearch", "resultType", "resultStatus", "resultMode"])
    $(id).addEventListener(id === "resultSearch" ? "input" : "change", () => {
      state.resultPage = 1;
      drawResults();
    });
  $("taskPrev").onclick = () => {
    state.taskPage--;
    drawJobs();
  };
  $("taskNext").onclick = () => {
    state.taskPage++;
    drawJobs();
  };
  $("resultPrev").onclick = () => {
    state.resultPage--;
    drawResults();
  };
  $("resultNext").onclick = () => {
    state.resultPage++;
    drawResults();
  };
  for (const id of ["issueSearch", "issueStatus"])
    $(id).addEventListener(
      id === "issueSearch" ? "input" : "change",
      drawIssues,
    );
  $("runHistory").onchange = () => {
    const aid = routeInfo().params.get("doc");
    if (aid) location.hash = hrefFor(aid, $("runHistory").value);
  };
  $("stage").onchange = stageChange;
  $("event").onchange = () => {
    buildEvents($("event").value);
    resetEvidence();
    drawFields();
    writeReviewRoute();
  };
  $("compareToggle").onclick = () => {
    if (!state.current) return;
    state.compare = !state.compare;
    if (state.compare) $("stage").value = finalKey();
    buildEvents($("event").value);
    resetEvidence();
    drawFields();
    writeReviewRoute();
  };
  $("compareEvent").onchange = () => {
    state.compareManual =
      $("compareEvent").value === "" ? null : Number($("compareEvent").value);
    resetEvidence();
    drawFields();
    writeReviewRoute();
  };
  $("prev").onclick = () => pageJump(state.page - 1);
  $("next").onclick = () => pageJump(state.page + 1);
  $("pageInput").onchange = () => pageJump(Number($("pageInput").value));
  $("pageInput").onkeydown = (e) => {
    if (e.key === "Enter") pageJump(Number($("pageInput").value));
  };
  $("zoomIn").onclick = () => {
    state.zoom += 0.25;
    applyZoom();
  };
  $("zoomOut").onclick = () => {
    state.zoom -= 0.25;
    applyZoom();
  };
  $("fitWidth").onclick = () => {
    state.zoom = 1;
    applyZoom();
  };
  $("resetSplit").onclick = () => setSplit(40);
  const separator = $("splitHandle");
  separator.onpointerdown = (e) => {
    e.preventDefault();
    separator.setPointerCapture(e.pointerId);
    separator.dataset.dragging = "1";
  };
  separator.onpointermove = (e) => {
    if (separator.dataset.dragging !== "1") return;
    const r = $("reviewSplit").getBoundingClientRect();
    setSplit(((e.clientX - r.left) / r.width) * 100);
  };
  separator.onpointerup = separator.onpointercancel = () =>
    delete separator.dataset.dragging;
  separator.onkeydown = (e) => {
    if (["ArrowLeft", "ArrowRight", "Home"].includes(e.key)) {
      e.preventDefault();
      setSplit(
        e.key === "Home"
          ? 40
          : Number(separator.getAttribute("aria-valuenow")) +
              (e.key === "ArrowRight" ? 2 : -2),
      );
    }
  };
  document
    .querySelectorAll("[data-review-tab]")
    .forEach((b) => (b.onclick = () => setReviewTab(b.dataset.reviewTab)));
}
async function init() {
  if (window.FinAuth) await window.FinAuth.ready;
  bind();
  syncNavAccessibility();
  window.addEventListener("resize", syncNavAccessibility);
  try {
    const split = Number(localStorage.getItem("notice-ui-split")),
      zoom = Number(localStorage.getItem("notice-ui-zoom"));
    if (split >= 30 && split <= 65) setSplit(split);
    if (zoom >= 1 && zoom <= 3) state.zoom = zoom;
  } catch {}
  applyZoom();
  modeHelp();
  empty($("docs"), "读取公告中…", "", 5);
  empty($("resultRows"), "读取结果中…", "", 6);
  route();
  try {
    await loadCatalog();
    await poll();
    await route();
  } catch (e) {
    message(e.message, true);
    toast("工作空间载入失败：" + e.message, true);
  }
  setInterval(poll, 2500);
}
init();
