"use strict";
window.renderFailureTriage = function (current) {
  document.getElementById("failureTriage")?.remove();
  const t = current.result.processing?.failure_triage;
  if (!t) return;
  const panel = document.createElement("details");
  panel.id = "failureTriage";
  panel.className = "result-notice";
  const summary = document.createElement("summary");
  summary.textContent =
    "处理说明 · 最终候选 · " +
    t.business_disposition +
    " · 待处理 " +
    t.issues.length +
    " 项 · 留空 " +
    t.null_dispositions.length +
    " 项";
  panel.append(summary);
  for (const x of t.issues) {
    const p = document.createElement("p");
    p.textContent = x.label + "：" + x.reason + "；下一步：" + x.next_action;
    panel.append(p);
    const location = document.createElement("p");
    location.className = "muted";
    location.textContent =
      (x.path || "整份公告") +
      " · " +
      (x.pages?.length ? "第 " + x.pages.join("、") + " 页" : "位置尚未确定") +
      " · " +
      (x.location_notice || "原检查记录");
    panel.append(location);
    if (x.source_ids?.length) {
      const button = document.createElement("button");
      button.className = "text-button";
      button.textContent = "定位待处理原文";
      button.onclick = () =>
        focusIssueSources(x.source_ids, x.pages?.[0], x.location_basis);
      panel.append(button);
    }
  }
  for (const x of t.null_dispositions) {
    const p = document.createElement("p");
    p.textContent =
      (current.result.field_labels?.[x.field] || x.field) + "：" + x.reason;
    panel.append(p);
  }
  document.getElementById("reviewChecksContent").append(panel);
};
