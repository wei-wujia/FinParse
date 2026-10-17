#!/usr/bin/env python3
"""Layout-aware baseline extractor for Shenzhen-listed share pledge notices."""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections import defaultdict
from pathlib import Path

import pdfplumber

from build_selected_dataset import line_blocks, table_blocks
from validators import validate_document


def compact(value: object) -> str:
    return re.sub(r"\s+", "", str(value or "")).replace("，", ",")


def parse_number(value: str | None, unit: str = "股") -> int | None:
    text = compact(value)
    match = re.search(r"-?[\d,]+(?:\.\d+)?", text)
    if not match:
        return None
    number = float(match.group().replace(",", ""))
    if "万" in unit or "万股" in text:
        number *= 10_000
    return round(number)


def parse_ratio(value: str | None) -> float | None:
    text = compact(value)
    match = re.search(r"-?[\d.]+", text)
    return float(match.group()) / 100 if match else None


def parse_date(value: str | None) -> str | None:
    text = compact(value)
    if not text or text in {"-", "—", "--"}:
        return None
    match = re.search(r"(20\d{2})[年./-](\d{1,2})[月./-](\d{1,2})日?", text)
    if match:
        year, month, day = map(int, match.groups())
        try:
            return f"{year:04d}-{month:02d}-{day:02d}"
        except ValueError:
            return text
    return text


def table_rows(document: dict) -> list[dict]:
    groups: dict[tuple[int, int, int], list[dict]] = defaultdict(list)
    for page in document["pages"]:
        for block in page["blocks"]:
            if block["block_type"] == "table_cell":
                groups[(block["page"], block["table_index"], block["row"])].append(block)
    result = []
    for (page, table, row), cells in sorted(groups.items()):
        cells.sort(key=lambda item: item["column"])
        values = {cell["column"]: compact(cell["text"]) for cell in cells}
        result.append({"page": page, "table": table, "row": row, "cells": cells, "values": values, "text": "|".join(values.values())})
    return result


def find_column(values: dict[int, str], *required: str, excluded: tuple[str, ...] = ()) -> int | None:
    for column, value in values.items():
        if all(word in value for word in required) and not any(word in value for word in excluded):
            return column
    return None


def event_schema(row: dict, title: str) -> dict | None:
    text = row["text"]
    if "股东" not in text or "数量" not in text and "股数" not in text:
        return None
    if "累计" in text or ("质押前" in text and "质押后" in text) or ("解除质押前" in text and "解除质押后" in text):
        return None
    if not any(word in text for word in ("本次质押", "本次解除质押", "本次延期")):
        return None
    values = row["values"]
    if "解除质押" in text:
        kind = "司法冻结、拍卖后解除质押" if "司法" in title or "拍卖" in title else "解除质押"
    elif "延期" in text or "展期" in text:
        kind = "质押展期或延期购回"
    elif "再质押" in title:
        kind = "再质押"
    elif "补充质押" in title:
        kind = "补充质押"
    else:
        kind = "新增质押"
    shares = next((col for col, value in values.items() if "本次" in value and ("数量" in value or "股数" in value)), None)
    return {
        "event_type": kind,
        "shareholder": find_column(values, "股东", "名称") or min(values),
        "role": next((col for col, value in values.items() if value.startswith("是否")), None),
        "shares": shares,
        "shares_unit": values.get(shares, "股"),
        "holding_ratio": next((col for col, value in values.items() if "占其" in value and "所持" in value), None),
        "capital_ratio": next((col for col, value in values.items() if "占公司" in value and "总股本" in value), None),
        "supplementary": next((col for col, value in values.items() if "补充质押" in value), None),
        "start": next((col for col, value in values.items() if "起始" in value or "开始" in value), None),
        "end": next((col for col, value in values.items() if "解除日期" in value or "解除质押日" in value or "展期后" in value or "到期" in value), None),
        "pledgee": next((col for col, value in values.items() if "质权人" in value), None),
        "purpose": next((col for col, value in values.items() if "用途" in value), None),
    }


def cumulative_schema(row: dict) -> dict | None:
    text = row["text"]
    if "股东" not in text or "持股数量" not in text:
        return None
    values = row["values"]
    cumulative = next((col for col, value in values.items() if any(word in value for word in ("累计被质押", "累计质押", "质押后质押股份", "变动后质押股份"))), None)
    if cumulative is None:
        return None
    return {
        "shareholder": find_column(values, "股东", "名称") or min(values),
        "cumulative": cumulative,
        "holding_ratio": next((col for col, value in values.items() if col > cumulative and "占其" in value and "所持" in value), None),
        "capital_ratio": next((col for col, value in values.items() if col > cumulative and "占公司" in value and "总股本" in value), None),
        "unit": values[cumulative],
    }


def evidence(row: dict) -> dict:
    return {"page": [row["page"]], "block_ids": [cell["block_id"] for cell in row["cells"]], "quotes": [row["text"]], "table_location": f"第{row['page']}页/表{row['table']}/行{row['row']}", "status": "自动提取"}


def role_value(raw: str) -> str | None:
    if not raw:
        return None
    if raw in {"是", "否"}:
        return "控股股东或第一大股东及其一致行动人" if raw == "是" else "其他"
    return raw


def extract(document: dict, mode: str = "full") -> dict:
    meta = document["document"]
    title = meta["title"]
    text_length = sum(len(page.get("text", "")) for page in document["pages"])
    excluded = any(word in title for word in ("应收账款", "控股子公司股权", "存单质押", "基金份额"))
    scope = "相关但非目标" if excluded else "待复核" if text_length < 80 else "目标公告"
    result = {
        "document": {
            "announcement_id": meta.get("announcement_id"), "announcement_title": title,
            "announcement_date": meta.get("publish_date"), "security_code": str(meta.get("sec_code", "")).zfill(6),
            "listed_company": meta.get("sec_name"), "scope_label": scope,
        },
        "events": [], "processing": {"mode": mode, "text_layer": text_length >= 80},
    }
    if scope != "目标公告":
        result["validation"] = validate_document(result)
        return result

    source_rows = table_rows(document)
    full_text = "".join(page.get("text", "") for page in document["pages"])
    shareholder_match = re.search(r"控股股东\s*([\u4e00-\u9fa5A-Za-z（）()]{2,30}?)(?:先生|女士|函告|通知)", full_text)
    default_shareholder = compact(shareholder_match.group(1)) if shareholder_match else None
    cumulative_by_name: dict[str, dict] = {}
    active_cumulative = None
    last_cumulative_name = None
    for row in source_rows:
        schema = cumulative_schema(row)
        if schema:
            active_cumulative = schema
            last_cumulative_name = None
            continue
        if active_cumulative and ("合计" in row["text"] or event_schema(row, title)):
            active_cumulative = None
        if active_cumulative:
            values = row["values"]
            name = values.get(active_cumulative["shareholder"]) or last_cumulative_name
            amount = parse_number(values.get(active_cumulative["cumulative"]), active_cumulative["unit"])
            if name and amount is not None:
                last_cumulative_name = name
                cumulative_by_name[compact(name)] = {
                    "cumulative_pledged_shares": amount,
                    "cumulative_holding_ratio": parse_ratio(values.get(active_cumulative["holding_ratio"])),
                    "cumulative_total_capital_ratio": parse_ratio(values.get(active_cumulative["capital_ratio"])),
                    "evidence": evidence(row),
                }

    active = None
    last_values: dict[str, str] = {}
    for row in source_rows:
        schema = event_schema(row, title)
        if schema:
            active = schema
            last_values = {}
            continue
        if not active:
            continue
        if "合计" in row["text"] or cumulative_schema(row) or ("持股数量" in row["text"] and ("质押前" in row["text"] or "累计" in row["text"])):
            active = None
            continue
        values = row["values"]
        shares = parse_number(values.get(active["shares"]), active["shares_unit"])
        if shares is None or shares <= 0:
            continue
        for key in ("shareholder", "role", "pledgee", "purpose", "end"):
            column = active.get(key)
            if column and values.get(column):
                last_values[key] = values[column]
        shareholder = values.get(active["shareholder"]) or last_values.get("shareholder") or default_shareholder
        if not shareholder or shareholder in {"-", "—"}:
            continue
        raw_supplementary = values.get(active["supplementary"], "") if active["supplementary"] else ""
        event_type = active["event_type"]
        if raw_supplementary == "是":
            event_type = "补充质押"
        elif "再质押" in title and event_type == "新增质押":
            event_type = "再质押"
        event_evidence = evidence(row)
        cumulative = cumulative_by_name.get(compact(shareholder))
        fields = {
            "event_type": event_type, "shareholder_name": shareholder,
            "shareholder_role": role_value(values.get(active["role"]) or last_values.get("role", "")),
            "pledged_shares": shares, "pledge_start_date": parse_date(values.get(active["start"])),
            "pledge_end_date": parse_date(values.get(active["end"]) or last_values.get("end")),
            "is_supplementary_pledge": raw_supplementary == "是",
            "is_extension": event_type == "质押展期或延期购回",
            "shareholder_holding_ratio": parse_ratio(values.get(active["holding_ratio"])),
            "total_share_capital_ratio": parse_ratio(values.get(active["capital_ratio"])),
            "cumulative_pledged_shares": cumulative["cumulative_pledged_shares"] if cumulative else None,
            "cumulative_holding_ratio": cumulative["cumulative_holding_ratio"] if cumulative else None,
            "cumulative_total_capital_ratio": cumulative["cumulative_total_capital_ratio"] if cumulative else None,
            "pledgee": values.get(active["pledgee"]) or last_values.get("pledgee"),
            "pledge_purpose": values.get(active["purpose"]) or last_values.get("purpose"),
            "financing_amount": None,
        }
        event_number = len(result["events"]) + 1
        event_record = {"record_id": f"{meta.get('announcement_id')}-P{event_number:02d}", **fields, "evidence": {}}
        for field, value in fields.items():
            if value is None:
                event_record["evidence"][field] = {"page": [], "block_ids": [], "quotes": [], "table_location": "", "status": "缺失"}
            elif field.startswith("cumulative_") and cumulative:
                event_record["evidence"][field] = cumulative["evidence"]
            else:
                event_record["evidence"][field] = event_evidence
        result["events"].append(event_record)

    if "更正公告" in title:
        corrected: dict[tuple, dict] = {}
        for item in result["events"]:
            key = (item["event_type"], item["shareholder_name"], item["pledged_shares"], item["pledge_start_date"])
            corrected[key] = item
        result["events"] = list(corrected.values())
        for index, item in enumerate(result["events"], 1):
            item["record_id"] = f"{meta.get('announcement_id')}-P{index:02d}"

    if mode == "text":
        for event_record in result["events"]:
            event_record["evidence"] = {}
    result["validation"] = validate_document(result) if mode == "full" else {"status": "未启用", "findings": []}
    return result


def parse_pdf(path: Path) -> dict:
    match = re.search(r"_(\d{6})_([^_]+)_(.+)_(\d+)\.pdf$", path.name)
    with pdfplumber.open(path) as pdf:
        pages = [{"page": index, "width": page.width, "height": page.height, "text": page.extract_text() or "", "blocks": line_blocks(page, index) + table_blocks(page, index)} for index, page in enumerate(pdf.pages, 1)]
    return {"document": {"announcement_id": match.group(4) if match else path.stem, "publish_date": path.name[:10] if re.match(r"\d{4}-\d{2}-\d{2}", path.name) else "", "sec_code": match.group(1) if match else "", "sec_name": match.group(2) if match else "", "title": match.group(3) if match else path.stem, "filename": path.name}, "pages": pages}


def run(input_path: Path, output_dir: Path, mode: str = "full") -> list[Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    paths = sorted(input_path.glob("*.json")) if input_path.is_dir() else [input_path]
    written = []
    for path in paths:
        started = time.perf_counter()
        document = json.loads(path.read_text(encoding="utf-8")) if path.suffix.lower() == ".json" else parse_pdf(path)
        result = extract(document, mode)
        result["processing"]["elapsed_seconds"] = round(time.perf_counter() - started, 4)
        destination = output_dir / f"{result['document']['announcement_id']}.json"
        destination.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        written.append(destination)
    return written


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("input", type=Path, help="单个PDF/中间JSON，或中间JSON目录")
    parser.add_argument("--output", type=Path, default=Path("output"))
    parser.add_argument("--mode", choices=("text", "layout", "full"), default="full")
    args = parser.parse_args()
    written = run(args.input, args.output, args.mode)
    print(json.dumps({"processed": len(written), "output": str(args.output)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
