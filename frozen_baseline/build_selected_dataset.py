#!/usr/bin/env python3
"""Materialize the reviewed 30-document seed set and layout-aware JSON."""

from __future__ import annotations

import argparse
import csv
import json
import shutil
from pathlib import Path

import pdfplumber


SELECTED = [
    ("1225278254", "目标-常规新增", "标准两页模板，字段和累计口径完整"),
    ("1225367964", "目标-常规新增", "实际控制人新增质押，表格规范"),
    ("1225097268", "目标-常规新增", "控股股东新增质押，含用途和累计情况"),
    ("1225562743", "目标-多笔新增", "实际控制人多笔交易，适合测试拆分"),
    ("1225536514", "目标-多股东新增", "股东股份质押变动，累计表信息完整"),
    ("1225571714", "目标-解除质押", "解除质押及累计口径的标准公告"),
    ("1225551831", "目标-解除质押", "多股东解除质押，适合测试行对应"),
    ("1225481915", "目标-解除质押", "控股股东解除质押标准模板"),
    ("1225469238", "目标-补充质押", "补充质押、多表格、累计口径完整"),
    ("1225426975", "目标-补充质押", "大型上市公司规范披露样本"),
    ("1225403325", "目标-补充与展期", "补充质押和延期混合事件"),
    ("1225421720", "目标-解除与再质押", "解除后再质押，多事件多表格"),
    ("1225557126", "目标-解除与再质押", "五页跨页复杂表格"),
    ("1225481584", "目标-解除与再质押", "规范混合事件模板"),
    ("1225424072", "目标-质押展期", "四页展期公告，累计数据完整"),
    ("1225000111", "目标-质押展期", "两页紧凑展期模板"),
    ("1224887253", "目标-质押解除与延期", "质押、解除、延期三类事件并存"),
    ("1224891498", "目标-质押与解除", "一致行动人多笔混合事件"),
    ("1224944634", "目标-质押与解除", "四页多股东多笔事件"),
    ("1225279014", "目标-质押与解除", "五页跨页表格和多笔交易"),
    ("1224974880", "目标-质押与解除", "四页标准复杂模板"),
    ("1225560170", "目标-超长复杂事件", "八页、十一张表，复杂行列对应"),
    ("1225129053", "目标-司法拍卖", "司法拍卖、解除质押和权益变动"),
    ("1224973329", "目标-司法拍卖", "七页司法拍卖及5%权益变动"),
    ("1225480240", "目标-司法冻结混合", "解除、冻结、再质押并存"),
    ("1225357411", "目标-更正公告", "与更正后公告配对，测试版本关系"),
    ("1225357412", "目标-更正后公告", "更正后的完整正式公告"),
    ("1225426711", "目标-扫描件", "无有效文字层，用于OCR分支"),
    ("1225569526", "非目标-应收账款", "标题含质押但标的是应收账款"),
    ("1225564935", "非目标-子公司股权", "标题含质押但标的是子公司股权"),
]


def line_blocks(page: pdfplumber.page.Page, page_number: int) -> list[dict]:
    words = page.extract_words(x_tolerance=2, y_tolerance=3, keep_blank_chars=False)
    lines: list[list[dict]] = []
    for word in words:
        for line in lines:
            if abs(line[0]["top"] - word["top"]) <= 3:
                line.append(word)
                break
        else:
            lines.append([word])
    blocks = []
    for index, line in enumerate(sorted(lines, key=lambda x: (x[0]["top"], x[0]["x0"])), 1):
        line.sort(key=lambda x: x["x0"])
        blocks.append(
            {
                "page": page_number,
                "block_id": f"p{page_number}_line_{index}",
                "text": " ".join(word["text"] for word in line),
                "bbox": [
                    min(word["x0"] for word in line),
                    min(word["top"] for word in line),
                    max(word["x1"] for word in line),
                    max(word["bottom"] for word in line),
                ],
                "block_type": "text_line",
            }
        )
    return blocks


def table_blocks(page: pdfplumber.page.Page, page_number: int) -> list[dict]:
    blocks: list[dict] = []
    for table_index, table in enumerate(page.find_tables(), 1):
        extracted = table.extract()
        for row_index, row in enumerate(extracted, 1):
            for column_index, value in enumerate(row, 1):
                if value is None:
                    continue
                bbox = None
                try:
                    cell = table.rows[row_index - 1].cells[column_index - 1]
                    if cell:
                        bbox = list(cell)
                except (IndexError, TypeError):
                    pass
                blocks.append(
                    {
                        "page": page_number,
                        "block_id": (
                            f"p{page_number}_table_{table_index}_"
                            f"row_{row_index}_cell_{column_index}"
                        ),
                        "text": str(value).replace("\n", " ").strip(),
                        "bbox": bbox or list(table.bbox),
                        "block_type": "table_cell",
                        "table_index": table_index,
                        "row": row_index,
                        "column": column_index,
                    }
                )
    return blocks


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--inventory", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    pdf_dir = args.output / "pdfs"
    intermediate_dir = args.output / "intermediate"
    pdf_dir.mkdir(exist_ok=True)
    intermediate_dir.mkdir(exist_ok=True)

    with args.inventory.open(encoding="utf-8-sig", newline="") as file:
        inventory = {row["announcement_id"]: row for row in csv.DictReader(file)}

    manifest: list[dict] = []
    for index, (announcement_id, role, reason) in enumerate(SELECTED, 1):
        row = inventory[announcement_id]
        source_path = args.source / row["filename"]
        destination = pdf_dir / row["filename"]
        shutil.copy2(source_path, destination)

        pages = []
        with pdfplumber.open(source_path) as pdf:
            for page_number, page in enumerate(pdf.pages, 1):
                pages.append(
                    {
                        "page": page_number,
                        "width": page.width,
                        "height": page.height,
                        "text": page.extract_text() or "",
                        "blocks": line_blocks(page, page_number)
                        + table_blocks(page, page_number),
                    }
                )
        intermediate = {
            "document": {
                "announcement_id": announcement_id,
                "publish_date": row["publish_date"],
                "sec_code": row["sec_code"],
                "sec_name": row["sec_name"],
                "title": row["title"],
                "filename": row["filename"],
                "scope_label": row["scope_label"],
                "event_types": row["event_types"].split("|"),
                "selection_role": role,
                "selection_reason": reason,
            },
            "pages": pages,
        }
        with (intermediate_dir / f"{announcement_id}.json").open("w", encoding="utf-8") as file:
            json.dump(intermediate, file, ensure_ascii=False, indent=2)

        manifest.append(
            {
                "selection_order": index,
                **row,
                "selection_role": role,
                "selection_reason": reason,
                "selected_pdf": str(destination.relative_to(args.output)),
                "intermediate_json": str(
                    (intermediate_dir / f"{announcement_id}.json").relative_to(args.output)
                ),
            }
        )
        print(f"已生成 {index}/30：{announcement_id} {row['title']}")

    with (args.output / "精选30份清单.csv").open(
        "w", encoding="utf-8-sig", newline=""
    ) as file:
        writer = csv.DictWriter(file, fieldnames=list(manifest[0]))
        writer.writeheader()
        writer.writerows(manifest)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
