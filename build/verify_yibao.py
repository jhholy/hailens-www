#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
yibao.json 的四条校验，可复跑：
  V1 中药饮片 > 0，抽 10 个能在 PDF 原文同页找到同名条目
  V2 谈判药（含竞价）协议期非空比例 = 100%（并说明「455」从哪来）
  V3 四个点名药品的类别/序号/协议期
  V4 随机 50 个通用名（10 个饮片）能在 PDF 原文找到

用法：python3 build/verify_yibao.py [PDF 路径]
退出码 0 = 全部通过。
"""
import json
import os
import random
import re
import sys
from pathlib import Path

import pdfplumber

REPO = Path(__file__).resolve().parents[1]
DATA = REPO / "assets" / "yibao.json"
DEFAULT_PDF = os.environ.get("YIBAO_PDF", "")

OFFICIAL = {"西药部分": 1446, "中成药部分": 1335,
            "协议期内谈判药品部分": 472, "竞价药品部分": 12,
            "中药饮片部分": 892}

FAIL = []


def norm(s):
    # 「、」是本页为多规格名称加的连接符，PDF 原文没有；比对时一并去掉。
    return re.sub(r"[\s、]+", "", s or "")


def check(cond, msg):
    print(("  PASS  " if cond else "  FAIL  ") + msg)
    if not cond:
        FAIL.append(msg)


def main():
    pdf_path = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_PDF
    if not pdf_path:
        print("用法：YIBAO_PDF=/path/to/医保目录.pdf python3 build/verify_yibao.py")
        print("   或：python3 build/verify_yibao.py /path/to/医保目录.pdf")
        sys.exit(2)
    data = json.load(open(DATA, encoding="utf-8"))
    entries = data["entries"]

    print("== 基本信息 ==")
    print("PDF:", os.path.basename(pdf_path))
    print("pages:", data["pages"], "| entries:", len(entries),
          "| unique:", data["unique_count"], "| ★:", data["repeat_rows"])

    pdf = pdfplumber.open(pdf_path)
    page_text = {i + 1: norm(p.extract_text() or "") for i, p in enumerate(pdf.pages)}
    print("pages text loaded:", len(page_text))

    # ---------- V1 中药饮片 ----------
    print("\n== V1 中药饮片 ==")
    herbs = [e for e in entries if e["部分"] == "中药饮片部分"]
    check(len(herbs) > 0, f"中药饮片条目数 = {len(herbs)} (>0)")
    check(len(herbs) == OFFICIAL["中药饮片部分"],
          f"中药饮片条目数 = 凡例 892（实际 {len(herbs)}）")

    rng = random.Random(20261204)
    sample = [e for e in herbs if e["名称"] == "蜜百合"]
    sample += rng.sample([e for e in herbs if e["名称"] != "蜜百合"], 9)
    ok = 0
    for e in sample:
        found = norm(e["名称"]) in page_text.get(e["页"], "")
        ok += found
        print(f"  [{'OK' if found else 'MISS'}] p{e['页']:>3} 序号{e['序号']:>3} {e['名称']}")
    check(ok == 10, f"饮片抽样 10 个，原文同页命中 {ok}/10")

    # ---------- V2 协议期 ----------
    print("\n== V2 谈判药协议期 ==")
    neg = [e for e in entries if e["部分"] == "协议期内谈判药品部分"]
    bid = [e for e in entries if e["部分"] == "竞价药品部分"]
    neg_x = [e for e in neg if e["子部分"] == "西药"]
    neg_z = [e for e in neg if e["子部分"] == "中成药"]
    print(f"  协议期内谈判药品部分：西药 {len(neg_x)} + 中成药 {len(neg_z)} = {len(neg)}")
    print(f"  竞价药品部分：{len(bid)}")
    print(f"  合计（凡例口径「协议期内谈判药品部分 472 个，含西药 411、中成药 61」）：{len(neg) + len(bid)}")
    print("  「455」= 旧脚本计数；PDF 原文是 472（谈判 460 + 竞价 12）。")
    print("  旧脚本没有区分西药/中成药子部分，也没有单列竞价部分；差额 17 条未逐条复原。")
    check(len(neg_x) == 399 and len(neg_z) == 61,
          f"谈判西药 399 + 中成药 61（实际 {len(neg_x)}+{len(neg_z)}）")
    check(len(bid) == 12, f"竞价药品 12（实际 {len(bid)}）；399+12=411 与凡例「西药 411」对上")
    missing = [e for e in neg + bid if not e["协议期"]]
    total = len(neg) + len(bid)
    check(not missing, f"协议期非空 {total - len(missing)}/{total} = "
                       f"{(total - len(missing)) / total * 100:.1f}%")
    bad_fmt = [e for e in neg + bid
               if not re.fullmatch(r"\d{4}-\d{2}-\d{2}~\d{4}-\d{2}-\d{2}", e["协议期"])]
    check(not bad_fmt, f"协议期格式全部为 YYYY-MM-DD~YYYY-MM-DD（例外 {len(bad_fmt)}）")
    for e in missing[:20]:
        print("   例外:", e["部分"], e["子部分"], e["序号"], e["名称"], e["页"])

    # ---------- V3 点名药品 ----------
    print("\n== V3 点名药品 ==")
    cases = [
        ("司美格鲁肽注射液", "乙", 29, "2026-01-01~2027-12-31"),
        ("替尔泊肽注射液", "乙", 35, None),
        ("依沃西单抗注射液", "乙", 247, None),
        ("度拉糖肽注射液", "乙", 27, "2025-01-01~2026-12-31"),
    ]
    for name, cls, num, period in cases:
        hits = [e for e in entries if e["名称"] == name and not e["重复"]]
        check(len(hits) == 1, f"{name} 唯一定位（命中 {len(hits)}）")
        if not hits:
            continue
        e = hits[0]
        check(e["类别"] == cls and e["序号"] == num,
              f"{name} = {e['类别']}/{e['序号']}（要求 {cls}/{num}）")
        if period:
            check(e["协议期"] == period,
                  f"{name} 协议期 {e['协议期']}（要求 {period}）")
        else:
            print(f"        {name} 协议期 {e['协议期']}，p{e['页']}")

    # ---------- V4 随机 50 ----------
    print("\n== V4 随机 50 个通用名定位 ==")
    rng = random.Random(20261204)
    herb_pick = rng.sample(herbs, 10)
    pool = [e for e in entries if e["部分"] != "中药饮片部分" and not e["重复"]]
    other_pick = rng.sample(pool, 40)
    misses = []
    for e in herb_pick + other_pick:
        if norm(e["名称"]) not in page_text.get(e["页"], ""):
            misses.append(e)
    for e in misses:
        print(f"  MISS p{e['页']} {e['部分']} {e['序号']} {e['名称']}")
    check(not misses, f"50/50 在记录页原文定位（未命中 {len(misses)}）")

    # ---------- 附加：分部计数与凡例对照 ----------
    print("\n== 附加：分部计数对照凡例 ==")
    uniq_by = {}
    for e in entries:
        if e["重复"]:
            continue
        key = e["部分"]
        uniq_by[key] = uniq_by.get(key, 0) + 1
    for part, want in OFFICIAL.items():
        if part == "协议期内谈判药品部分":
            # 凡例的 472 含竞价药品 12；本页把「竞价药品部分」单列。
            got = uniq_by.get(part, 0) + uniq_by.get("竞价药品部分", 0)
            check(got == want,
                  f"{part}（含竞价）: {uniq_by.get(part, 0)}+{uniq_by.get('竞价药品部分', 0)}"
                  f" = {got} = 凡例 {want}")
            continue
        got = uniq_by.get(part, 0)
        check(got == want, f"{part}: 解析去重 {got} = 凡例 {want}")
    print(f"  合计去重：{sum(uniq_by.values())}（凡例 1446+1335+472+892 = 4145）")

    print("\n== 结论 ==")
    if FAIL:
        print(f"FAILED: {len(FAIL)} 项")
        for m in FAIL:
            print(" -", m)
        sys.exit(1)
    print("ALL PASS")


if __name__ == "__main__":
    main()
