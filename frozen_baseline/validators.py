#!/usr/bin/env python3
"""Non-destructive financial and schema checks for extracted pledge events."""

from __future__ import annotations

import re
from datetime import date


def issue(code: str, level: str, field: str, message: str) -> dict:
    return {"code": code, "level": level, "field": field, "message": message}


def valid_iso_date(value: str | None) -> bool:
    if not value or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return False
    try:
        date.fromisoformat(value)
        return True
    except ValueError:
        return False


def validate_document(result: dict) -> dict:
    findings: list[dict] = []
    code = result.get("document", {}).get("security_code", "")
    if not re.fullmatch(r"\d{6}", str(code)):
        findings.append(issue("SECURITY_CODE", "错误", "security_code", "证券代码必须保留为六位字符串"))

    seen: set[tuple] = set()
    for event in result.get("events", []):
        record_id = event.get("record_id", "")
        shares = event.get("pledged_shares")
        if not isinstance(shares, int) or shares <= 0:
            findings.append(issue("SHARES", "错误", f"{record_id}.pledged_shares", "股份数量应为正整数且单位为股"))

        for field in ("shareholder_holding_ratio", "total_share_capital_ratio", "cumulative_holding_ratio", "cumulative_total_capital_ratio"):
            value = event.get(field)
            if value is not None and not 0 <= value <= 1.2:
                findings.append(issue("RATIO_RANGE", "错误", f"{record_id}.{field}", "比例超出合理范围，可能存在百分数或分母错误"))

        for field in ("pledge_start_date", "pledge_end_date"):
            value = event.get(field)
            if value and re.search(r"\d", value) and not valid_iso_date(value):
                findings.append(issue("DATE_NORMALIZATION", "待复核", f"{record_id}.{field}", "日期包含数字但未能规范化为有效日期"))

        cumulative = event.get("cumulative_pledged_shares")
        pledge_events = {"新增质押", "补充质押", "再质押", "质押展期或延期购回"}
        if event.get("event_type") in pledge_events and isinstance(shares, int) and isinstance(cumulative, int) and shares > cumulative:
            findings.append(issue("CURRENT_GT_CUMULATIVE", "错误", record_id, "本次交易数量大于公告披露的累计质押数量"))

        holding = event.get("shareholder_holding_ratio")
        capital = event.get("total_share_capital_ratio")
        if holding is not None and capital is not None and holding + 1e-9 < capital:
            findings.append(issue("RATIO_DENOMINATOR", "待复核", record_id, "占股东持股比例小于占总股本比例，需核对分母或行对应"))

        key = (event.get("event_type"), event.get("shareholder_name"), shares, event.get("pledge_start_date"), event.get("pledgee"))
        if key in seen:
            findings.append(issue("DUPLICATE_EVENT", "错误", record_id, "同一公告内检测到重复事件"))
        seen.add(key)

        evidence = event.get("evidence", {})
        for field, value in event.items():
            if field in {"evidence", "record_id", "validation_status"} or value is None:
                continue
            field_evidence = evidence.get(field, {})
            if not field_evidence.get("block_ids"):
                findings.append(issue("MISSING_EVIDENCE", "错误", f"{record_id}.{field}", "非空字段缺少原文区块证据"))

    errors = sum(item["level"] == "错误" for item in findings)
    pending = sum(item["level"] == "待复核" for item in findings)
    return {"status": "不通过" if errors else "待复核" if pending else "通过", "errors": errors, "pending": pending, "findings": findings}
