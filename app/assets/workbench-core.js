"use strict";
const BRAND_NAME = document.querySelector(
  'meta[name="application-name"]',
).content;
// Presentation only. Extraction, evidence values and exports remain server-owned.
const $ = (id) => document.getElementById(id);
const names = { pledge: "股权质押", bid: "中标", equity: "股权变动" };
const views = {
  process: "公告处理",
  tasks: "任务中心",
  results: "结果审阅",
  quality: "质量记录",
  audit: "操作审计",
};
const modeNames = {
  ...FinUI.modeNames,
  historical: "历史 AI 核验",
  ai_source_review: "AI原页复核参考",
  ocr_fault_fixture: "故障注入验收（不计生产统计）",
};
const statusNames = {
  running: "处理中",
  pending: "等待处理",
  queued: "等待处理",
  completed: "处理完成",
  quality_failed: "质量检查未通过",
  partial_failure: "部分失败",
  failed: "处理失败",
  blocked: "处理受阻",
  interrupted: "处理中断",
  historical: "历史 AI 核验",
  cancelled: "已取消",
};
const stageNames = {
  manual_correction: "人工修正",
  program_correction: "程序修正",
  original_final: "历史处理结果",
  reference_recheck_v167: "同值引用重查（无新推理）",
  ai_source_review: "AI原页复核候选（独立阶段）",
  original_candidate: "原自动候选",
  rules_raw: "规则初稿",
  raw_model: "模型初稿",
  reference_repaired: "引用校正",
  model_repaired: "模型校正",
  source_program: "程序校正",
  source_program_before_v150: "日期 / 币种修订前",
  final: "最终结果",
  rules: "规则结果",
  mock: FinUI.modeNames.ocr_llm,
  raw: "历史原始模型",
  reference: "历史引用修复",
  references: "历史引用修复",
  model_repair: "历史模型修复",
  source_processed: "历史源程序处理",
  source_repaired_v1429: "v1.4.29 源证据修订",
  source_repaired_v1428: "v1.4.28 源证据修订",
  previous_verified: "上一版 AI 核验",
  source: "历史源修订",
  verified: "历史 AI 核验",
};
const state = {
  catalog: [],
  history: [],
  runs: [],
  jobs: [],
  issues: [],
  live: null,
  selected: new Set(),
  uploadQueue: [],
  uploading: false,
  submitting: false,
  docPage: 1,
  resultPage: 1,
  taskPage: 1,
  jobOpened: new Map(),
  current: null,
  activeKey: null,
  run: null,
  page: 1,
  field: null,
  refs: [],
  compare: false,
  compareManual: null,
  loadSeq: 0,
  loadAbort: null,
  imageAbort: null,
  imageURL: null,
  pageKey: null,
  zoom: 1,
  polling: false,
  ready: false,
  jobHash: null,
  runHash: null,
  issueHash: null,
};
const PAGE_SIZE = 12;
function el(tag, text, cls) {
  const e = document.createElement(tag);
  if (text !== undefined) e.textContent = String(text);
  if (cls) e.className = cls;
  return e;
}
function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  const use = document.createElementNS(svg.namespaceURI, "use");
  use.setAttribute("href", "#i-" + name);
  svg.append(use);
  svg.setAttribute("aria-hidden", "true");
  return svg;
}
function option(text, value) {
  const o = el("option", text);
  o.value = value;
  return o;
}
function array(v) {
  return Array.isArray(v) ? v : v === undefined || v === null ? [] : [v];
}
function textOf(v) {
  return typeof v === "string" ? v : JSON.stringify(v);
}
function raw(v) {
  return v === undefined
    ? "字段未提供"
    : v === null
      ? "空值"
      : typeof v === "boolean"
        ? v
          ? "是（true）"
          : "否（false）"
        : typeof v === "object"
          ? JSON.stringify(v)
          : String(v);
}
function statusBadge(status) {
  const colors = {
    completed: "green",
    running: "blue",
    pending: "neutral",
    quality_failed: "orange",
    partial_failure: "orange",
    failed: "red",
    blocked: "orange",
    interrupted: "orange",
    historical: "violet",
  };
  return el(
    "span",
    statusNames[status] || status,
    "badge status-badge status-" + status + " " + (colors[status] || "neutral"),
  );
}
function typeBadge(kind) {
  return el("span", names[kind] || kind, "badge type-badge type-" + kind);
}
function stamp(s) {
  if (!s) return "—";
  const date = new Date(s);
  return Number.isNaN(date.getTime())
    ? s
    : date.toLocaleString("zh-CN", {
        month: "2-digit",
        day: "2-digit",
        hour: "2-digit",
        minute: "2-digit",
        hour12: false,
      });
}
function searchMatch(d, q) {
  return [
    d.announcement_id,
    d.title,
    displayTitle(d),
    d.sec_name,
    d.company,
    d.sec_code,
    d.original_filename,
    d.display_identity?.company,
    d.display_identity?.sec_code,
    d.display_identity?.source_announcement_id,
  ].some((v) =>
    String(v || "")
      .toLowerCase()
      .includes(q),
  );
}
async function api(url, data, signal) {
  const r = await fetch(url, {
    headers:{"X-FinParse-Activity":window.FinAuth?.takeActivity?.()||"0"},
    ...(data
      ? {
          method: "POST",
          headers: { "Content-Type": "application/json", "X-CSRF-Token": window.FinAuth?.csrf || "", "X-FinParse": "1", "X-FinParse-Origin": location.origin },
          body: JSON.stringify(data),
        }
      : {}),
    signal,
  });
  const v = await r.json();
  if (r.status === 401 || r.status === 428) { window.FinAuth?.expired(); throw Error("会话已失效，请重新登录"); }
  if (!r.ok) throw Error(v.error || "请求失败：" + r.status);
  return v;
}
let toastTimer;
function toast(message, error = false) {
  $("toast").textContent = message;
  $("toast").className = "toast" + (error ? " error" : "");
  $("toast").hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(
    () => ($("toast").hidden = true),
    error ? 6500 : 3500,
  );
}
function message(text, error = false) {
  $("processMessage").textContent = text;
  $("processMessage").className = "inline-message" + (error ? " error" : "");
  $("processMessage").hidden = false;
}
function empty(target, title, description, colspan) {
  const node = el("div", undefined, "empty-state");
  node.append(el("strong", title), el("p", description || ""));
  if (colspan) {
    const tr = el("tr"),
      td = el("td");
    td.colSpan = colspan;
    td.append(node);
    tr.append(td);
    target.replaceChildren(tr);
  } else target.replaceChildren(node);
}
function displayTitle(meta) {
  const registered = state.catalog.find((d) => d.announcement_id === meta.announcement_id);
  if (meta.origin === "uploaded_development" || registered?.origin === "uploaded_development")
    return registered?.title || meta.title || "公告标题待识别";
  const filename =
    meta.filename ||
    state.catalog.find((d) => d.announcement_id === meta.announcement_id)
      ?.filename ||
    "";
  const m = filename.match(/^\d{4}-\d{2}-\d{2}_\d{6}_.+?_(.+)_\d+\.pdf$/i);
  return m ? m[1] : meta.title || meta.announcement_id;
}
function docCell(meta) {
  const td = el("td");
  const title = el("div", displayTitle(meta), "doc-title");
  title.title = [displayTitle(meta),meta.original_filename].filter(Boolean).join("\n原文件：");
  const line = el("div", undefined, "doc-meta");
  if (meta.origin === "uploaded_development") {
    const identity=meta.display_identity || {};
    const code=identity.source_announcement_id ? "公告ID " + identity.source_announcement_id :
      identity.sec_code ? "证券代码 " + identity.sec_code :
      identity.announcement_number ? "公告编号 " + identity.announcement_number : "编码待识别";
    line.append(el("strong",identity.company || "企业待识别"),el("span",code));
    line.title=["本地内部编号："+meta.announcement_id,
      identity.source_announcement_id ? "来源公告ID取自原文件名，已比对证券代码与标题，未联网核验" : "",
      identity.sec_code ? "证券代码："+identity.sec_code : "",
      identity.announcement_number ? "PDF公告编号："+identity.announcement_number : "",
      "原文件："+(meta.original_filename||meta.filename)].filter(Boolean).join("\n");
    line.tabIndex=0;line.setAttribute("aria-label",line.textContent+"；"+line.title);
  } else {
    line.append(el("strong", meta.sec_name || meta.company || "公告文件"),el("span", meta.announcement_id));
  }
  td.append(title, line);
  return td;
}
function routeInfo() {
  const [path, query = ""] = location.hash.replace(/^#\/?/, "").split("?");
  return {
    view: views[path] ? path : "process",
    params: new URLSearchParams(query),
  };
}
function hrefFor(aid, run, extra = {}) {
  const p = new URLSearchParams({ doc: aid });
  if (run) p.set("run", run);
  for (const [k, v] of Object.entries(extra))
    if (v !== null && v !== undefined && v !== "") p.set(k, v);
  return "#/results?" + p.toString();
}
function writeReviewRoute() {
  if (!state.current) return;
  const p = routeInfo().params;
  p.set("doc", state.current.result.document.announcement_id);
  state.run ? p.set("run", state.run) : p.delete("run");
  p.set("stage", $("stage").value);
  p.set("event", $("event").value);
  p.set("page", state.page);
  state.compare ? p.set("compare", "1") : p.delete("compare");
  if (state.compareManual !== null) p.set("compare_event", state.compareManual);
  else p.delete("compare_event");
  window.history.replaceState(null, "", "#/results?" + p.toString());
}
function syncNavAccessibility() {
  const closed = innerWidth < 900 && !$("sidebar").classList.contains("open");
  $("sidebar").inert = closed;
  closed
    ? $("sidebar").setAttribute("aria-hidden", "true")
    : $("sidebar").removeAttribute("aria-hidden");
}
function navClose() {
  const wasOpen = $("sidebar").classList.contains("open");
  $("sidebar").classList.remove("open");
  $("navOverlay").hidden = true;
  $("menuToggle").setAttribute("aria-expanded", "false");
  syncNavAccessibility();
  return wasOpen;
}
async function route() {
  const { view, params } = routeInfo();
  const nextLocation =
    view + "|" + (params.get("doc") || "") + "|" + (params.get("run") || "");
  if (state.viewLocation !== nextLocation) {
    window.scrollTo({ top: 0 });
    state.viewLocation = nextLocation;
  }
  for (const key of Object.keys(views)) $("view-" + key).hidden = key !== view;
  document.querySelectorAll("[data-nav]").forEach((a) => {
    a.classList.toggle("active", a.dataset.nav === view);
    a.dataset.nav === view
      ? a.setAttribute("aria-current", "page")
      : a.removeAttribute("aria-current");
  });
  $("pageCrumb").textContent = views[view];
  document.title = BRAND_NAME + " · " + views[view];
  if (view === "audit") loadAudit();
  if (navClose()) $("menuToggle").focus();
  if (view === "results" && params.get("doc")) {
    const aid = params.get("doc"),
      run = params.get("run") || "";
    const key = aid + "|" + run;
    $("resultIndex").hidden = true;
    $("reviewWorkspace").hidden = false;
    if (state.ready) {
      if (state.activeKey !== key || !state.current)
        await loadDocument(aid, run, params);
      else applyReviewParams(params);
    }
  } else {
    state.loadSeq++;
    state.loadAbort?.abort();
    if (!state.current) state.activeKey = null;
    $("resultIndex").hidden = false;
    $("reviewWorkspace").hidden = true;
  }
}
function pager(prefix, page, total) {
  const max = Math.max(1, Math.ceil(total / PAGE_SIZE));
  $(prefix + "Page").textContent = page + " / " + max;
  $(prefix + "Prev").disabled = page <= 1;
  $(prefix + "Next").disabled = page >= max;
  $(prefix + "Range").textContent = total
    ? "共 " +
      total +
      " 份 · 当前 " +
      ((page - 1) * PAGE_SIZE + 1) +
      "—" +
      Math.min(page * PAGE_SIZE, total) +
      " 份"
    : "共 0 份";
}
