#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""마감지기 설명서(설명서.md) → PDF (A4, 10쪽 이내: 1쪽=1섹션).
원천: projects/deadline-keeper/docs/설명서.md
출력: projects/deadline-keeper/docs/마감지기_설명서_v1.pdf
"""
import os
import re

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (BaseDocTemplate, Frame, KeepTogether, PageBreak,
                                PageTemplate, Paragraph, Spacer, Table, TableStyle,
                                Preformatted)

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
FONT_DIR = os.path.join(ROOT, "bangwool-company", "starter-kit", "scripts", "fonts")
SRC = os.path.join(HERE, "설명서.md")
OUT = os.path.join(HERE, "마감지기_설명서_v1.pdf")

NAVY = colors.HexColor("#1F3864")
INK = colors.HexColor("#222222")
GRAY = colors.HexColor("#666666")
LIGHT = colors.HexColor("#F2F5FA")
LINE = colors.HexColor("#C9D2E3")

pdfmetrics.registerFont(TTFont("KR", os.path.join(FONT_DIR, "NotoSansKR-Regular.ttf")))
pdfmetrics.registerFont(TTFont("KR-Bold", os.path.join(FONT_DIR, "NotoSansKR-Bold.ttf")))
pdfmetrics.registerFontFamily("KR", normal="KR", bold="KR-Bold", italic="KR", boldItalic="KR-Bold")

title_s = ParagraphStyle("title", fontName="KR-Bold", fontSize=20, leading=27, textColor=NAVY, spaceAfter=4)
lead_s = ParagraphStyle("lead", fontName="KR", fontSize=8.6, leading=12.5, textColor=GRAY, spaceAfter=2)
h1_s = ParagraphStyle("h1", fontName="KR-Bold", fontSize=13.5, leading=19, textColor=NAVY, spaceBefore=2, spaceAfter=6)
body_s = ParagraphStyle("body", fontName="KR", fontSize=8.8, leading=13.2, textColor=INK, spaceAfter=3.5)
bullet_s = ParagraphStyle("bullet", parent=body_s, leftIndent=10, bulletIndent=0, spaceAfter=2.8)
quote_s = ParagraphStyle("quote", fontName="KR", fontSize=8.2, leading=12, textColor=GRAY, leftIndent=6, spaceAfter=2)
cell_s = ParagraphStyle("cell", fontName="KR", fontSize=7.5, leading=10.4, textColor=INK)
cellb_s = ParagraphStyle("cellb", fontName="KR-Bold", fontSize=7.5, leading=10.4, textColor=INK)
code_s = ParagraphStyle("code", fontName="KR", fontSize=7.4, leading=10.2, textColor=INK,
                        backColor=LIGHT, borderPadding=(4, 4, 4, 4), leftIndent=2)


def inline(s):
    s = s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
    s = re.sub(r"`([^`]+)`", r'<font color="#1F3864">\1</font>', s)
    return s


def split_cells(line):
    line = line.strip()
    if line.startswith("|"):
        line = line[1:]
    if line.endswith("|"):
        line = line[:-1]
    return [c.strip() for c in line.split("|")]


def is_sep(line):
    return bool(re.fullmatch(r"\|\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?", line.strip()))


def col_widths(rows, total):
    n = max(len(r) for r in rows)
    mx = [0] * n
    for r in rows:
        for i, c in enumerate(r):
            plain = re.sub(r"[`*]", "", c)
            mx[i] = max(mx[i], min(len(plain), 90))
    total_w = sum(mx) or 1
    return [total * (w / total_w) for w in mx]


def build_table(raw_rows, width):
    rows = [[Paragraph(inline(c), cellb_s if i == 0 else cell_s) for c in r]
            for i, r in enumerate(raw_rows)]
    n = max(len(r) for r in raw_rows)
    for r in raw_rows:
        pass
    widths = col_widths(raw_rows, width)
    t = Table(rows, colWidths=widths, repeatRows=1)
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), LIGHT),
        ("GRID", (0, 0), (-1, -1), 0.4, LINE),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 3.2),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3.2),
        ("TOPPADDING", (0, 0), (-1, -1), 2.4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2.4),
    ]))
    return t


def parse_section(lines, width):
    flow = []
    i = 0
    n = len(lines)
    while i < n:
        line = lines[i].rstrip("\n")
        s = line.strip()
        if not s or s == "---":
            i += 1
            continue
        if s.startswith("## "):
            flow.append(Paragraph(inline(s[3:]), h1_s))
            i += 1
            continue
        if s.startswith("```"):
            j = i + 1
            buf = []
            while j < n and not lines[j].strip().startswith("```"):
                buf.append(lines[j].rstrip("\n"))
                j += 1
            flow.append(Preformatted("\n".join(buf), code_s))
            flow.append(Spacer(1, 2.5))
            i = j + 1
            continue
        if s.startswith("|"):
            rows = []
            j = i
            while j < n and lines[j].strip().startswith("|"):
                if not is_sep(lines[j]):
                    rows.append(split_cells(lines[j]))
                j += 1
            flow.append(build_table(rows, width))
            flow.append(Spacer(1, 3.5))
            i = j
            continue
        if s.startswith(">"):
            while i < n and lines[i].strip().startswith(">"):
                flow.append(Paragraph(inline(lines[i].strip()[1:].strip()), quote_s))
                i += 1
            flow.append(Spacer(1, 2))
            continue
        if s.startswith("- "):
            while i < n and lines[i].strip().startswith("- "):
                flow.append(Paragraph(inline(lines[i].strip()[2:].strip()), bullet_s, bulletText="•"))
                i += 1
            continue
        m = re.match(r"^(\d+)\.\s+(.*)$", s)
        if m:
            while i < n:
                mm2 = re.match(r"^(\d+)\.\s+(.*)$", lines[i].strip())
                if not mm2:
                    break
                flow.append(Paragraph(inline(mm2.group(2)), bullet_s, bulletText=mm2.group(1) + "."))
                i += 1
            continue
        # paragraph: gather until blank / special
        buf = [s]
        i += 1
        while i < n:
            t = lines[i].strip()
            if (not t or t == "---" or t.startswith("## ") or t.startswith("```")
                    or t.startswith("|") or t.startswith("> ") or t.startswith("- ")
                    or re.match(r"^\d+\.\s", t)):
                break
            buf.append(t)
            i += 1
        flow.append(Paragraph(inline(" ".join(buf)), body_s))
    return flow


def footer(canvas, doc):
    canvas.saveState()
    canvas.setFont("KR", 7.2)
    canvas.setFillColor(GRAY)
    canvas.drawString(16 * mm, 9 * mm, "마감지기 (deadline-keeper) — 설명서 · 팀 방울컴퍼니 · 2026 LangChain Personal Agent Hackathon")
    canvas.drawRightString(A4[0] - 16 * mm, 9 * mm, f"{doc.page} / 10")
    canvas.restoreState()


def main():
    text = open(SRC, encoding="utf-8").read()
    blocks = text.split("\n## ")
    preamble = blocks[0].split("\n")
    sections = [b for b in blocks[1:]]

    fw = A4[0] - 32 * mm  # 16mm margins

    doc = BaseDocTemplate(OUT, pagesize=A4,
                          leftMargin=16 * mm, rightMargin=16 * mm,
                          topMargin=14 * mm, bottomMargin=14 * mm,
                          title="마감지기 (deadline-keeper) — 설명서",
                          author="방울컴퍼니")
    frame = Frame(doc.leftMargin, doc.bottomMargin, doc.width, doc.height, id="f", showBoundary=0)
    doc.addPageTemplates([PageTemplate(id="p", frames=[frame], onPage=footer)])

    story = []
    # preamble: title + blockquote
    for line in preamble:
        s = line.strip()
        if s.startswith("# "):
            story.append(Paragraph(inline(s[2:]), title_s))
        elif s.startswith(">"):
            story.append(Paragraph(inline(s[1:].strip()), lead_s))

    for idx, sec in enumerate(sections):
        sec_lines = ("## " + sec).split("\n")
        if idx > 0:
            story.append(PageBreak())
        story.extend(parse_section(sec_lines, fw))

    doc.build(story)
    print("saved", OUT)


if __name__ == "__main__":
    main()
