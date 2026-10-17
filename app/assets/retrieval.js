/* Explicitly submitted, source-only retrieval. Never edits business fields. */
(() => {
  const dialog = document.createElement("dialog");
  dialog.id = "retrievalDialog";
  dialog.className = "retrieval-dialog";
  const node = (tag, text, cls) => {
    const e = document.createElement(tag);
    if (text !== undefined) e.textContent = text;
    if (cls) e.className = cls;
    return e;
  };
  const header = node("div", undefined, "retrieval-heading"),
    heading = node("div"),
    title = node("h2", "原文语义搜索"),
    subtitle = node("p", "", "muted");
  heading.append(title, subtitle);
  const close = node("button", "关闭", "button secondary");
  close.onclick = () => dialog.close();
  header.append(heading, close);
  dialog.append(header);
  const status = node("div", "正在读取索引状态…", "retrieval-status");
  status.setAttribute("role", "status");
  dialog.append(status);
  const form = node("form"),
    query = node("textarea");
  query.id = "semanticQuery";
  query.rows = 2;
  query.maxLength = 600;
  query.required = true;
  query.placeholder = "描述你要找的业务信息，例如：联合体中标金额与成员份额";
  query.setAttribute("aria-label", "语义检索问题");
  const queryLabel = node("label", "检索问题");
  queryLabel.htmlFor = query.id;
  form.append(queryLabel, query);
  const filters = node("div", undefined, "retrieval-filters");
  const input = (label, name, placeholder) => {
    const wrap = node("label", label),
      e = node("input");
    e.id = name;
    e.placeholder = placeholder;
    wrap.append(e);
    filters.append(wrap);
    return e;
  };
  const aid = input("公告ID", "retrievalAid", "全部上传公告"),
    code = input("公司代码", "retrievalCode", "例如 000026"),
    exact = input("关键词", "retrievalExact", "金额、日期、代码或其他原文");
  const typeWrap = node("label", "公告类型"),
    type = node("select");
  type.id = "retrievalType";
  [
    ["", "全部类型"],
    ["pledge", "股权质押"],
    ["bid", "中标"],
    ["equity", "股权变动"],
  ].forEach(([v, t]) => {
    const o = node("option", t);
    o.value = v;
    type.append(o);
  });
  typeWrap.append(type);
  filters.append(typeWrap);
  const fieldWrap = node("label", "字段名称"),
    field = node("select");
  field.id = "retrievalField";
  fieldWrap.append(field);
  filters.append(fieldWrap);
  fieldWrap.hidden = true;
  const modeWrap = node("label", "检索方式"),
    mode = node("select");
  mode.id = "retrievalMode";
  [
    ["hybrid", "语义检索（词嵌入与重排序）"],
    ["keyword", "关键词检索"],
  ].forEach(([v, t]) => {
    const o = node("option", t);
    o.value = v;
    mode.append(o);
  });
  modeWrap.append(mode);
  filters.append(modeWrap);
  form.append(filters);
  const actions = node("div", undefined, "retrieval-actions"),
    submit = node("button", "检索原文", "button primary");
  submit.type = "submit";
  const build = node("button", "更新索引", "button secondary");
  build.type = "button";
  actions.append(submit, build);
  form.append(actions);
  dialog.append(form);
  const summary = node("div", undefined, "retrieval-status"),
    results = node("div", undefined, "retrieval-results");
  results.setAttribute("aria-live", "polite");
  dialog.append(summary, results);
  document.body.append(dialog);
  const candidateBox = node("div", undefined, "retrieval-candidate");
  candidateBox.hidden = true;
  $("reviewBody").prepend(candidateBox);
  let seq = 0,
    controller = null,
    searchResult = null,
    timer = null,
    lastScope = null,
    candidateAid = null,
    locateSeq = 0;
  const dataScope=node("select");dataScope.id="retrievalScope";dataScope.setAttribute("aria-label","检索数据范围");
  for(const [value,label] of [["uploads","上传公告"],["training","训练开发"]]){const o=node("option",label);o.value=value;dataScope.append(o);}header.prepend(dataScope);
  if(window.FinAuth)window.FinAuth.ready.then(()=>{dataScope.hidden=window.FinAuth.user.role!=="admin";});
  dataScope.onchange=()=>{results.replaceChildren();summary.replaceChildren();searchResult=null;aid.value="";refreshStatus();};
  async function refreshStatus() {
    try {
      const s = await api("/api/retrieval/status?scope="+dataScope.value);
      const model = s.models?.embedding;
      const rerank = s.models?.rerank;
      const rerankText = typeof rerank === "string" ? rerank : "暂不可用";
      status.textContent = mode.value === "keyword" || typeof model !== "string"
        ? "当前使用关键词检索"
        : "当前使用 Embedding：" + model + "；Rerank：" + rerankText + (s.semantic_available ? "" : "（索引待更新）");
      if (s.build.state === "building") status.textContent += " · 索引更新中";
      if (s.build.error && s.build.state === "failed") status.textContent += " · 更新失败：" + s.build.error;
      if(s.namespace==="uploads" && s.pending_documents)status.textContent+=" · "+s.pending_documents+" 份待解析";
      build.disabled = s.build.state === "building" || !s.documents;
    } catch (e) {
      status.textContent = "索引状态读取失败：" + e.message;
    }
  }
  mode.onchange = refreshStatus;
  function open(scope = false) {
    if (scope && !state.current) {
      toast("请等待当前公告原文加载完成", true);
      return;
    }
    dataScope.value = scope ? (state.catalog.find(d=>d.announcement_id===state.current.result.document.announcement_id)?.data_scope||"uploads") : "uploads";
    dataScope.disabled=!!scope;
    aid.placeholder=dataScope.value==="uploads"?"全部上传公告":"全部训练公告";
    lastScope =
      (scope && state.current?.result.document.announcement_id) || null;
    title.textContent = lastScope ? "查找相关证据" : "原文语义搜索";
    aid.value = lastScope || "";
    aid.readOnly = !!lastScope;
    query.required = !lastScope;
    code.value = "";
    exact.value = "";
    type.value = "";
    fieldWrap.hidden = !lastScope;
    field.replaceChildren();
    if (lastScope) {
      const labels = state.current.result.field_labels || {},
        names = state.current.result.fields || [];
      for (const key of names) {
        const o = node("option", labels[key] || key);
        o.value = labels[key] || key;
        field.append(o);
      }
      query.value = "";
      subtitle.textContent =
        "仅检索当前公告原文；字段名称和描述用于查找候选，不输入预测值。";
    } else {
      subtitle.textContent = "";
    }
    dialog.showModal();
    refreshStatus();
    clearInterval(timer);
    timer = setInterval(refreshStatus, 5000);
    query.focus();
  }
  dialog.addEventListener("close", () => {
    clearInterval(timer);
  });
  const searchButton = node("button", "语义搜索", "button primary");
  searchButton.id = "semanticSearchOpen";
  searchButton.onclick = () => open(false);
  $("resultIndex").querySelector(".page-heading").append(searchButton);
  const evidenceButton = node("button", "查找相关证据", "button secondary");
  evidenceButton.id = "evidenceSearchOpen";
  evidenceButton.onclick = () => open(true);
  $("reviewWorkspace").querySelector(".review-controls").append(evidenceButton);
  evidenceButton.disabled = !state.current;
  new MutationObserver(() => {
    evidenceButton.disabled = !state.current;
  }).observe($("reviewTitle"), { childList: true, subtree: true });
  build.onclick = async () => {
    build.disabled = true;
    try {
      await api("/api/retrieval/build", {scope:dataScope.value});
      status.textContent =
        "索引任务已提交，成功切片会缓存；原模型抽取流程不变。";
      await refreshStatus();
    } catch (e) {
      status.textContent = "建库失败：" + e.message;
      build.disabled = false;
    }
  };
  form.onsubmit = async (ev) => {
    ev.preventDefault();
    const queryText = (lastScope ? field.value + " " : "") + query.value.trim();
    if (!queryText.trim()) return;
    const n = ++seq;
    controller?.abort();
    controller = new AbortController();
    submit.disabled = true;
    summary.textContent = "正在检索原文…";
    const f = {};
    if (aid.value.trim()) f.announcement_id = aid.value.trim();
    if (code.value.trim()) f.sec_code = code.value.trim();
    if (type.value) f.doc_type = type.value;
    if (exact.value) f.exact_text = exact.value;
    try {
      const s = await api(
        "/api/retrieval/search",
        { query: queryText, filters: f, mode: mode.value, scope:dataScope.value },
        controller.signal,
      );
      if (n !== seq) return;
      searchResult = s;
      render(s);
      refreshStatus();
    } catch (e) {
      if (e.name !== "AbortError" && n === seq) {
        summary.textContent = "检索未完成：" + e.message;
        results.replaceChildren();
      }
    } finally {
      if (n === seq) submit.disabled = false;
    }
  };
  function render(s) {
    results.replaceChildren();
    summary.replaceChildren();
    const tokens = Object.entries(s.new_usage || {})
      .map(
        ([k, v]) =>
          (k === "embedding" ? "向量" : "重排序") +
          " " +
          (v.total_tokens ?? "未报告") +
          " Token",
      )
      .join(" · ");
    summary.append(
      node(
        "p",
        ({ keyword: "关键词", rrf: "关键词＋向量融合", rerank: "融合＋重排序" }[
          s.method
        ] || s.method) +
          " · " +
          (s.cache_source === "query_cache"
            ? "查询缓存回放"
            : Object.values(s.api_cache || {}).includes("response_cache")
              ? "模型响应缓存＋本地排序"
              : "新检索") +
          " · " +
          (s.replay_elapsed_seconds ?? s.elapsed_seconds).toFixed(2) +
          "秒" +
          (tokens
            ? " · " + tokens
            : s.warnings?.length
              ? " · 用量详见账本"
              : " · 本次新增 0 Token"),
      ),
      node(
        "small",
        "索引 " +
          (s.generation || "未建立") +
          " · 向量 " +
          (s.embedding_model || "本次未使用") +
          " · 重排序 " +
          (s.rerank_model || "本次未使用"),
      ),
    );
    const download = node("a", "导出检索记录 JSON", "text-button");
    download.href = "/api/retrieval/export?scope="+dataScope.value+"&id=" + s.search_id;
    download.target = "_blank";
    download.rel = "noopener";
    summary.append(download);
    for (const w of s.warnings || [])
      summary.append(node("p", w, "retrieval-warning"));
    if (!s.candidates.length) {
      results.append(
        node(
          "div",
          "没有匹配原文。请检查精确筛选条件或调整问题描述。",
          "empty-state",
        ),
      );
      return;
    }
    for (const [i, c] of s.candidates.entries()) {
      const card = node("article", undefined, "retrieval-card"),
        top = node("div", undefined, "retrieval-card-top");
      top.append(
        node("strong", i + 1 + ". " + c.company + " · " + c.announcement_id),
        node(
          "span",
          "第" +
            c.pages.join("、") +
            "页 · " +
            (c.origin_labels.ocr ? "OCR识别原文" : "PDF文本层"),
          "candidate-label",
        ),
      );
      card.append(top, node("h3", c.title), node("blockquote", c.text));
      const metrics = Object.entries(c.ranking)
        .map(
          ([k, v]) =>
            (({
              keyword_rank: "关键词名次",
              vector_rank: "向量名次",
              keyword_score: "关键词分数",
              vector_score: "余弦分数",
              rrf_score: "融合分数",
              rerank_score: "重排序分数",
            })[k] || k) +
            ": " +
            (k.endsWith("rank") ? v : Number(v).toFixed(4)),
        )
        .join(" · ");
      card.append(
        node("small", metrics + "（相关性分数，不是正确率）", "muted"),
      );
      const actions = node("div", undefined, "retrieval-actions");
      for (const pn of c.pages) {
        const b = node("button", "定位原文第" + pn + "页", "button secondary");
        b.type = "button";
        b.onclick = () => locate(c, pn);
        actions.append(b);
      }
      card.append(actions);
      results.append(card);
    }
  }
  async function locate(c, pn) {
    dialog.close();
    const target = hrefFor(c.announcement_id, c.run_id, { page: pn });
    location.hash = target;
    const wanted = c.announcement_id + "|" + (c.run_id || ""),
      n = ++locateSeq;
    let attempts = 0;
    async function ready() {
      const route = new URLSearchParams(location.hash.split("?")[1] || "");
      if (
        n !== locateSeq ||
        route.get("doc") !== c.announcement_id ||
        (route.get("run") || null) !== c.run_id
      )
        return;
      if (!state.current || state.activeKey !== wanted) {
        if (++attempts < 100) setTimeout(ready, 100);
        else toast("原文加载超时，请重新选择候选", true);
        return;
      }
      candidateAid = c.announcement_id;
      candidateBox.replaceChildren();
      candidateBox.hidden = false;
      candidateBox.append(
        node("strong", "检索候选 · 未修改字段值或正式证据"),
        node(
          "p",
          "来源：" +
            c.announcement_id +
            " · 区块 " +
            c.references.map((x) => x.block_id).join("、"),
        ),
      );
      const pages = node("div", undefined, "retrieval-actions");
      for (const p of c.pages) {
        const b = node("button", "第" + p + "页", "text-button");
        b.onclick = () => highlight(c, p);
        pages.append(b);
      }
      candidateBox.append(pages, node("blockquote", c.text));
      const hide = node("button", "收起检索候选", "text-button");
      hide.onclick = () => {
        candidateBox.hidden = true;
        state.refs = [];
        drawRects();
      };
      candidateBox.append(hide);
      highlight(c, pn);
    }
    ready();
  }
  function highlight(c, pn) {
    if (state.current?.result.document.announcement_id !== c.announcement_id)
      return;
    state.refs = c.references
      .filter((x) => x.page === pn)
      .map((x) => x.block_id);
    state.focusEvidence = true;
    setReviewTab("original");
    pageJump(pn);
    drawRects();
  }
  window.addEventListener("hashchange", () => {
    if (
      new URLSearchParams(location.hash.split("?")[1] || "").get("doc") !==
      candidateAid
    )
      candidateBox.hidden = true;
  });
  $("fields").addEventListener("click", () => {
    candidateBox.hidden = true;
  });
})();
