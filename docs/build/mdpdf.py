"""Markdown -> professional PDF renderer for FinE AI documentation (reportlab Platypus).

Supported Markdown: # / ## / ### headings, paragraphs, **bold**, *italic*, `code`, [links](url), - bullets (nested by
2 spaces), 1. numbered lists, ``` code blocks, | pipe | tables |, > callouts, --- rules, and directives:
  [[pagebreak]]  [[diagram:NAME]]  [[image:relative/path.png|Caption|width_mm]]  [[table:KEY]]  [[text:KEY]]
Formula notation inside text: x^{2} -> superscript, x_{t} -> subscript (rendered with <super>/<sub> tags).
"""
from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.graphics.shapes import Drawing, Line, Polygon, Rect, String
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.fonts import addMapping
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (BaseDocTemplate, CondPageBreak, Flowable, Frame, Image, KeepTogether, NextPageTemplate,
                                PageBreak, PageTemplate, Paragraph, Preformatted, Spacer, Table, TableStyle)
from reportlab.platypus.tableofcontents import TableOfContents

NAVY, TEAL, INK, INK2 = colors.HexColor("#0b1f3a"), colors.HexColor("#0e7c86"), colors.HexColor("#1a2230"), colors.HexColor("#5b6675")
BLUE, LIGHT, LINE = colors.HexColor("#1b64be"), colors.HexColor("#f1f4f8"), colors.HexColor("#d3dae4")
PAGE_W, PAGE_H = A4
MARGIN_L = MARGIN_R = 18 * mm
CONTENT_W = PAGE_W - MARGIN_L - MARGIN_R


def register_fonts() -> tuple[str, str]:
    win = Path("C:/Windows/Fonts")
    faces = {"Body": "segoeui.ttf", "Body-Bold": "segoeuib.ttf", "Body-Italic": "segoeuii.ttf", "Body-BoldItalic": "segoeuiz.ttf",
             "Mono": "consola.ttf", "Mono-Bold": "consolab.ttf"}
    try:
        for name, file in faces.items():
            pdfmetrics.registerFont(TTFont(name, str(win / file)))
        addMapping("Body", 0, 0, "Body")
        addMapping("Body", 1, 0, "Body-Bold")
        addMapping("Body", 0, 1, "Body-Italic")
        addMapping("Body", 1, 1, "Body-BoldItalic")
        addMapping("Mono", 0, 0, "Mono")
        addMapping("Mono", 1, 0, "Mono-Bold")
        addMapping("Mono", 0, 1, "Mono")
        addMapping("Mono", 1, 1, "Mono-Bold")
        return "Body", "Mono"
    except Exception:  # non-Windows build machine: fall back to the standard PDF fonts
        return "Helvetica", "Courier"


BODY, MONO = register_fonts()
UNICODE_OK = BODY == "Body"


def styles() -> dict:
    s = {
        "h1": ParagraphStyle("H1", fontName=BODY, fontSize=20, leading=25, textColor=NAVY, spaceBefore=4, spaceAfter=10),
        "h2": ParagraphStyle("H2", fontName=BODY, fontSize=13.5, leading=17, textColor=NAVY, spaceBefore=12, spaceAfter=5),
        "h3": ParagraphStyle("H3", fontName=BODY, fontSize=11, leading=14, textColor=TEAL, spaceBefore=8, spaceAfter=3),
        "body": ParagraphStyle("Body", fontName=BODY, fontSize=9.6, leading=14, textColor=INK, spaceAfter=5),
        "bullet": ParagraphStyle("Bullet", fontName=BODY, fontSize=9.6, leading=13.5, textColor=INK, leftIndent=12, bulletIndent=2, spaceAfter=2),
        "cell": ParagraphStyle("Cell", fontName=BODY, fontSize=8, leading=10.4, textColor=INK),
        "cellh": ParagraphStyle("CellH", fontName=BODY, fontSize=8, leading=10.4, textColor=colors.white),
        "code": ParagraphStyle("Code", fontName=MONO, fontSize=8, leading=10.6, textColor=INK),
        "callout": ParagraphStyle("Callout", fontName=BODY, fontSize=9.2, leading=13, textColor=INK),
        "caption": ParagraphStyle("Caption", fontName=BODY, fontSize=8, leading=10, textColor=INK2, alignment=TA_CENTER, spaceAfter=8),
        "toc1": ParagraphStyle("TOC1", fontName=BODY, fontSize=10.5, leading=15, leftIndent=0, textColor=NAVY),
        "toc2": ParagraphStyle("TOC2", fontName=BODY, fontSize=9, leading=12.5, leftIndent=14, textColor=INK2),
    }
    return s


ST = styles()


def clean(text: str) -> str:
    if UNICODE_OK:
        return text
    for a, b in {"\u03c3": "sigma", "\u03a3": "Sum", "\u221a": "sqrt", "\u2264": "<=", "\u2265": ">=", "\u00d7": "x", "\u2212": "-",
                 "\u03bc": "mu", "\u03b2": "beta", "\u2192": "->", "\u2014": "-", "\u2013": "-", "\u2026": "..."}.items():
        text = text.replace(a, b)
    return text


def inline(text: str) -> str:
    """Escape XML, then apply the small inline Markdown subset + formula sub/superscripts."""
    t = escape(clean(text))
    codes: list[str] = []

    def keep(m):
        codes.append(m.group(1))
        return f"\x00{len(codes) - 1}\x00"

    t = re.sub(r"`([^`]+)`", keep, t)
    t = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+|/[^)\s]*)\)", lambda m: f'<link href="{m.group(2)}" color="#1b64be">{m.group(1)}</link>', t)
    t = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", t)
    t = re.sub(r"(?<![\w*])\*([^*\n]+)\*(?![\w*])", r"<i>\1</i>", t)
    t = re.sub(r"\^\{([^}]+)\}", r"<super>\1</super>", t)
    t = re.sub(r"_\{([^}]+)\}", r"<sub>\1</sub>", t)
    # bare URLs (trailing punctuation such as "." or "," is not part of the link)
    t = re.sub(r"(https?://[^\s<]*[^\s<.,;:)])(?![^<]*</link>)(?![^<]*\">)", r'<link href="\1" color="#1b64be">\1</link>', t)
    t = re.sub(r"\x00(\d+)\x00", lambda m: f'<font name="{MONO}" color="#0b4f8a">{codes[int(m.group(1))]}</font>', t)
    return t


# ------------------------------------------------------------------ diagrams
def _wrap(text: str, font: str, size: float, width: float) -> list[str]:
    """Greedy word wrap of one paragraph to a width in points."""
    out: list[str] = []
    for para in text.split("\n"):
        words, line = para.split(" "), ""
        for wd in words:
            cand = (line + " " + wd).strip()
            if line and pdfmetrics.stringWidth(cand, font, size) > width:
                out.append(line)
                line = wd
            else:
                line = cand
        out.append(line)
    return out


def _box(d, x, y, w, h, label, fill="#eaf2fd", stroke="#1b64be", size=7.2, bold=False):
    """Rounded box with centred text that is wrapped, and shrunk if necessary, so it always fits inside."""
    d.add(Rect(x, y, w, h, rx=4, ry=4, fillColor=colors.HexColor(fill), strokeColor=colors.HexColor(stroke), strokeWidth=0.8))
    font = BODY if not bold else ("Body-Bold" if UNICODE_OK else "Helvetica-Bold")
    text = clean(label)
    while True:
        lines = _wrap(text, font, size, w - 6)
        fits = all(pdfmetrics.stringWidth(ln, font, size) <= w - 4 for ln in lines) and len(lines) * (size + 1.8) <= h - 3
        if fits or size <= 4.6:
            break
        size -= 0.2
    lead = size + 1.8
    top = y + h / 2 + len(lines) * lead / 2
    for i, ln in enumerate(lines):
        d.add(String(x + w / 2, top - (i + 1) * lead + 2.2, ln, fontName=font, fontSize=size, fillColor=INK, textAnchor="middle"))


def _note(d, x, y, text, width, size=6.8):
    """Caption under a figure, wrapped to the drawing width; y is the baseline of the last line."""
    lines = _wrap(clean(text), BODY, size, width)
    for i, ln in enumerate(lines):
        d.add(String(x, y + (len(lines) - 1 - i) * (size + 2), ln, fontName=BODY, fontSize=size, fillColor=INK2))


def _arrow(d, x1, y1, x2, y2, color="#5b6675", label=None):
    d.add(Line(x1, y1, x2, y2, strokeColor=colors.HexColor(color), strokeWidth=0.9))
    import math
    ang = math.atan2(y2 - y1, x2 - x1)
    a, s = 6, 0.45
    d.add(Polygon([x2, y2, x2 - a * math.cos(ang - s), y2 - a * math.sin(ang - s), x2 - a * math.cos(ang + s), y2 - a * math.sin(ang + s)],
                  fillColor=colors.HexColor(color), strokeColor=colors.HexColor(color)))
    if label:
        if abs(x2 - x1) >= abs(y2 - y1):  # horizontal: label centred above the line
            d.add(String((x1 + x2) / 2, max(y1, y2) + 3, clean(label), fontName=BODY, fontSize=5.8, fillColor=INK2,
                         textAnchor="middle"))
        else:  # vertical: label to the right of the line
            d.add(String(max(x1, x2) + 3, (y1 + y2) / 2 - 2, clean(label), fontName=BODY, fontSize=5.8, fillColor=INK2))


def _title(d, w, h, text):
    d.add(String(4, h - 11, clean(text), fontName=("Body-Bold" if UNICODE_OK else "Helvetica-Bold"), fontSize=8.5, fillColor=NAVY))


def diagram(name: str) -> Drawing:
    W = CONTENT_W
    if name == "architecture":
        d = Drawing(W, 300)
        _title(d, W, 300, "Figure: FinE AI layered architecture")
        _box(d, 10, 250, W - 20, 30, "Browser UI - HTML5 / Bootstrap 5.3 / Chart.js 4.6 / fine.js (no inline scripts, CSRF header on every write)", "#fff4e8", "#f47230")
        _box(d, 10, 196, 150, 40, "Flask app factory\nBlueprints: pages, auth, api/v1", "#eaf2fd")
        _box(d, 170, 196, 160, 40, "Security guards\nLogin, RBAC, CSRF, rate limit,\nheaders, redaction, audit", "#fdecec", "#dc3c3d")
        _box(d, 340, 196, W - 350, 40, "Background tasks\n(one heavy job at a time)", "#eaf2fd")
        _box(d, 10, 136, W - 20, 46, "Service layer (app/services): market, data, portfolio, backtest, risk, ml, fraud, aml, screening, case,\ncopilot (+tools, knowledge), report, dashboard, admin - single source of truth for every module", "#e6f6ea", "#0aac23")
        eng = ["Quant\nindicators", "Backtesting\nengine", "Portfolio\noptimiser", "Risk\nVaR/stress/credit", "Prediction\nmodels/validation", "Fraud\ndetector", "AML rules\n+ scoring", "Screening\nmatching"]
        bw = (W - 20 - 7 * 6) / 8
        for i, e in enumerate(eng):
            _box(d, 10 + i * (bw + 6), 82, bw, 40, e, "#f2eefc", "#6a4ce2", 6.6)
        _box(d, 10, 14, 200, 50, "Integrations (adapters)\nHttpClient: timeouts, retries, Retry-After,\nthrottling, bounded cache, typed errors", "#eef1f5", "#5b6675")
        _box(d, 220, 14, 150, 50, "SQLAlchemy 2.1 ORM\nSQLite (default) / PostgreSQL\nAlembic migrations", "#eef1f5", "#5b6675")
        _box(d, 380, 14, W - 390, 50, "Anthropic API\n(server-side only)\n+ allowlisted tools", "#fff4e8", "#f47230")
        for x in (85, 250, 400):
            _arrow(d, x, 250, x, 238)
        _arrow(d, W / 2, 196, W / 2, 184)
        _arrow(d, W / 2, 136, W / 2, 124)
        _arrow(d, 110, 82, 110, 66)
        _arrow(d, 295, 82, 295, 66)
        _arrow(d, 440, 136, 440, 66)
        return d
    if name == "pipeline":
        d = Drawing(W, 210)
        _title(d, W, 210, "Figure: data pipeline - acquisition, validation, provenance, storage")
        src = ["EODHD / Tiingo /\nAlpha Vantage", "Cboe, EIA,\nFRED", "US Treasury, Fed H.10,\nBLS, World Bank", "SEC EDGAR\nXBRL", "OFAC SDN\nCSV", "Datasets: UCI, OpenML,\nsynthetic, CSV uploads"]
        bw = (W - 20 - 5 * 6) / 6
        for i, s in enumerate(src):
            _box(d, 10 + i * (bw + 6), 160, bw, 32, s, "#fff4e8", "#f47230", 6.4)
            _arrow(d, 10 + i * (bw + 6) + bw / 2, 160, 10 + i * (bw + 6) + bw / 2, 146)
        _box(d, 10, 116, W - 20, 28, "Adapters -> normalised records (bars / observations / facts / entries / transactions) - typed provider errors, no secrets in logs", "#eaf2fd")
        _box(d, 10, 76, (W - 30) / 2, 30, "Validation & repair: positive prices, OHLC consistency,\nschema checks, duplicate detection (in file and in DB)", "#e6f6ea", "#0aac23")
        _box(d, 20 + (W - 30) / 2, 76, (W - 30) / 2, 30, "Provenance: DataSource registry, IngestionJob, DatasetVersion\n(SHA-256), data_nature label, as-of dates", "#e6f6ea", "#0aac23")
        _box(d, 10, 30, (W - 30) / 2, 34, "Chunked upserts (batch 5,000) - revised values updated,\nunchanged rows counted, quality report stored", "#f2eefc", "#6a4ce2")
        _box(d, 20 + (W - 30) / 2, 30, (W - 30) / 2, 34, "SQLite / PostgreSQL -> services -> UI, API,\nreports and the AI Copilot (same data everywhere)", "#f2eefc", "#6a4ce2")
        _arrow(d, W / 2, 116, W / 2, 108)
        _arrow(d, W / 4, 76, W / 4, 66)
        _arrow(d, 3 * W / 4, 76, 3 * W / 4, 66)
        _arrow(d, W / 2 - 10, 47, W / 2 + 10, 47)
        return d
    if name == "copilot":
        d = Drawing(W, 200)
        _title(d, W, 200, "Figure: AI Copilot request flow (manual, audited tool loop)")
        _box(d, 10, 130, 80, 42, "Browser\n(no API key)", "#fff4e8", "#f47230")
        _box(d, 105, 130, 112, 42, "POST /api/v1/copilot/chat\nlogin + copilot:use + CSRF\n+ rate limit", "#fdecec", "#dc3c3d")
        _box(d, 232, 130, 108, 42, "CopilotService\nhistory, system prompt,\nmax tool rounds", "#e6f6ea", "#0aac23")
        _box(d, 398, 130, W - 408, 42, "Anthropic Messages API\nclaude-opus-5-5 (configurable), fallbacks", "#fff4e8", "#f47230")
        _box(d, 232, 46, 108, 52, "Allowlisted read-only tools (21) - permission-checked, untrusted text wrapped", "#f2eefc", "#6a4ce2")
        _box(d, 398, 46, W - 408, 52, "Services + DB + approved docs (BM25 retrieval) - every result carries source / as-of", "#eef1f5", "#5b6675")
        _box(d, 10, 46, 207, 52, "Answer rendered with sources, tool-call log and token usage; conversation and audit stored; "
                                 "no key or API error -> clear message, never a fake answer", "#eaf2fd")
        _arrow(d, 90, 151, 103, 151)
        _arrow(d, 217, 151, 230, 151)
        _arrow(d, 340, 158, 396, 158, label="messages + tools")
        _arrow(d, 396, 142, 342, 142)
        d.add(String(369, 134, "tool_use / answer", fontName=BODY, fontSize=5.8, fillColor=INK2, textAnchor="middle"))
        _arrow(d, 286, 130, 286, 100, label="tool_use")
        _arrow(d, 340, 72, 396, 72)
        _arrow(d, 232, 72, 219, 72)
        return d
    if name == "ml":
        d = Drawing(W, 120)
        _title(d, W, 120, "Figure: leakage-safe model workflow")
        steps = ["Stored prices /\ntransactions", "Causal features\n(data <= t)", "Forward targets\n(labels only)", "Chronological split\n+ purge gap = h", "Train -> validate\n(threshold on val.)",
                 "Held-out test\n+ baselines", "Walk-forward\nfolds", "Registry, artifact,\npredictions, drift"]
        bw = (W - 20 - 7 * 5) / 8
        for i, s in enumerate(steps):
            _box(d, 10 + i * (bw + 5), 40, bw, 46, s, "#eaf2fd" if i % 2 == 0 else "#e6f6ea", "#1b64be" if i % 2 == 0 else "#0aac23", 6.2)
            if i:
                _arrow(d, 10 + i * (bw + 5) - 5, 63, 10 + i * (bw + 5), 63)
        _note(d, 10, 18, "Purge gap: no training label overlaps the evaluation window. Metrics are computed in FinE AI on held-out "
                         "data and stored with the model version.", W - 20, 7)
        return d
    if name == "fincrime":
        d = Drawing(W, 205)
        _title(d, W, 205, "Figure: fraud, AML, screening and case-management workflow")
        _box(d, 10, 110, 100, 44, "Transactions and customers (synthetic / imported / research datasets)", "#fff4e8", "#f47230")
        _box(d, 128, 150, 152, 30, "Fraud engine: 10 rules + anomaly + supervised model -> score 0-100", "#eaf2fd")
        _box(d, 128, 112, 152, 30, "AML engine: 9 typology rules with evidence + entity scoring", "#eaf2fd")
        _box(d, 128, 74, 152, 30, "Sanctions screening (OFAC SDN): normalise, block, Jaro-Winkler", "#eaf2fd")
        _box(d, 298, 92, 92, 88, "Alerts / results: priority, indicators, explanation, status (human review)", "#e6f6ea", "#0aac23")
        _box(d, 406, 92, W - 416, 88, "Investigation case: notes, linked records, decision + rationale, append-only events", "#fdecec", "#dc3c3d")
        _box(d, 10, 12, W - 20, 40, "Audit log (redacted) + reports (PDF / CSV / JSON). Alerts are leads, never proof; a screening no-hit is "
                                    "never a clearance; regulatory reports are filed outside FinE AI by authorised staff.", "#eef1f5", "#5b6675")
        _arrow(d, 110, 140, 126, 163)
        _arrow(d, 110, 130, 126, 127)
        _arrow(d, 110, 118, 126, 92)
        _arrow(d, 280, 165, 296, 158)
        _arrow(d, 280, 127, 296, 136)
        _arrow(d, 280, 89, 296, 112)
        _arrow(d, 390, 136, 404, 136)
        _arrow(d, 344, 92, 344, 54)
        _arrow(d, 448, 92, 448, 54)
        return d
    if name == "security":
        d = Drawing(W, 150)
        _title(d, W, 150, "Figure: defence-in-depth request path")
        steps = ["HTTPS / reverse proxy (deployed)", "Security headers: CSP, HSTS, frame denial", "Session cookie: HttpOnly, SameSite",
                 "CSRF token (forms + X-CSRFToken)", "RBAC guard: 19 permissions", "Rate limiter (per user / IP)",
                 "Input validation: schemas, uploads", "Service + parameterised SQL", "Audit log (redacted)"]
        per_row, gap = 5, 14
        bw = (W - 20 - (per_row - 1) * gap) / per_row
        for i, s in enumerate(steps):
            row, col = divmod(i, per_row)
            x, y = 10 + col * (bw + gap), 92 - row * 58
            red = i in (4, 8)
            _box(d, x, y, bw, 36, s, "#fdecec" if red else "#eaf2fd", "#dc3c3d" if red else "#1b64be", 6.6)
            if col:
                _arrow(d, x - gap, y + 18, x - 1, y + 18)
        # elbow from the end of the first row to the start of the second row
        xe = 10 + (per_row - 1) * (bw + gap) + bw / 2
        d.add(Line(xe, 92, xe, 84, strokeColor=colors.HexColor("#5b6675"), strokeWidth=0.9))
        d.add(Line(xe, 84, 10 + bw / 2, 84, strokeColor=colors.HexColor("#5b6675"), strokeWidth=0.9))
        _arrow(d, 10 + bw / 2, 84, 10 + bw / 2, 72)
        _note(d, 10, 12, "Secrets live only in .env or the environment; the Anthropic key is never sent to the browser; uploads, "
                         "documents and tool results are treated as untrusted input.", W - 20)
        return d
    if name == "er":
        d = Drawing(W, 300)
        _title(d, W, 300, "Figure: simplified entity-relationship model (39 tables)")
        cols = [["Role", "User", "AuditEvent", "Conversation", "ReportArtifact"],
                ["DataSource", "IngestionJob", "DatasetVersion", "MacroSeries", "Company"],
                ["Asset", "PriceBar", "Portfolio", "PortfolioTrade", "PortfolioHolding"],
                ["BacktestRun", "ModelVersion", "Prediction", "RiskReport", "CreditExposure"],
                ["Customer", "Account", "Transaction", "FraudAlert / AMLAlert", "InvestigationCase"]]
        bw, gap = 86, (W - 20 - 5 * 86) / 4
        nodes = {}
        for ci, col in enumerate(cols):
            for ri, name_ in enumerate(col):
                nodes[name_] = (10 + ci * (bw + gap), 251 - ri * 45)
        for n_, (x, y) in nodes.items():
            _box(d, x, y, bw, 26, n_, "#eaf2fd", "#1b64be", 6.8)
        # only real foreign-key links between vertically adjacent boxes are drawn; the caption lists the others
        rel = [("Role", "User"), ("User", "AuditEvent"), ("DataSource", "IngestionJob"), ("Asset", "PriceBar"),
               ("Portfolio", "PortfolioTrade"), ("ModelVersion", "Prediction"), ("Customer", "Account"),
               ("Account", "Transaction"), ("Transaction", "FraudAlert / AMLAlert")]
        for a_, b_ in rel:
            xa, ya = nodes[a_]
            xb, yb = nodes[b_]
            _arrow(d, xa + bw / 2, ya, xb + bw / 2, yb + 26)
        _note(d, 10, 8, "Arrows point from parent to child (one to many). Assets, prices, macro series, companies, ingestion jobs, "
                        "dataset versions, customers, accounts and transactions all reference their DataSource (provenance). Audit "
                        "events, Copilot conversations and report artifacts belong to a User; holdings belong to a Portfolio and are "
                        "recomputed from its trades; AML alerts reference the customer and account; cases link to alerts, "
                        "transactions, screening results and customers through CaseLink, with CaseNote and CaseEvent holding notes "
                        "and the append-only trail.", W - 20, 6.6)
        return d
    if name == "deployment":
        d = Drawing(W, 170)
        _title(d, W, 170, "Figure: local demonstration vs. multi-user deployment")
        half = (W - 30) / 2
        _box(d, 10, 66, half, 78, "LOCAL (tested): browser -> http://127.0.0.1:5000 -> Waitress (serve.py) -> Flask app -> "
                                  "SQLite file in instance/; secrets in .env; started with run.bat / run.ps1; logs in instance/logs",
             "#e6f6ea", "#0aac23")
        _box(d, 20 + half, 66, half, 78, "DEPLOYED (guidance, not tested): users -> HTTPS reverse proxy (nginx / IIS ARR / Caddy) -> "
                                         "Waitress (Windows) or Gunicorn (Linux) -> Flask (FINE_ENV=production) -> PostgreSQL; "
                                         "secrets in a vault; backups; monitoring", "#eaf2fd")
        _box(d, 10, 12, W - 20, 40, "Same code in both modes. Production refuses to start without SECRET_KEY, uses secure cookies when "
                                    "configured, disables demo users and expects BEHIND_PROXY / FORCE_HTTPS behind a proxy.",
             "#eef1f5", "#5b6675")
        return d
    raise ValueError(f"unknown diagram {name}")


# ------------------------------------------------------------------ document
class Box(Flowable):
    """Shaded/bordered wrapper used for callouts and code blocks."""

    def __init__(self, content, bg=LIGHT, border=None, pad=6):
        super().__init__()
        self.content, self.bg, self.border, self.pad = content, bg, border, pad

    def wrap(self, aw, ah):
        w, h = self.content.wrap(aw - 2 * self.pad - 3, ah)
        self.width, self.height = aw, h + 2 * self.pad
        return self.width, self.height

    def draw(self):
        c = self.canv
        c.setFillColor(self.bg)
        c.setStrokeColor(self.bg)
        c.roundRect(0, 0, self.width, self.height, 3, stroke=0, fill=1)
        if self.border:
            c.setFillColor(self.border)
            c.rect(0, 0, 3, self.height, stroke=0, fill=1)
        self.content.drawOn(c, self.pad + 3, self.pad)

    def split(self, aw, ah):
        return []


class FineDoc(BaseDocTemplate):
    def __init__(self, path, title, subtitle, header_label, **kw):
        super().__init__(path, pagesize=A4, leftMargin=MARGIN_L, rightMargin=MARGIN_R, topMargin=20 * mm, bottomMargin=17 * mm,
                         title=title, author="FinE AI", subject=subtitle, creator="FinE AI documentation builder (reportlab)", **kw)
        self.doc_title, self.subtitle, self.header_label = title, subtitle, header_label
        frame = Frame(MARGIN_L, 17 * mm, CONTENT_W, PAGE_H - 37 * mm, id="body")
        self.addPageTemplates([PageTemplate(id="cover", frames=[frame], onPage=self._cover),
                               # header/footer drawn when the page is complete, so a page that starts a chapter
                               # shows that chapter's name
                               PageTemplate(id="body", frames=[frame], onPageEnd=self._page)])
        self._seq = 0
        self.chapter = ""

    def beforeDocument(self):
        # multiBuild renders the story several times until the table of contents is stable: bookmark keys
        # must be identical on every pass, so the heading counter restarts with each pass.
        self._seq = 0
        self.chapter = ""

    def _cover(self, c, doc):
        c.saveState()
        c.setFillColor(NAVY)
        c.rect(0, PAGE_H - 120 * mm, PAGE_W, 120 * mm, stroke=0, fill=1)
        c.setFillColor(TEAL)
        c.rect(0, PAGE_H - 122 * mm, PAGE_W, 2 * mm, stroke=0, fill=1)
        c.restoreState()

    def _page(self, c, doc):
        c.saveState()
        c.setStrokeColor(LINE)
        c.setLineWidth(0.5)
        c.line(MARGIN_L, PAGE_H - 13 * mm, PAGE_W - MARGIN_R, PAGE_H - 13 * mm)
        c.setFont(BODY, 7.5)
        c.setFillColor(INK2)
        c.drawString(MARGIN_L, PAGE_H - 11 * mm, self.header_label)
        c.drawRightString(PAGE_W - MARGIN_R, PAGE_H - 11 * mm, clean(self.chapter)[:90])
        c.line(MARGIN_L, 12 * mm, PAGE_W - MARGIN_R, 12 * mm)
        c.drawString(MARGIN_L, 8 * mm, "FinE AI - research and decision-support platform. Not investment, legal or compliance advice.")
        c.drawRightString(PAGE_W - MARGIN_R, 8 * mm, f"Page {doc.page}")
        c.restoreState()

    def afterFlowable(self, f):
        if isinstance(f, Paragraph) and f.style.name in ("H1", "H2"):
            level = 0 if f.style.name == "H1" else 1
            text = f.getPlainText()
            if level == 0:
                self.chapter = text
            self._seq += 1
            key = f"h{self._seq}"
            self.canv.bookmarkPage(key)
            self.canv.addOutlineEntry(text, key, level=level, closed=level > 0)
            self.notify("TOCEntry", (level, text, self.page, key))


def cover_story(title, subtitle, lines):
    story = [Spacer(1, 30 * mm)]
    story.append(Paragraph(f'<font color="#ffffff" size="30">{escape(title)}</font>',
                           ParagraphStyle("CT", fontName=BODY, fontSize=30, leading=36, textColor=colors.white)))
    story.append(Spacer(1, 6 * mm))
    story.append(Paragraph(escape(subtitle), ParagraphStyle("CS", fontName=BODY, fontSize=13, leading=18, textColor=colors.HexColor("#c9d4e3"))))
    story.append(Spacer(1, 62 * mm))
    for ln in lines:
        story.append(Paragraph(inline(ln), ParagraphStyle("CL", fontName=BODY, fontSize=10, leading=15, textColor=INK)))
    story.append(NextPageTemplate("body"))
    story.append(PageBreak())
    return story


def toc_story(title="Contents"):
    toc = TableOfContents()
    toc.levelStyles = [ST["toc1"], ST["toc2"]]
    toc.dotsMinLevel = 0
    return [Paragraph(title, ParagraphStyle("TOCT", fontName=BODY, fontSize=18, leading=22, textColor=NAVY, spaceAfter=10)), toc, PageBreak()]


def make_table(rows: list[list[str]], header: bool = True, widths: list[float] | None = None, font_size: float = 8) -> Table:
    ncol = max(len(r) for r in rows)
    rows = [r + [""] * (ncol - len(r)) for r in rows]
    if widths is None:
        # monospace (`code`) text is wider than proportional text: weight it so it does not wrap mid-word
        lens = [max(min(len(str(r[i])) * (1.35 if str(r[i]).startswith("`") else 1.0), 60) for r in rows) + 4 for i in range(ncol)]
        tot = sum(lens)
        widths = [CONTENT_W * l / tot for l in lens]
        widths = [max(w, 20 * mm) for w in widths]
        scale = CONTENT_W / sum(widths)
        widths = [w * scale for w in widths]
    cs = ParagraphStyle("c", parent=ST["cell"], fontSize=font_size, leading=font_size * 1.3)
    ch = ParagraphStyle("ch", parent=ST["cellh"], fontSize=font_size, leading=font_size * 1.3)
    data = []
    for i, r in enumerate(rows):
        st = ch if header and i == 0 else cs
        data.append([Paragraph(inline(str(c)) if not (header and i == 0) else f"<b>{inline(str(c))}</b>", st) for c in r])
    t = Table(data, colWidths=widths, repeatRows=1 if header else 0, hAlign="LEFT")
    style = [("GRID", (0, 0), (-1, -1), 0.3, LINE), ("VALIGN", (0, 0), (-1, -1), "TOP"),
             ("TOPPADDING", (0, 0), (-1, -1), 2.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
             ("ROWBACKGROUNDS", (0, 1 if header else 0), (-1, -1), [colors.white, LIGHT])]
    if header:
        style.append(("BACKGROUND", (0, 0), (-1, 0), NAVY))
    t.setStyle(TableStyle(style))
    return t


def render_markdown(md: str, base_dir: Path, tables: dict | None = None, texts: dict | None = None, chapter_breaks: bool = True) -> list:
    tables, texts = tables or {}, texts or {}
    # inline placeholders {{KEY}} are replaced by build-time values (e.g. measured test counts)
    md = re.sub(r"\{\{(\w+)\}\}", lambda m: str(texts.get(m.group(1), f"[{m.group(1)} unavailable]")), md)
    out: list = []
    lines = md.splitlines()
    i = 0
    para: list[str] = []
    first_h1 = True

    def flush():
        if para:
            out.append(Paragraph(inline(" ".join(s.strip() for s in para)), ST["body"]))
            para.clear()

    while i < len(lines):
        ln = lines[i]
        s = ln.strip()
        if s.startswith("```"):
            flush()
            code = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                code.append(lines[i])
                i += 1
            i += 1
            out.append(Box(Preformatted(clean("\n".join(code)), ST["code"], maxLineLength=118, newLineChars=""), bg=LIGHT, border=TEAL))
            out.append(Spacer(1, 5))
            continue
        m = re.match(r"\[\[(\w+):?([^\]]*)\]\]$", s)
        if m:
            flush()
            kind, arg = m.group(1), m.group(2)
            if kind == "pagebreak":
                out.append(PageBreak())
            elif kind == "diagram":
                out.append(KeepTogether([diagram(arg), Spacer(1, 8)]))
            elif kind == "image":
                parts = arg.split("|")
                path = base_dir / parts[0]
                cap = parts[1] if len(parts) > 1 else ""
                width = float(parts[2]) * mm if len(parts) > 2 else CONTENT_W
                if path.exists():
                    img = Image(str(path))
                    ratio = img.imageHeight / img.imageWidth
                    img.drawWidth, img.drawHeight = width, width * ratio
                    out.append(KeepTogether([img, Paragraph(inline(cap), ST["caption"])]))
                else:
                    out.append(Paragraph(f"<i>[image not available: {escape(parts[0])}]</i>", ST["caption"]))
            elif kind == "table":
                spec = tables.get(arg)
                if spec:
                    out.append(make_table(spec["rows"], True, spec.get("widths"), spec.get("font", 8)))
                    if spec.get("note"):
                        out.append(Paragraph(inline(spec["note"]), ST["caption"]))
                    out.append(Spacer(1, 6))
                else:
                    out.append(Paragraph(f"<i>[data table '{escape(arg)}' unavailable in this build]</i>", ST["caption"]))
            elif kind == "text":
                for p in str(texts.get(arg, f"[text '{arg}' unavailable]")).split("\n\n"):
                    out.append(Paragraph(inline(p), ST["body"]))
            i += 1
            continue
        if s.startswith("# "):
            flush()
            if chapter_breaks and not first_h1:
                out.append(PageBreak())
            first_h1 = False
            out.append(Paragraph(inline(s[2:]), ST["h1"]))
            i += 1
            continue
        if s.startswith("## "):
            flush()
            out.append(CondPageBreak(30 * mm))
            out.append(Paragraph(inline(s[3:]), ST["h2"]))
            i += 1
            continue
        if s.startswith("### "):
            flush()
            out.append(CondPageBreak(18 * mm))
            out.append(Paragraph(inline(s[4:]), ST["h3"]))
            i += 1
            continue
        if s == "---":
            flush()
            out.append(Spacer(1, 6))
            i += 1
            continue
        if s.startswith("|") and i + 1 < len(lines) and re.match(r"^\s*\|[\s:\-|]+\|\s*$", lines[i + 1]):
            flush()
            rows = []
            rows.append([c.strip() for c in s.strip("|").split("|")])
            i += 2
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append([c.strip() for c in lines[i].strip().strip("|").split("|")])
                i += 1
            out.append(make_table(rows))
            out.append(Spacer(1, 6))
            continue
        if s.startswith("> "):
            flush()
            quote = []
            while i < len(lines) and lines[i].strip().startswith(">"):
                quote.append(lines[i].strip()[1:].strip())
                i += 1
            out.append(Box(Paragraph(inline(" ".join(quote)), ST["callout"]), bg=colors.HexColor("#eef5fe"), border=BLUE))
            out.append(Spacer(1, 6))
            continue
        bm = re.match(r"^(\s*)([-*]|\d+\.)\s+(.*)$", ln)
        if bm:
            flush()
            depth = len(bm.group(1)) // 2
            marker = bm.group(2)
            text = bm.group(3)
            while i + 1 < len(lines) and lines[i + 1].startswith(" " * (len(bm.group(1)) + 2)) and lines[i + 1].strip() and not re.match(r"^\s*([-*]|\d+\.)\s+", lines[i + 1]):
                i += 1
                text += " " + lines[i].strip()
            style = ParagraphStyle(f"b{depth}", parent=ST["bullet"], leftIndent=12 + 12 * depth, bulletIndent=2 + 12 * depth)
            bullet = "\u2022" if marker in "-*" and UNICODE_OK else ("-" if marker in "-*" else marker)
            out.append(Paragraph(inline(text), style, bulletText=bullet))
            i += 1
            continue
        if not s:
            flush()
            i += 1
            continue
        para.append(s)
        i += 1
    flush()
    return out


def build_pdf(path: Path, title: str, subtitle: str, header_label: str, cover_lines: list[str], story: list, toc: bool = True) -> None:
    doc = FineDoc(str(path), title, subtitle, header_label)
    full = cover_story(title, subtitle, cover_lines) + (toc_story() if toc else []) + story
    doc.multiBuild(full)


def now_text() -> str:
    return datetime.now().strftime("%d %B %Y")
