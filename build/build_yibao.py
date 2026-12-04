#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
把官方《国家基本医疗保险、生育保险和工伤保险药品目录（2025年）》
（2026-01-01 起执行，202 页）解析成 assets/yibao.json。

为什么重写：旧脚本逐行读文本，列被排版打散，导致
  1) 中药饮片部分 0 条；
  2) 协议期与名称/限定/价格互相粘连；
  3) 协议期只落在含日期的行上，覆盖不全。
本脚本改用 pdfplumber 的表格识别（每页一张表），按列取值，
不再依赖换行顺序。

用法：
  python3 build/build_yibao.py [PDF 路径]
PDF 用环境变量 YIBAO_PDF 或第一个命令行参数指定（不把本机路径写进仓库）。

依赖：pdfplumber（仅离线构建用；站点本身仍是纯静态）。
"""
import json
import os
import re
import sys
from collections import Counter
from pathlib import Path

import pdfplumber

REPO = Path(__file__).resolve().parents[1]
OUT = REPO / "assets" / "yibao.json"
DEFAULT_PDF = os.environ.get("YIBAO_PDF", "")

SOURCE_URL = ("https://www.nhsa.gov.cn/module/download/downfile.jsp"
              "?classid=0&filename=a32f9f2f3fc046afaf08471f87456ce3.pdf")
NOTICE_URL = "https://www.nhsa.gov.cn/art/2025/12/7/art_53_18971.html"

# PDF 物理页（1 起）→ 部分。印刷页码 = 物理页 - 1。
SECTIONS = [
    (9, 82, "西药部分"),
    (83, 125, "中成药部分"),
    (126, 180, "协议期内谈判药品部分"),     # （一）西药
    (181, 188, "协议期内谈判药品部分"),     # （二）中成药
    (189, 191, "竞价药品部分"),
    (192, 201, "中药饮片部分"),
]

DATE_RE = re.compile(
    r"(\d{4})年(\d{1,2})月(\d{1,2})日至\s*(\d{4})年(\d{1,2})月(\d{1,2})日")
NUM_RE = re.compile(r"\d+")
STAR_RE = re.compile(r"^★\s*[（(]\s*(\d+)\s*[）)]$")

# 凡例里的官方总数，用于自检；不写进 JSON（JSON 的 count 以实际解析为准）。
OFFICIAL = {"西药部分": 1446, "中成药部分": 1335,
            "协议期内谈判药品部分": 472, "竞价药品部分": 12,
            "中药饮片部分": 892}


def section_of(page_no):
    """返回 (部分, 子部分)。协议期内谈判药品部分的西药/中成药各自从 1 编号，
    必须靠子部分区分，否则乙/1 会出现两次。"""
    for a, b, name in SECTIONS:
        if a <= page_no <= b:
            if name == "协议期内谈判药品部分":
                return name, ("西药" if page_no <= 180 else "中成药")
            return name, ""
    return None, None


def clean(s):
    """去排版折行与多余空白；全角/半角标点一字不改。"""
    if not s:
        return ""
    return re.sub(r"\s+", "", s)


def clean_name(s):
    """药品名称单元格可能含两类换行：
       1) 排版折行（如「注射用盐酸头孢吡肟/氯化钠注射\\n液」）→ 直接拼回；
       2) 同一编号下的多个规格/亚型（如「补液盐Ⅰ\\n补液盐Ⅱ」）→ 用「、」分隔。
    判据：后续每一行都以首行前两个字开头（或首行是后续行的前缀）→ 视为多规格。
    """
    if not s:
        return ""
    lines = [re.sub(r"\s+", "", x) for x in s.split("\n")]
    lines = [x for x in lines if x]
    if not lines:
        return ""
    if len(lines) == 1:
        return lines[0]
    # 最长公共前缀：>=3 个字才可能是「同名前缀 + 规格后缀」；
    # 「注射用…氯化钠 / 注射液」这种折行只有 2 个字，按折行拼回。
    pref = os.path.commonprefix(lines)
    variants = len(pref) >= 3 and all(
        len(x) <= len(pref) + 12 for x in lines[1:])
    return ("、" if variants else "").join(lines)


def iso_range(cell):
    m = DATE_RE.search(cell or "")
    if not m:
        return ""
    g = [int(x) for x in m.groups()]
    return f"{g[0]:04d}-{g[1]:02d}-{g[2]:02d}~{g[3]:04d}-{g[4]:02d}-{g[5]:02d}"


def parse():
    pdf_path = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_PDF
    if not pdf_path:
        print("用法：YIBAO_PDF=/path/to/医保目录.pdf python3 build/build_yibao.py")
        print("   或：python3 build/build_yibao.py /path/to/医保目录.pdf")
        sys.exit(2)
    pdf = pdfplumber.open(pdf_path)
    entries = []
    pages_without_table = []
    rows_seen = 0

    # ATC 状态跨页保留；进入新部分时重置。
    atc_code, atc_name, cur_part = "", "", None

    for pi, page in enumerate(pdf.pages):
        page_no = pi + 1
        part, subpart = section_of(page_no)
        if not part:
            continue
        if (part, subpart) != cur_part:
            atc_code, atc_name, cur_part = "", "", (part, subpart)

        tables = page.find_tables()
        if not tables:
            pages_without_table.append(page_no)
            continue

        for table in tables:
            for row in table.extract():
                rows_seen += 1
                cols = [(c or "").strip() for c in row]

                if part == "中药饮片部分":
                    # 6 列：序号|饮片名称|备注|序号|饮片名称|备注
                    for off in (0, 3):
                        if len(cols) < off + 3:
                            continue
                        num, name, note = cols[off], cols[off + 1], cols[off + 2]
                        if not NUM_RE.fullmatch(num or "") or not name:
                            continue
                        if name == "饮片名称":
                            continue
                        note = clean(note)
                        entries.append({
                            "类别": "",
                            "序号": int(num),
                            "名称": clean_name(name),
                            "剂型": "",
                            "限定": ("限临床危重患者抢救" if "限" in note else ""),
                            "协议期": "",
                            "价格": "",
                            "部分": part,
                            "子部分": subpart,
                            "ATC编码": "",
                            "ATC名称": "",
                            "页": page_no,
                            "备注": note,
                            "重复": False,
                        })
                    continue

                # 其余部分：前 5 列是分类代码/名称，第 6 列（索引 5）是甲/乙。
                if len(cols) < 8:
                    continue
                cls = cols[5]
                if cls not in ("甲", "乙"):
                    # 分类行：代码在第 0 列，名称在第 1–4 列
                    code = cols[0]
                    if re.fullmatch(r"[A-Z]{2}\d{0,2}[A-Z]{0,2}", code or ""):
                        name = next((c for c in cols[1:5] if c), "")
                        # 只用 ATC（X 开头）填 ATC 字段；中成药 Z 码是功能分类，不算 ATC
                        if code.startswith("X"):
                            atc_code, atc_name = code, clean(name)
                        else:
                            atc_code, atc_name = "", ""
                    continue

                raw_no = cols[6]
                star = bool(STAR_RE.match(raw_no))
                if star:
                    num = int(STAR_RE.match(raw_no).group(1))
                elif NUM_RE.fullmatch(raw_no or ""):
                    num = int(raw_no)
                else:
                    continue

                name = clean_name(cols[7])
                if not name:
                    continue

                e = {
                    "类别": cls,
                    "序号": num,
                    "名称": name,
                    "剂型": "",
                    "限定": "",
                    "协议期": "",
                    "价格": "",
                    "部分": part,
                    "子部分": subpart,
                    "ATC编码": atc_code,
                    "ATC名称": atc_name,
                    "页": page_no,
                    "备注": "",
                    "重复": star,
                }

                note = ""
                if part == "西药部分" and len(cols) >= 10:
                    e["剂型"] = clean(cols[8])
                    note = clean(cols[9])
                elif part == "中成药部分" and len(cols) >= 9:
                    note = clean(cols[8])
                elif part in ("协议期内谈判药品部分", "竞价药品部分") and len(cols) >= 11:
                    # 价格|备注（限定支付范围）|协议期
                    e["价格"] = clean(cols[8])
                    note = clean(cols[9])
                    e["协议期"] = iso_range(cols[10])

                e["备注"] = note
                e["限定"] = note if note and part != "中药饮片部分" else ""
                entries.append(e)

    return pdf_path, len(pdf.pages), entries, pages_without_table, rows_seen


def main():
    pdf_path, n_pages, entries, missing_tables, rows_seen = parse()

    by_part = Counter(e["部分"] for e in entries)
    stars = sum(1 for e in entries if e["重复"])
    uniq = len({(e["部分"], e["子部分"], e["序号"]) for e in entries})
    no_period = [e for e in entries
                 if e["部分"] in ("协议期内谈判药品部分", "竞价药品部分") and not e["协议期"]]

    doc = {
        "source": "国家基本医疗保险、生育保险和工伤保险药品目录（2025年）",
        "source_url": SOURCE_URL,
        "source_notice": NOTICE_URL,
        "version": "2025年版（2026-01-01 起执行）",
        "built": "2026-12-04",
        "pages": n_pages,
        "count": len(entries),
        "count_note": "count 为表内行数（含 ★ 同号重复）；unique_count 为按目录编号去重后的品种数",
        "unique_count": uniq,
        "repeat_rows": stars,
        "rows_by_part": dict(by_part),
        "unique_by_part": dict(Counter(
            (f'{e["部分"]}（{e["子部分"]}）' if e["子部分"] else e["部分"])
            for e in entries if not e["重复"]).most_common()),
        "note": ("官方文件名为《国家基本医疗保险、生育保险和工伤保险药品目录（2025年）》，"
                 "2025-12-07 发布、2026-01-01 起执行，共 202 页；本页按执行年份称"
                 "「2026 年执行的目录」。2026-11-14 已发布 2026 年版（2027-01-01 起执行，186 页），"
                 "不在本页范围。"),
        "entries": entries,
    }

    OUT.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, separators=(",", ":"))

    print("PDF:", os.path.basename(pdf_path))
    print("pages:", n_pages, "| rows seen:", rows_seen, "| pages without table:", missing_tables)
    print("entries:", len(entries), "| unique (部分,序号):", uniq, "| ★ repeat rows:", stars)
    print("parts:", dict(by_part))
    print("official:", OFFICIAL)
    print("谈判+竞价无协议期:", len(no_period))
    for e in no_period[:10]:
        print("  ", e["部分"], e["序号"], e["名称"], e["页"])
    print("out:", OUT, OUT.stat().st_size, "bytes")


if __name__ == "__main__":
    main()
