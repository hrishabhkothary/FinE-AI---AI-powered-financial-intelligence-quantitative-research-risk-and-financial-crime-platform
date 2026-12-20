"""Small reportlab Platypus wrapper used by every FinE AI PDF export."""
from __future__ import annotations

from datetime import datetime, timezone
from xml.sax.saxutils import escape

from reportlab.graphics.charts.lineplots import LinePlot
from reportlab.graphics.shapes import Drawing, String
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle)

NAVY = colors.HexColor("#0b1f3a")
TEAL = colors.HexColor("#0e7c86")
GREY = colors.HexColor("#5b6675")
LIGHT = colors.HexColor("#eef2f6")
DISCLAIMER = ("FinE AI is a research and decision-support tool. Figures are model estimates based on the data sources "
              "listed; they are uncertain, may be incomplete or delayed, and are not investment, legal or compliance "
              "advice. Backtested or predicted performance does not guarantee future results. Alerts are leads for human "
              "review, not proof of wrongdoing. A sanctions no-hit is not a clearance. No real trades are executed.")


def _fmt(v, kind: str | None = None) -> str:
    if v is None:
        return "n/a"
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, float):
        if kind == "pct":
            return f"{v * 100:,.2f}%"
        if abs(v) >= 1000:
            return f"{v:,.2f}"
        return f"{v:,.4f}".rstrip("0").rstrip(".") if abs(v) < 1 else f"{v:,.2f}"
    if isinstance(v, int):
        return f"{v:,}"
    return str(v)


class ReportPDF:
    def __init__(self, title: str, subtitle: str = "", meta: dict | None = None):
        self.title, self.subtitle, self.meta = title, subtitle, meta or {}
        ss = getSampleStyleSheet()
        self.s = {
            "title": ParagraphStyle("t", parent=ss["Title"], fontName="Helvetica-Bold", fontSize=18, textColor=NAVY,
                                    alignment=TA_LEFT, spaceAfter=4),
            "sub": ParagraphStyle("s", parent=ss["Normal"], fontSize=10, textColor=GREY, spaceAfter=10),
            "h1": ParagraphStyle("h1", parent=ss["Heading2"], fontName="Helvetica-Bold", fontSize=13, textColor=NAVY,
                                 spaceBefore=10, spaceAfter=6),
            "h2": ParagraphStyle("h2", parent=ss["Heading3"], fontName="Helvetica-Bold", fontSize=10.5, textColor=TEAL,
                                 spaceBefore=6, spaceAfter=4),
            "body": ParagraphStyle("b", parent=ss["Normal"], fontSize=9, leading=12.5),
            "small": ParagraphStyle("sm", parent=ss["Normal"], fontSize=7.5, leading=10, textColor=GREY),
            "cell": ParagraphStyle("c", parent=ss["Normal"], fontSize=7.5, leading=9.5),
        }
        self.flow = [Paragraph(escape(title), self.s["title"])]
        if subtitle:
            self.flow.append(Paragraph(escape(subtitle), self.s["sub"]))
        gen = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        rows = [("Generated", gen)] + [(k, _fmt(v)) for k, v in self.meta.items()]
        self.kv(rows)

    def h1(self, text):
        self.flow.append(Paragraph(escape(text), self.s["h1"]))

    def h2(self, text):
        self.flow.append(Paragraph(escape(text), self.s["h2"]))

    def para(self, text, style="body"):
        self.flow.append(Paragraph(escape(str(text)), self.s[style]))

    def bullets(self, items):
        for it in items or []:
            self.flow.append(Paragraph("&bull; " + escape(str(it)), self.s["body"]))

    def kv(self, rows, pct_keys=()):
        data = [[Paragraph(f"<b>{escape(str(k))}</b>", self.s["cell"]),
                 Paragraph(escape(_fmt(v, "pct" if k in pct_keys else None)), self.s["cell"])] for k, v in rows]
        t = Table(data, colWidths=[55 * mm, 115 * mm])
        t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#c9d1da")),
                               ("BACKGROUND", (0, 0), (0, -1), LIGHT), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                               ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2)]))
        self.flow += [t, Spacer(1, 6)]

    def table(self, headers, rows, widths=None, pct_cols=(), max_rows=60):
        data = [[Paragraph(f"<b>{escape(str(h))}</b>", self.s["cell"]) for h in headers]]
        for r in list(rows)[:max_rows]:
            data.append([Paragraph(escape(_fmt(v, "pct" if i in pct_cols else None)), self.s["cell"]) for i, v in enumerate(r)])
        if len(rows) > max_rows:
            data.append([Paragraph(f"... {len(rows) - max_rows} more rows in the CSV/JSON export", self.s["cell"])]
                        + [""] * (len(headers) - 1))
        t = Table(data, colWidths=widths, repeatRows=1)
        t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#c9d1da")),
                               ("BACKGROUND", (0, 0), (-1, 0), NAVY), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                               ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LIGHT]),
                               ("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 2),
                               ("BOTTOMPADDING", (0, 0), (-1, -1), 2)]))
        hdr_white = ParagraphStyle("hw", parent=self.s["cell"], textColor=colors.white)
        for c in range(len(headers)):
            data[0][c] = Paragraph(f"<b>{escape(str(headers[c]))}</b>", hdr_white)
        self.flow += [t, Spacer(1, 8)]

    def line_chart(self, title, labels, series: dict, height=160):
        """series: {name: [values aligned with labels]} (None values are skipped)."""
        d = Drawing(170 * mm, height)
        lp = LinePlot()
        lp.x, lp.y, lp.width, lp.height = 30, 25, 170 * mm - 45, height - 45
        palette = [TEAL, colors.HexColor("#c2410c"), colors.HexColor("#6d28d9"), GREY]
        data = []
        step = max(1, len(labels) // 300)
        for name, vals in series.items():
            pts = [(i, v) for i, v in enumerate(vals) if v is not None and i % step == 0]
            data.append(pts or [(0, 0)])
        lp.data = data
        for i in range(len(data)):
            lp.lines[i].strokeColor = palette[i % len(palette)]
            lp.lines[i].strokeWidth = 1.2
        lp.xValueAxis.labels.fontSize = 6
        lp.yValueAxis.labels.fontSize = 6
        lp.xValueAxis.valueSteps = [i for i in range(0, len(labels), max(1, len(labels) // 6))]
        lp.xValueAxis.labelTextFormat = lambda v: str(labels[int(v)])[:10] if 0 <= int(v) < len(labels) else ""
        d.add(lp)
        d.add(String(30, height - 12, title, fontSize=8, fillColor=NAVY))
        x = 170 * mm - 160
        for i, name in enumerate(series):
            d.add(String(x, height - 12 - 9 * i, f"- {name}", fontSize=7, fillColor=palette[i % len(palette)]))
        self.flow += [KeepTogether([d]), Spacer(1, 6)]

    def page_break(self):
        self.flow.append(PageBreak())

    def disclaimer(self):
        self.h2("Important notice")
        self.para(DISCLAIMER, "small")

    def build(self, path: str) -> None:
        title = self.title

        def on_page(canvas, doc):
            canvas.saveState()
            canvas.setFillColor(NAVY)
            canvas.rect(0, A4[1] - 9 * mm, A4[0], 9 * mm, stroke=0, fill=1)
            canvas.setFillColor(colors.white)
            canvas.setFont("Helvetica-Bold", 8)
            canvas.drawString(12 * mm, A4[1] - 6 * mm, "FinE AI  |  Financial Intelligence Platform")
            canvas.setFont("Helvetica", 8)
            canvas.drawRightString(A4[0] - 12 * mm, A4[1] - 6 * mm, title[:80])
            canvas.setFillColor(GREY)
            canvas.setFont("Helvetica", 7)
            canvas.drawString(12 * mm, 8 * mm, "Research and decision-support output - not investment, legal or compliance advice.")
            canvas.drawRightString(A4[0] - 12 * mm, 8 * mm, f"Page {doc.page}")
            canvas.restoreState()

        self.disclaimer()
        doc = SimpleDocTemplate(path, pagesize=A4, leftMargin=14 * mm, rightMargin=14 * mm, topMargin=16 * mm,
                                bottomMargin=15 * mm, title=title, author="FinE AI", subject=self.subtitle)
        doc.build(self.flow, onFirstPage=on_page, onLaterPages=on_page)
