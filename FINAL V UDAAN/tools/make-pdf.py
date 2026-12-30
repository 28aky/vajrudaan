#!/usr/bin/env python3
# Rebuild a VAJR UDAAN document PDF from its Markdown text (development machine; needs reportlab).
#   python3 make-pdf.py "docs-src/USER MANUAL.md" "USER MANUAL.pdf" <logo.jpg> "VAJR UDAAN – User Manual" [version]
"""Turn INSTALLATION GUIDE.md into a formatted PDF (cover logo, headings, tables, command boxes)."""
import re
import sys
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (Image, KeepTogether, ListFlowable, ListItem, Paragraph,
                                Preformatted, SimpleDocTemplate, Spacer, Table, TableStyle)
from reportlab.platypus.flowables import HRFlowable

SRC, OUT, LOGO, HEADER = sys.argv[1:5]
VERSION = sys.argv[5] if len(sys.argv) > 5 else "1.0.0"   # shown top right of every page
D = "/usr/share/fonts/truetype/dejavu/"
pdfmetrics.registerFont(TTFont("Body", D + "DejaVuSans.ttf"))
pdfmetrics.registerFont(TTFont("Body-B", D + "DejaVuSans-Bold.ttf"))
pdfmetrics.registerFont(TTFont("Body-I", D + "DejaVuSans-Oblique.ttf"))
pdfmetrics.registerFont(TTFont("Body-BI", D + "DejaVuSans-BoldOblique.ttf"))
pdfmetrics.registerFont(TTFont("Mono", D + "DejaVuSansMono.ttf"))
pdfmetrics.registerFont(TTFont("Mono-B", D + "DejaVuSansMono-Bold.ttf"))
from reportlab.pdfbase.pdfmetrics import registerFontFamily
registerFontFamily("Body", normal="Body", bold="Body-B", italic="Body-I", boldItalic="Body-BI")

NAVY, GOLD, INK, MUTED = colors.HexColor("#0f2a4a"), colors.HexColor("#c8922f"), colors.HexColor("#1f2a37"), colors.HexColor("#5a6b80")
BOX, LINE = colors.HexColor("#f3f6fa"), colors.HexColor("#d5dde8")

S = {
    "title": ParagraphStyle("title", fontName="Body-B", fontSize=22, leading=27, textColor=NAVY, alignment=TA_CENTER, spaceAfter=4),
    "sub": ParagraphStyle("sub", fontName="Body", fontSize=10.5, leading=14, textColor=MUTED, alignment=TA_CENTER, spaceAfter=10),
    "h2": ParagraphStyle("h2", fontName="Body-B", fontSize=14.5, leading=19, textColor=NAVY, spaceBefore=14, spaceAfter=6),
    "h3": ParagraphStyle("h3", fontName="Body-B", fontSize=11.5, leading=15, textColor=NAVY, spaceBefore=10, spaceAfter=4),
    "p": ParagraphStyle("p", fontName="Body", fontSize=9.6, leading=13.6, textColor=INK, spaceAfter=6),
    "li": ParagraphStyle("li", fontName="Body", fontSize=9.6, leading=13.4, textColor=INK),
    "cell": ParagraphStyle("cell", fontName="Body", fontSize=8.6, leading=11.4, textColor=INK),
    "head": ParagraphStyle("head", fontName="Body-B", fontSize=8.6, leading=11.4, textColor=colors.white),
    "code": ParagraphStyle("code", fontName="Mono", fontSize=8.3, leading=11.2, textColor=colors.HexColor("#e8eef6")),
    "note": ParagraphStyle("note", fontName="Body-I", fontSize=9, leading=12.6, textColor=colors.HexColor("#5b4413")),
    "foot": ParagraphStyle("foot", fontName="Body-I", fontSize=9, leading=12, textColor=MUTED, alignment=TA_CENTER, spaceBefore=10),
}


def inline(text: str) -> str:
    """Markdown inline (**bold**, `code`, *italic*) to reportlab markup."""
    parts = re.split(r"(`[^`]+`)", text)
    out = []
    for part in parts:
        if part.startswith("`") and part.endswith("`") and len(part) > 1:
            out.append(f'<font name="Mono" size="8.4" color="#8a3b12">{escape(part[1:-1])}</font>')
        else:
            t = escape(part)
            t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)
            t = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"<i>\1</i>", t)
            out.append(t)
    return "".join(out)


def table(rows: list[list[str]], width: float):
    head, body = rows[0], rows[1:]
    n = len(head)
    # column widths by content length, kept within sensible bounds
    plain = lambda r, i: re.sub(r"[`*]", "", r[i]) if i < len(r) else ""  # noqa: E731
    total = [min(max(max(len(plain(r, i)) for r in rows), 8), 70) for i in range(n)]
    word = [max(len(w) for r in rows for w in (plain(r, i).split() or [""])) for i in range(n)]
    lens = [max(t, w * 2.4) for t, w in zip(total, word)]
    cw = [width * x / sum(lens) for x in lens]
    headless = not any(c.strip() for c in head)
    data = [] if headless else [[Paragraph(inline(c), S["head"]) for c in head]]
    data += [[Paragraph(inline(r[i]) if i < len(r) else "", S["cell"]) for i in range(n)] for r in body]
    if headless:   # a two-column fact table: first column in bold
        lens = lens  # noqa
        data = [[Paragraph(f"<b>{inline(r[0])}</b>", S["cell"])] + row[1:] for r, row in zip(body, data)]
    t = Table(data, colWidths=cw, repeatRows=0 if headless else 1)
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), BOX if headless else NAVY),
        ("ROWBACKGROUNDS", (0, 0 if headless else 1), (-1, -1), [colors.white, BOX]),
        ("GRID", (0, 0), (-1, -1), 0.5, LINE),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 5), ("RIGHTPADDING", (0, 0), (-1, -1), 5),
    ]))
    return t


def code(lines: list[str], width: float):
    pre = Preformatted("\n".join(lines), S["code"])
    t = Table([[pre]], colWidths=[width])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#14233a")),
                           ("LEFTPADDING", (0, 0), (-1, -1), 8), ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                           ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                           ("LINEBEFORE", (0, 0), (0, -1), 3, GOLD)]))
    return t


def bullets(items, numbered: bool):
    return ListFlowable([ListItem(x, leftIndent=14, value=i + 1 if numbered else None) for i, x in enumerate(items)],
                        bulletType="1" if numbered else "bullet", start=1 if numbered else None,
                        bulletFontName="Body-B" if numbered else "Body", bulletFontSize=9.6 if numbered else 7,
                        bulletColor=NAVY, leftIndent=16, spaceBefore=0, spaceAfter=6)


def build():
    lines = open(SRC, encoding="utf-8").read().splitlines()
    width = A4[0] - 36 * mm
    story = [Image(LOGO, width=48 * mm, height=48 * mm * 498 / 480), Spacer(1, 6)]
    i = 0
    first_h1 = True
    while i < len(lines):
        ln = lines[i]
        s = ln.strip()
        if s.startswith("```"):
            block = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                block.append(lines[i]); i += 1
            story.append(Spacer(1, 2)); story.append(code(block, width)); story.append(Spacer(1, 7))
        elif s.startswith("# "):
            story.append(Paragraph(inline(s[2:].replace("—", "–")), S["title"]))
            first_h1 = False
        elif s.startswith("## "):
            story.append(Paragraph(inline(s[3:]), S["h2"]))
            story.append(HRFlowable(width="100%", thickness=1.2, color=GOLD, spaceBefore=0, spaceAfter=6))
        elif s.startswith("### "):
            story.append(Paragraph(inline(s[4:]), S["h3"]))
        elif s.startswith("|"):
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                if not all(re.fullmatch(r":?-{2,}:?", c) for c in cells):
                    rows.append(cells)
                i += 1
            story.append(table(rows, width)); story.append(Spacer(1, 8))
            continue
        elif re.match(r"^(\d+)\. ", s) or s.startswith("- "):
            numbered = bool(re.match(r"^\d+\. ", s))
            items = []
            while i < len(lines):
                t = lines[i]
                m = re.match(r"^(\d+)\. (.*)", t.strip()) if numbered else re.match(r"^- (.*)", t.strip())
                if m and not t.startswith("  "):
                    text = m.group(m.lastindex)
                    i += 1
                    sub, flow = [], []
                    while i < len(lines) and (lines[i].startswith("  ") or lines[i].strip() == ""):
                        if lines[i].strip() == "":
                            # blank line: continue only if indented content follows
                            if i + 1 < len(lines) and lines[i + 1].startswith("  "):
                                i += 1; continue
                            break
                        st = lines[i].strip()
                        if st.startswith("```"):
                            block = []; i += 1
                            while i < len(lines) and not lines[i].strip().startswith("```"):
                                block.append(lines[i][3:] if lines[i].startswith("   ") else lines[i].strip()); i += 1
                            i += 1
                            if text: flow.append(Paragraph(inline(text), S["li"])); text = ""
                            flow += [Spacer(1, 3), code(block, width - 20), Spacer(1, 3)]; continue
                        if st.startswith("- "):
                            sub.append(st[2:])
                        elif sub:                      # a wrapped line of the last sub-bullet
                            sub[-1] += " " + st
                        else:
                            text = (text + " " + st).strip()
                        i += 1
                    if text: flow.append(Paragraph(inline(text), S["li"]))
                    if sub: flow.append(bullets([Paragraph(inline(x), S["li"]) for x in sub], False))
                    items.append(flow)
                else:
                    break
            story.append(bullets(items, numbered))
            continue
        elif s.startswith(">"):
            q = []
            while i < len(lines) and lines[i].strip().startswith(">"):
                q.append(lines[i].strip()[1:].strip()); i += 1
            note = Table([[Paragraph(inline(" ".join(q)), S["note"])]], colWidths=[width])
            note.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#fdf6e7")),
                                      ("LINEBEFORE", (0, 0), (0, -1), 3, GOLD),
                                      ("LEFTPADDING", (0, 0), (-1, -1), 9), ("RIGHTPADDING", (0, 0), (-1, -1), 9),
                                      ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
            story += [note, Spacer(1, 8)]
            continue
        elif s == "---":
            story.append(Spacer(1, 2))
        elif s.startswith("©"):
            story.append(Paragraph(inline(s), S["foot"]))
        elif s:
            para = [s]
            i += 1
            while i < len(lines) and lines[i].strip() and not re.match(r"^(#|\||```|- |\d+\. |---|©|>)", lines[i].strip()):
                para.append(lines[i].strip()); i += 1
            style = S["sub"] if len(story) <= 3 and para[0].startswith("**Version") else S["p"]
            story.append(Paragraph(inline(" ".join(para)), style))
            continue
        i += 1

    def page(c, doc):
        c.saveState()
        c.setStrokeColor(GOLD); c.setLineWidth(1.5)
        c.line(18 * mm, A4[1] - 12 * mm, A4[0] - 18 * mm, A4[1] - 12 * mm)
        c.setFont("Body-B", 8); c.setFillColor(NAVY)
        c.drawString(18 * mm, A4[1] - 10 * mm, HEADER)
        c.setFont("Body", 8); c.setFillColor(MUTED)
        c.drawRightString(A4[0] - 18 * mm, A4[1] - 10 * mm, f"Version {VERSION}")
        c.drawString(18 * mm, 10 * mm, "© Developed by Maj Abhishek Biswas & Lt Ankit Kumar – 28 IDSR")
        c.drawRightString(A4[0] - 18 * mm, 10 * mm, f"Page {doc.page}")
        c.restoreState()

    glued, hold = [], []
    for f in story:
        # headings, and a sentence that introduces what follows (ends with ":"), stay with it
        is_head = isinstance(f, HRFlowable) or (isinstance(f, Paragraph) and (
            f.style.name in ("h2", "h3") or (f.style.name == "p" and f.text.rstrip().endswith(":"))))
        if is_head or (hold and isinstance(f, Spacer)):
            hold.append(f)
        elif hold:
            glued.append(KeepTogether(hold + [f])); hold = []
        else:
            glued.append(f)
    story[:] = glued + hold

    doc = SimpleDocTemplate(OUT, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=18 * mm,
                            bottomMargin=17 * mm, title=HEADER,
                            author="28 IDSR", subject=HEADER)
    doc.build(story, onFirstPage=page, onLaterPages=page)


build()
