"""A small PDF writer for printable tables (route sheets), with no outside library.

Pages are A4 landscape. Text uses the PDF base fonts Helvetica and Helvetica-Bold with
WinAnsi encoding, so only Latin text is drawn: arrows are written as "->".
"""

from __future__ import annotations

import zlib
from dataclasses import dataclass, field

A4_LANDSCAPE = (842.0, 595.0)

# Helvetica advance widths (1/1000 em) for the printable ASCII range; others ~ 0.556.
_W = [278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278,
      556, 556, 556, 556, 556, 556, 556, 556, 556, 556, 278, 278, 584, 584, 584, 556,
      1015, 667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833, 722, 778,
      667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 278, 278, 278, 469, 556,
      333, 556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556,
      556, 556, 333, 500, 278, 556, 500, 722, 500, 500, 500, 334, 260, 334, 584]


def clean(text: str) -> str:
    return (str(text).replace("→", "->").replace("←", "<-").replace("↔", "<->")
            .replace("·", "-").replace("’", "'"))


def text_width(text: str, size: float, bold: bool = False) -> float:
    w = sum(_W[ord(c) - 32] if 32 <= ord(c) < 127 else 556 for c in clean(text))
    return w * size / 1000 * (1.05 if bold else 1.0)


def fit(text: str, width: float, size: float, bold: bool = False) -> str:
    """The text, cut with "..." to fit `width` points."""
    text = clean(text)
    if text_width(text, size, bold) <= width:
        return text
    while text and text_width(text + "...", size, bold) > width:
        text = text[:-1]
    return text + "..."


def _esc(text: str) -> bytes:
    raw = clean(text).encode("cp1252", errors="replace")
    return raw.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")


@dataclass
class PdfDoc:
    width: float = A4_LANDSCAPE[0]
    height: float = A4_LANDSCAPE[1]
    title: str = ""
    pages: list[list[bytes]] = field(default_factory=list)

    def new_page(self) -> None:
        self.pages.append([])

    def _op(self, op: bytes) -> None:
        if not self.pages:
            self.new_page()
        self.pages[-1].append(op)

    def text(self, x: float, y: float, s: str, size: float = 9, bold: bool = False,
             color: tuple[float, float, float] = (0, 0, 0)) -> None:
        """Text with its baseline at (x, y), y measured from the top of the page."""
        r, g, b = color
        self._op(b"BT /F%d %.2f Tf %.3f %.3f %.3f rg %.2f %.2f Td (" % (
            2 if bold else 1, size, r, g, b, x, self.height - y) + _esc(s) + b") Tj ET")

    def rect(self, x: float, y: float, w: float, h: float,
             fill: tuple[float, float, float] | None = None,
             stroke: tuple[float, float, float] | None = None, line: float = 0.5) -> None:
        """A rectangle whose top-left corner is (x, y), y from the top of the page."""
        ops = b"q %.2f w " % line
        if fill:
            ops += b"%.3f %.3f %.3f rg " % fill
        if stroke:
            ops += b"%.3f %.3f %.3f RG " % stroke
        ops += b"%.2f %.2f %.2f %.2f re " % (x, self.height - y - h, w, h)
        ops += (b"B" if fill and stroke else b"f" if fill else b"S") + b" Q"
        self._op(ops)

    def line(self, x1: float, y1: float, x2: float, y2: float, width: float = 0.5,
             color: tuple[float, float, float] = (0.7, 0.7, 0.7)) -> None:
        self._op(b"q %.2f w %.3f %.3f %.3f RG %.2f %.2f m %.2f %.2f l S Q" % (
            width, *color, x1, self.height - y1, x2, self.height - y2))

    def output(self) -> bytes:
        if not self.pages:
            self.new_page()
        objs: list[bytes] = []

        def add(body: bytes) -> int:
            objs.append(body)
            return len(objs)

        catalog = add(b"")                       # filled in below
        pages_id = add(b"")
        f1 = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
        f2 = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>")
        kids = []
        for ops in self.pages:
            data = zlib.compress(b"\n".join(ops))
            content = add(b"<< /Length %d /Filter /FlateDecode >>\nstream\n" % len(data)
                          + data + b"\nendstream")
            kids.append(add(
                b"<< /Type /Page /Parent %d 0 R /MediaBox [0 0 %.0f %.0f] /Contents %d 0 R "
                b"/Resources << /Font << /F1 %d 0 R /F2 %d 0 R >> >> >>"
                % (pages_id, self.width, self.height, content, f1, f2)))
        objs[catalog - 1] = b"<< /Type /Catalog /Pages %d 0 R >>" % pages_id
        objs[pages_id - 1] = (b"<< /Type /Pages /Kids [" + b" ".join(b"%d 0 R" % k for k in kids)
                              + b"] /Count %d >>" % len(kids))
        info = add(b"<< /Title (" + _esc(self.title) + b") /Producer (VAJR UDAAN) >>")

        out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
        offsets = []
        for n, body in enumerate(objs, start=1):
            offsets.append(len(out))
            out += b"%d 0 obj\n" % n + body + b"\nendobj\n"
        xref = len(out)
        out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
        for off in offsets:
            out += b"%010d 00000 n \n" % off
        out += (b"trailer\n<< /Size %d /Root %d 0 R /Info %d 0 R >>\nstartxref\n%d\n%%%%EOF\n"
                % (len(objs) + 1, catalog, info, xref))
        return bytes(out)
