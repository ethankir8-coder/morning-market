#!/usr/bin/env python3
"""
Morning Market Brief — fully automated daily generator.

Pipeline:
  1. Call the Claude API (with the web_search tool) to gather overnight market
     data and compose the brief as a strict JSON object.
  2. Render a 2–3 page A4 PDF with ReportLab (deterministic layout).
  3. Delete any prior Morning_Market_Brief_*.pdf, save today's dated file.
  4. Email it to all recipients via Gmail SMTP.

All secrets come from environment variables — nothing is hardcoded.
Designed to run head-less on GitHub Actions (see .github/workflows/morning_brief.yml).

Required env vars:
  ANTHROPIC_API_KEY   - Claude API key
  SMTP_USER           - Gmail address that sends the mail (e.g. you@gmail.com)
  SMTP_PASSWORD       - Gmail *app password* (NOT your normal password)
Optional env vars (sensible defaults shown):
  CLAUDE_MODEL        - default "claude-sonnet-4-6"
  SMTP_HOST           - default "smtp.gmail.com"
  SMTP_PORT           - default "465"
  MAIL_FROM           - default = SMTP_USER
  MAIL_TO             - comma-separated; default "ethankirstein@gmail.com,jacmil@tiscali.co.za"
  OUTDIR              - default current working directory
"""

import os
import re
import json
import glob
import smtplib
from datetime import datetime
from zoneinfo import ZoneInfo
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.mime.base import MIMEBase
from email import encoders

import anthropic
from reportlab.lib.pagesizes import A4
from reportlab.platypus import (SimpleDocTemplate, Paragraph, Spacer, Table,
                                TableStyle, HRFlowable, PageBreak)
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib import colors
from reportlab.lib.units import mm

# ----------------------------------------------------------------------------
# Config
# ----------------------------------------------------------------------------
SAST = ZoneInfo("Africa/Johannesburg")
NOW = datetime.now(SAST)
DATE_LONG = NOW.strftime("%A, %d %B %Y")
DATE_ISO = NOW.strftime("%Y-%m-%d")
WEEKDAY = NOW.weekday()  # Mon=0 .. Sun=6
SECTOR_BY_DAY = {0: "Financials", 1: "Resources", 2: "Industrials",
                 3: "Consumer", 4: "Tech / Global", 5: "Tech / Global",
                 6: "Financials"}
SECTOR = SECTOR_BY_DAY[WEEKDAY]

OUTDIR = os.environ.get("OUTDIR", os.getcwd())
MODEL = os.environ.get("CLAUDE_MODEL", "claude-sonnet-4-6")
MAIL_TO = [e.strip() for e in os.environ.get(
    "MAIL_TO", "ethankirstein@gmail.com,jacmil@tiscali.co.za").split(",") if e.strip()]

NAVY = colors.HexColor("#1a1a2e")
GREY = colors.HexColor("#888888")
GRID = colors.HexColor("#cccccc")
SHADE = colors.HexColor("#f7f7f7")

# ----------------------------------------------------------------------------
# 1. Gather data + compose content via Claude (with web search)
# ----------------------------------------------------------------------------
SCHEMA_HINT = """
Return ONE JSON object (no markdown fences, no commentary) with exactly these keys:

{
  "overnight": [5 strings],                       // "60 seconds" bullets; lead with the macro theme. May use <b>..</b>.
  "global_snapshot": [[asset, level, move, context], ...],  // ~13 rows: S&P 500, Nasdaq, Dow, DAX, Nikkei 225, Hang Seng, DXY, VIX, US 10y, Gold, Brent, Copper, Bitcoin
  "big_theme": "string",                          // <=5 sentences, opinionated, SA/EM read-through
  "jse_pulse": [[index, prior_close, move, reason], ...],   // ALSI(J203), Top40(J200), Resources10(J210), Industrials25(J211), Financials15(J212), USD/ZAR, SA 10y yield
  "jse_open_bias": "string",                      // one sentence: net open bias + leading sector
  "sector_intro": "string",                       // 1 sentence framing today's sector spotlight
  "sector_rows": [[ticker, last, why_relevant, level_or_catalyst], ...],   // 3-4 fresh JSE names (NOT holdings)
  "ideas": [[ticker, thesis_2_sentences, key_risk, level_to_watch], ...],  // 2-3 actionable ideas
  "calendar": [[time_SAST, event, consensus, sa_em_relevance], ...],       // <=6 events; flag Core PCE/NFP/FOMC/major EM CB
  "sens": [strings]                               // material JSE SENS in last 24h; [] if none
}

TONE: Plain, clear, easy to follow — write so a smart non-specialist gets it on the
first read. Avoid or briefly unpack jargon (e.g. "DXY (the US dollar's strength)",
"bps = hundredths of a percent"). Always pair a market move with a plain-language WHY
and what it means for a South African investor. Stay extremely informative and specific
(real numbers, named drivers) — simple wording, not simple content. No padding.
Never fabricate a number: if not verifiable, use "n/a". JSE index values are prior-close.
Use the LATEST data you can find via web search.
"""

def gather_data() -> dict:
    client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
    system = (
        "You write a clear, plain-language pre-open market brief for a "
        "South African investor who is smart but not a markets specialist. "
        "It is " + DATE_LONG + " (SAST), before the JSE "
        "opens at 09:00. Today's Sector Spotlight is: " + SECTOR + ". "
        "Use the web_search tool to gather the latest overnight global and JSE "
        "data, today's economic calendar, and any material JSE SENS in the last "
        "24h. Then output the brief as strict JSON.\n" + SCHEMA_HINT
    )
    resp = client.messages.create(
        model=MODEL,
        max_tokens=4096,
        system=system,
        tools=[{"type": "web_search_20250305", "name": "web_search", "max_uses": 8}],
        messages=[{"role": "user", "content":
                   "Research and produce today's Morning Market Brief data as a "
                   "single JSON object now."}],
    )
    text = "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")
    return _parse_json(text)

def _parse_json(text: str) -> dict:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.MULTILINE).strip()
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        raise ValueError("No JSON object found in model output:\n" + text[:500])
    return json.loads(text[start:end + 1])

# ----------------------------------------------------------------------------
# 2. Render PDF (ReportLab)
# ----------------------------------------------------------------------------
styles = getSampleStyleSheet()
body = ParagraphStyle("body", parent=styles["Normal"], fontName="Helvetica", fontSize=8.5, leading=11)
bullet = ParagraphStyle("bullet", parent=body, leftIndent=10, spaceAfter=2.5)
sec = ParagraphStyle("sec", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=9, leading=11, textColor=NAVY, spaceBefore=2, spaceAfter=1)
cell = ParagraphStyle("cell", parent=styles["Normal"], fontName="Helvetica", fontSize=8, leading=9.5)
cellb = ParagraphStyle("cellb", parent=cell, fontName="Helvetica-Bold")

def section(title):
    return [Paragraph(title.upper(), sec),
            HRFlowable(width="100%", thickness=0.8, color=NAVY, spaceBefore=1, spaceAfter=4)]

def P(t, bold=False):
    return Paragraph("" if t is None else str(t), cellb if bold else cell)

def grid_table(rows, col_widths, header):
    data = [[P(c, True) for c in header]] + [[P(c) for c in r] for r in rows]
    t = Table(data, colWidths=col_widths, repeatRows=1)
    cmds = [("GRID", (0, 0), (-1, -1), 0.4, GRID),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 2.5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
            ("LEFTPADDING", (0, 0), (-1, -1), 4),
            ("RIGHTPADDING", (0, 0), (-1, -1), 4),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold")]
    for r in range(1, len(data)):
        if r % 2 == 1:
            cmds.append(("BACKGROUND", (0, r), (-1, r), SHADE))
    t.setStyle(TableStyle(cmds))
    return t

def _furniture(canvas, doc, first):
    w, h = A4
    canvas.saveState()
    if first:
        canvas.setFillColor(NAVY)
        canvas.rect(0, h - 64, w, 64, fill=1, stroke=0)
        canvas.setFillColor(colors.white)
        canvas.setFont("Helvetica-Bold", 18)
        canvas.drawString(18 * mm, h - 30, "MORNING MARKET BRIEF")
        canvas.setFont("Helvetica", 8)
        canvas.drawRightString(w - 18 * mm, h - 24, DATE_LONG)
        canvas.setFont("Helvetica-Bold", 8)
        canvas.drawRightString(w - 18 * mm, h - 36, "PRE-OPEN  ·  JSE 09:00")
    canvas.setFillColor(GREY)
    canvas.setFont("Helvetica", 7)
    canvas.drawCentredString(w / 2, 10 * mm,
        f"Morning Market Brief  ·  {DATE_LONG}  ·  Not financial advice")
    canvas.restoreState()

def build_pdf(data: dict, path: str):
    story = [Spacer(1, 34)]
    # (1)
    story += section("①  Overnight in 60 Seconds")
    for b in data.get("overnight", []):
        story.append(Paragraph("• " + b, bullet))
    story.append(Spacer(1, 4))
    # (2)
    story += section("②  Global Snapshot")
    story.append(grid_table(data.get("global_snapshot", []),
                            [32 * mm, 24 * mm, 22 * mm, 96 * mm],
                            ["Asset", "Level", "Move", "Context"]))
    story.append(Spacer(1, 6))
    # (3)
    story += section("③  The Big Theme")
    story.append(Paragraph(data.get("big_theme", ""), body))
    story.append(PageBreak())
    # (4)
    story += section("④  JSE Pulse")
    story.append(grid_table(data.get("jse_pulse", []),
                            [40 * mm, 24 * mm, 20 * mm, 90 * mm],
                            ["Index / Asset", "Prior Close", "Move", "Reason"]))
    if data.get("jse_open_bias"):
        story.append(Paragraph("<b>Open bias:</b> " + data["jse_open_bias"], body))
    story.append(Spacer(1, 6))
    # (5)
    story += section(f"⑤  Sector Spotlight — {SECTOR}")
    if data.get("sector_intro"):
        story.append(Paragraph(data["sector_intro"], body))
        story.append(Spacer(1, 2))
    story.append(grid_table(data.get("sector_rows", []),
                            [34 * mm, 16 * mm, 76 * mm, 48 * mm],
                            ["Ticker", "Last", "Why relevant today", "Level / catalyst"]))
    story.append(Spacer(1, 6))
    # (6)
    story += section("⑥  Idea Generation — Screens & Signals")
    story.append(grid_table(data.get("ideas", []),
                            [30 * mm, 78 * mm, 38 * mm, 28 * mm],
                            ["Ticker", "Thesis", "Key risk", "Level to watch"]))
    story.append(Spacer(1, 6))
    # (7)
    story += section("⑦  Today’s Calendar")
    story.append(grid_table(data.get("calendar", []),
                            [22 * mm, 70 * mm, 30 * mm, 52 * mm],
                            ["Time (SAST)", "Event", "Consensus", "SA / EM relevance"]))
    # (8) optional
    sens = data.get("sens", [])
    if sens:
        story.append(Spacer(1, 6))
        story += section("⑧  SENS Watch")
        for s in sens:
            story.append(Paragraph("• " + s, bullet))

    doc = SimpleDocTemplate(path, pagesize=A4, topMargin=18 * mm, bottomMargin=18 * mm,
                            leftMargin=18 * mm, rightMargin=18 * mm,
                            title="Morning Market Brief")
    doc.build(story,
              onFirstPage=lambda c, d: _furniture(c, d, True),
              onLaterPages=lambda c, d: _furniture(c, d, False))

# ----------------------------------------------------------------------------
# 3. File handling
# ----------------------------------------------------------------------------
def save_pdf(data: dict) -> str:
    for f in glob.glob(os.path.join(OUTDIR, "Morning_Market_Brief_*.pdf")):
        os.remove(f)
    path = os.path.join(OUTDIR, f"Morning_Market_Brief_{DATE_ISO}.pdf")
    build_pdf(data, path)
    return path

# ----------------------------------------------------------------------------
# 4. Email via SMTP
# ----------------------------------------------------------------------------
def send_email(pdf_path: str, data: dict):
    user = os.environ["SMTP_USER"]
    pwd = os.environ["SMTP_PASSWORD"]
    host = os.environ.get("SMTP_HOST", "smtp.gmail.com")
    port = int(os.environ.get("SMTP_PORT", "465"))
    sender = os.environ.get("MAIL_FROM", user)

    take = (data.get("overnight", [""])[0] or "").replace("<b>", "").replace("</b>", "")
    msg = MIMEMultipart()
    msg["From"] = sender
    msg["To"] = ", ".join(MAIL_TO)
    msg["Subject"] = f"Morning Market Brief — {DATE_ISO}"
    msg.attach(MIMEText(
        f"Brief attached. JSE opens 09:00.\n\n{take}\n\nNot financial advice.",
        "plain"))
    with open(pdf_path, "rb") as f:
        part = MIMEBase("application", "octet-stream")
        part.set_payload(f.read())
    encoders.encode_base64(part)
    part.add_header("Content-Disposition",
                    f'attachment; filename="{os.path.basename(pdf_path)}"')
    msg.attach(part)

    with smtplib.SMTP_SSL(host, port) as server:
        server.login(user, pwd)
        server.sendmail(sender, MAIL_TO, msg.as_string())

# ----------------------------------------------------------------------------
def main():
    print(f"[{DATE_ISO}] gathering data (sector spotlight: {SECTOR}) ...")
    data = gather_data()
    pdf = save_pdf(data)
    print(f"[{DATE_ISO}] wrote {pdf} ({os.path.getsize(pdf)} bytes)")
    send_email(pdf, data)
    print(f"[{DATE_ISO}] emailed to: {', '.join(MAIL_TO)}")

if __name__ == "__main__":
    main()
