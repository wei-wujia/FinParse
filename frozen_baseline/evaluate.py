#!/usr/bin/env python3
"""Evaluate extracted events against the reviewed seed annotations."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import statistics
from collections import Counter
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
GOLD_DIR = ROOT / "data" / "selected_30" / "annotations"
PRED_DIR = ROOT / "data" / "selected_30" / "predictions" / "full"
REPORT_DIR = ROOT / "reports"
FIELDS = [
    "event_type", "shareholder_name", "shareholder_role", "pledged_shares", "pledge_start_date",
    "pledge_end_date", "is_supplementary_pledge", "is_extension", "shareholder_holding_ratio",
    "total_share_capital_ratio", "cumulative_pledged_shares", "cumulative_holding_ratio",
    "cumulative_total_capital_ratio", "pledgee", "pledge_purpose", "financing_amount",
]


def norm(value: object) -> object:
    if isinstance(value, str):
        return re.sub(r"[\s（）()]", "", value).replace("至", "").replace("止", "")
    if isinstance(value, float):
        return round(value, 6)
    return value


def key(event: dict) -> tuple:
    return norm(event.get("shareholder_name")), event.get("pledged_shares"), event.get("event_type")


def load_gold() -> tuple[dict, dict]:
    docs = {item["announcement_id"]: item for item in json.loads((GOLD_DIR / "文档级标注.json").read_text(encoding="utf-8"))}
    events = {}
    for line in (GOLD_DIR / "事件级标注.jsonl").read_text(encoding="utf-8").splitlines():
        item = json.loads(line)
        events.setdefault(item["document"]["announcement_id"], []).append(item["event"])
    return docs, events


def match_events(gold: list[dict], pred: list[dict]) -> tuple[list[tuple[dict, dict]], list[dict], list[dict]]:
    unmatched = pred[:]
    pairs = []
    missed = []
    for expected in gold:
        candidates = [item for item in unmatched if key(item) == key(expected)]
        if not candidates:
            candidates = [item for item in unmatched if item.get("pledged_shares") == expected.get("pledged_shares") and norm(item.get("shareholder_name")) == norm(expected.get("shareholder_name"))]
        if candidates:
            actual = candidates[0]
            unmatched.remove(actual)
            pairs.append((expected, actual))
        else:
            missed.append(expected)
    return pairs, missed, unmatched


def ratio(tp: int, denominator: int) -> float:
    return round(tp / denominator, 4) if denominator else 1.0


def evaluate(pred_dir: Path) -> dict:
    gold_docs, gold_events = load_gold()
    predictions = {path.stem: json.loads(path.read_text(encoding="utf-8")) for path in pred_dir.glob("*.json")}
    classification_correct = 0
    field_tp = field_pred = field_gold = 0
    exact_events = evidence_correct = matched_total = 0
    normalization_correct = normalization_total = 0
    unsupported = filled = 0
    event_tp = event_pred = event_gold = 0
    by_field = {field: Counter() for field in FIELDS}
    elapsed = []
    for announcement_id, document in gold_docs.items():
        prediction = predictions[announcement_id]
        expected_scope = document["scope_label"]
        actual_scope = prediction["document"]["scope_label"]
        classification_correct += expected_scope == actual_scope or (document["review_status"] == "待复核" and actual_scope == "待复核")
        gold = gold_events.get(announcement_id, [])
        pred = prediction["events"]
        pairs, missed, extra = match_events(gold, pred)
        event_tp += len(pairs)
        event_gold += len(gold)
        event_pred += len(pred)
        matched_total += len(pairs)
        for expected, actual in pairs:
            exact = True
            for field in FIELDS:
                gv, pv = expected.get(field), actual.get(field)
                if gv is not None:
                    field_gold += 1
                    by_field[field]["gold"] += 1
                if pv is not None:
                    field_pred += 1
                    by_field[field]["pred"] += 1
                    filled += 1
                    if not actual.get("evidence", {}).get(field, {}).get("block_ids"):
                        unsupported += 1
                if gv is not None and pv is not None and norm(gv) == norm(pv):
                    field_tp += 1
                    by_field[field]["tp"] += 1
                elif norm(gv) != norm(pv):
                    exact = False
                if field in {"pledged_shares", "pledge_start_date", "pledge_end_date", "shareholder_holding_ratio", "total_share_capital_ratio"} and gv is not None:
                    normalization_total += 1
                    normalization_correct += norm(gv) == norm(pv)
            exact_events += exact
            gold_blocks = {block for evidence in expected.get("evidence", {}).values() for block in evidence.get("block_ids", [])}
            pred_blocks = {block for evidence in actual.get("evidence", {}).values() for block in evidence.get("block_ids", [])}
            evidence_correct += bool(gold_blocks & pred_blocks)
        elapsed.append(prediction.get("processing", {}).get("elapsed_seconds", 0))

    precision = ratio(field_tp, field_pred)
    recall = ratio(field_tp, field_gold)
    report = {
        "dataset": {"documents": len(gold_docs), "gold_events": event_gold, "predicted_events": event_pred},
        "classification_accuracy": ratio(classification_correct, len(gold_docs)),
        "field_precision": precision, "field_recall": recall,
        "field_f1": round(2 * precision * recall / (precision + recall), 4) if precision + recall else 0,
        "event_precision": ratio(event_tp, event_pred), "event_recall": ratio(event_tp, event_gold),
        "event_exact_match": ratio(exact_events, event_gold),
        "table_row_alignment_accuracy": ratio(event_tp, max(event_pred, event_gold)),
        "numeric_date_normalization_accuracy": ratio(normalization_correct, normalization_total),
        "evidence_localization_accuracy": ratio(evidence_correct, matched_total),
        "unsupported_fill_rate": ratio(unsupported, filled),
        "mean_processing_seconds": round(statistics.mean(elapsed), 4),
        "validation_status_counts": dict(Counter(item["validation"]["status"] for item in predictions.values())),
        "per_field": {field: {"precision": ratio(count["tp"], count["pred"]), "recall": ratio(count["tp"], count["gold"]), **count} for field, count in by_field.items()},
    }
    return report


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--predictions", type=Path, default=PRED_DIR)
    args = parser.parse_args()
    report = evaluate(args.predictions)
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    (REPORT_DIR / "评测结果.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
