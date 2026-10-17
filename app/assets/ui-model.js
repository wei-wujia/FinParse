"use strict";
// Pure presentation policies. No transport, business checks, or inference.
(function (root) {
  const modeNames = Object.freeze({
    rules: "规则抽取（仅文本）",
    ocr_rules: "规则抽取（含OCR）",
    ocr_llm_live: "AI模型抽取",
    ocr_llm: "流程模拟（测试）",
  });
  const stamp = (r) => r.started_at || r.created_at || "";
  const newest = (a, b) =>
    stamp(b).localeCompare(stamp(a)) ||
    String(b.run_id || b.job_id || "").localeCompare(
      String(a.run_id || a.job_id || ""),
    );
  function selectRuns(
    records,
    {
      mode = "preferred",
      status = "",
      kind = "",
      query = "",
      matches = () => true,
    } = {},
  ) {
    const grouped = new Map();
    for (const r of [...records].sort(newest)) {
      if (
        mode === "preferred" &&
        (r.mode === "ocr_llm" || r.mode === "ocr_fault_fixture")
      )
        continue;
      if (mode && mode !== "preferred" && r.mode !== mode) continue;
      if (
        (status && r.status !== status) ||
        (kind && r.doc_type !== kind) ||
        (query && !matches(r.meta, query))
      )
        continue;
      if (!grouped.has(r.announcement_id)) grouped.set(r.announcement_id, r);
    }
    return [...grouped.values()];
  }
  function sourceLabel(r) {
    if (r?.processing_origin === "manual_correction") return "人工修正";
    if (r?.processing_origin === "program_correction") return "程序修正";
    if (r?.processing_origin === "program_replay") return "程序回放";
    if (!r || r.mode === "historical") return "历史 AI 核验 · 归档";
    if (r.mode === "ocr_llm") return modeNames.ocr_llm + " · 非真实推理";
    if (r.mode === "ocr_rules") return modeNames.ocr_rules;
    if (r.mode === "rules") return modeNames.rules;
    if (r.mode === "ai_source_review" || r.is_reference)
      return "AI原页核验参考";
    if (r.model_response_source) {
      if (/回读|回放|复用/.test(r.model_response_source)) return "已有响应回放";
      if (
        /真实请求|真实 HTTP|新增HTTP|新增真实HTTP|真实调用/.test(
          r.model_response_source,
        )
      )
        return "AI大模型抽取";
      return r.model_response_source;
    }
    return "来源未记录";
  }
  function paginate(items, page, size = 12) {
    const pages = Math.max(1, Math.ceil(items.length / size)),
      current = Math.min(Math.max(1, page), pages);
    return {
      page: current,
      pages,
      total: items.length,
      start: items.length ? (current - 1) * size + 1 : 0,
      end: Math.min(current * size, items.length),
      items: items.slice((current - 1) * size, current * size),
    };
  }
  function artifactLabel(a) {
    if (!a) return "文件可用性无法确认";
    if (a.result) return "有结构化结果";
    if (a.parsed) return "仅有解析原文";
    return "结果文件缺失";
  }
  function taskMessage(job) {
    if (job.task_classification?.kind === "historical_test")
      return "仅验证任务恢复与成功项跳过，未执行公告抽取；原登记状态保留。";
    const message = String(job.message || "").trim();
    if (message === "批量处理结束；结果仍需业务复核") return "";
    return message || (["pending", "queued"].includes(job.status) ? "等待处理" : job.status === "running" ? "正在处理" : "");
  }
  function modelResponseLabel(record) {
    if (!record?.model_response_source) return "来源未记录";
    if (record.model_response_source === "真实请求收件不完整；保留失败/不确定记录")
      return "模型响应未完整取得；失败或待确认记录已保留";
    const source = sourceLabel(record);
    if (source === "AI大模型抽取") return "本次调用取得的模型响应";
    if (source === "已有响应回放") return "复用已有模型响应";
    return source;
  }
  function modelRequestText(record) {
    const count = record?.new_api_calls;
    return "本次模型请求：" + (Number.isInteger(count) && count >= 0 ? count + "次" : "未记录");
  }
  function overviewCounts(data) {
    return [
      {
        label: "处理完成",
        value: data.processing?.status_counts?.completed ?? 0,
        unit: "份",
      },
      {
        label: "质量检查未通过",
        value: data.processing?.status_counts?.quality_failed ?? 0,
        unit: "份",
      },
      {
        label: "结构错误",
        value: data.structure?.error_count ?? null,
        unit: "项",
      },
      {
        label: "不可检查",
        value: data.structure?.uncheckable ?? null,
        unit: "份",
        help: "缺少可检查的结果或检查发生异常，不能据此判断公告无法处理。",
      },
    ];
  }
  function uniqueBatches(entries) {
    const seen = new Set();
    return entries.filter(([, g]) => {
      if (!g) return false;
      const identity = g.source || g;
      if (seen.has(identity)) return false;
      seen.add(identity);
      return true;
    });
  }
  const api = {
    modeNames,
    newest,
    selectRuns,
    sourceLabel,
    paginate,
    artifactLabel,
    taskMessage,
    modelResponseLabel,
    modelRequestText,
    overviewCounts,
    uniqueBatches,
  };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.FinUI = api;
})(typeof window === "undefined" ? {} : window);
