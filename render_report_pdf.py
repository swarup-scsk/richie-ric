"""Render the report model (plain dict from build_report) to a styled PDF.

Uses reportlab (pure Python, no system libraries) so it runs reliably in
GitHub Actions. Information only; a disclaimer is printed on every report.
"""

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (Paragraph, SimpleDocTemplate, Spacer, Table,
                                TableStyle)

MINT = colors.HexColor("#00C389")
INK = colors.HexColor("#1E2330")
GREY = colors.HexColor("#6B7280")
LINE = colors.HexColor("#E5E7EB")
RED = colors.HexColor("#D1495B")

_SEV_COLOR = {"high": RED, "medium": colors.HexColor("#E08A00"),
              "low": colors.HexColor("#B59A00"), "info": GREY}


def _styles():
    ss = getSampleStyleSheet()
    ss.add(ParagraphStyle("H1", parent=ss["Title"], textColor=INK,
                          fontName="Helvetica-Bold", fontSize=20, spaceAfter=2))
    ss.add(ParagraphStyle("Sub", parent=ss["Normal"], textColor=GREY,
                          fontSize=9, spaceAfter=10))
    ss.add(ParagraphStyle("H2", parent=ss["Heading2"], textColor=INK,
                          fontName="Helvetica-Bold", fontSize=12,
                          spaceBefore=12, spaceAfter=4))
    ss.add(ParagraphStyle("Body", parent=ss["Normal"], textColor=INK,
                          fontSize=9.5, leading=13, alignment=TA_LEFT))
    ss.add(ParagraphStyle("Small", parent=ss["Normal"], textColor=GREY,
                          fontSize=8, leading=11))
    return ss


def _money(v):
    return f"£{v:,.0f}" if isinstance(v, (int, float)) else "-"


def _pct(v, signed=True):
    if not isinstance(v, (int, float)):
        return "-"
    return f"{v:+.1f}%" if signed else f"{v:.1f}%"


def _snapshot_table(snap, ss):
    rows = [
        ["Account value", _money(snap.get("account_value")),
         "Total profit/loss", _signed_money(snap.get("pnl_gbp"))
         + "  " + _pct(snap.get("pnl_pct"))],
        ["Holdings", _money(snap.get("holdings_value")),
         "Today (est.)", _signed_money(snap.get("day_gbp"))
         + "  " + _pct(snap.get("day_pct"))],
        ["Cash free", _money(snap.get("cash_free"))
         + (f"  ({snap['cash_pct']:.0f}%)" if isinstance(snap.get("cash_pct"), (int, float)) else ""),
         "Invested", _money(snap.get("invested"))],
    ]
    up, dn = snap.get("top_up"), snap.get("top_down")
    if up or dn:
        rows.append([
            "Best today", f"{up[0]} {_pct(up[1])}" if up else "-",
            "Weakest today", f"{dn[0]} {_pct(dn[1])}" if dn else "-"])
    t = Table(rows, colWidths=[32 * mm, 55 * mm, 35 * mm, 55 * mm])
    t.setStyle(TableStyle([
        ("FONT", (0, 0), (-1, -1), "Helvetica", 9),
        ("FONT", (0, 0), (0, -1), "Helvetica-Bold", 9),
        ("FONT", (2, 0), (2, -1), "Helvetica-Bold", 9),
        ("TEXTCOLOR", (0, 0), (-1, -1), INK),
        ("LINEBELOW", (0, 0), (-1, -2), 0.3, LINE),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    return t


def _signed_money(v):
    return f"£{v:+,.0f}" if isinstance(v, (int, float)) else "-"


def _considerations_block(cons, ss, story):
    story.append(Paragraph("Considerations to evaluate (your call)", ss["H2"]))
    story.append(Paragraph(
        "Matched against the stops, trims and buy zones in your own plan. "
        "These are observations, not recommendations. Every trade is your "
        "decision, in the Trading 212 app.", ss["Small"]))
    story.append(Spacer(1, 4))

    def _list(title, items):
        story.append(Paragraph(title, ss["Body"]))
        if not items:
            story.append(Paragraph("<i>Nothing flagged against your plan.</i>",
                                   ss["Small"]))
            return
        for it in items:
            story.append(Paragraph(
                f"<b>{it['subject']}</b> &nbsp;<font color='#00855f'>"
                f"{it['status']}</font><br/>{it['detail']}", ss["Body"]))
            story.append(Spacer(1, 2))

    _list("To review for trimming or exit:", cons.get("sell", []))
    story.append(Spacer(1, 4))
    _list("To review for buying or adding:", cons.get("buy", []))


def _findings_block(findings, ss, story):
    actionable = [f for f in findings if f["severity"] in ("high", "medium")]
    story.append(Paragraph("What stands out", ss["H2"]))
    if not actionable:
        story.append(Paragraph(
            "Nothing stands out as a concentration or drawdown risk today.",
            ss["Body"]))
    for f in findings:
        dot = _SEV_COLOR.get(f["severity"], GREY)
        dot_hex = "#" + dot.hexval()[2:]
        story.append(Paragraph(
            f"<font color='{dot_hex}'>&#9679;</font> "
            f"<b>{f['headline']}</b><br/>"
            f"<font color='#6B7280'>{f['detail']}</font>", ss["Body"]))
        story.append(Spacer(1, 3))


def _weights_table(title, rows, ss, story):
    if not rows:
        return
    story.append(Paragraph(title, ss["Body"]))
    data = [["", "% of account"]] + [[n, f"{w:.1f}%"] for n, w in rows]
    t = Table(data, colWidths=[90 * mm, 30 * mm])
    t.setStyle(TableStyle([
        ("FONT", (0, 0), (-1, -1), "Helvetica", 8.5),
        ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 8.5),
        ("TEXTCOLOR", (0, 0), (-1, -1), INK),
        ("LINEBELOW", (0, 0), (-1, 0), 0.4, MINT),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F6F7F9")]),
        ("ALIGN", (1, 0), (1, -1), "RIGHT"),
        ("TOPPADDING", (0, 0), (-1, -1), 2.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
    ]))
    story.append(t)
    story.append(Spacer(1, 6))


def _holdings_table(holdings, ss, story):
    if not holdings:
        return
    story.append(Paragraph("Every holding", ss["H2"]))
    data = [["Company", "Weight", "Worth", "P/L", "Off high"]]
    for h in holdings:
        data.append([
            h["Name"][:34],
            _pct(h["Weight %"], signed=False),
            _money(h["Worth now"]),
            _pct(h["Gain/Loss %"]),
            _pct(h["Off 52w high %"]),
        ])
    t = Table(data, colWidths=[72 * mm, 22 * mm, 30 * mm, 24 * mm, 24 * mm])
    t.setStyle(TableStyle([
        ("FONT", (0, 0), (-1, -1), "Helvetica", 8),
        ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 8),
        ("TEXTCOLOR", (0, 0), (-1, -1), INK),
        ("LINEBELOW", (0, 0), (-1, 0), 0.4, MINT),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F6F7F9")]),
        ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
        ("TOPPADDING", (0, 0), (-1, -1), 2.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
    ]))
    story.append(t)


def _ideas_block(ideas, ss, story):
    story.append(Paragraph("Ideas to evaluate (screened candidates)", ss["H2"]))
    story.append(Paragraph(
        "Top names from the strategy screens across ~1,300 US, UK and EU "
        "companies, each tagged with the strategies it matched. Mechanical "
        "screen results - candidates for your own research, not "
        "recommendations. See 'What the tags mean' at the end.", ss["Small"]))
    story.append(Spacer(1, 4))
    if not ideas:
        story.append(Paragraph(
            "No idea candidates were available for this run.", ss["Body"]))
        return
    for it in ideas:
        tags = " · ".join(it.get("tags", []))
        held = ("  <font color='#B59A00'>you already hold this</font>"
                if it.get("held") else "")
        price = (f" @ {it['price']:,.2f}"
                 if isinstance(it.get("price"), (int, float)) else "")
        why = (f"<br/><font color='#6B7280'>{it['why']}</font>"
               if it.get("why") else "")
        story.append(Paragraph(
            f"<b>{it['name']}</b>{price} &nbsp;"
            f"<font color='#00855f'>[{tags}]</font>{held}{why}", ss["Body"]))
        story.append(Spacer(1, 2))


def _appendix_block(idea_tags, ss, story):
    if not idea_tags:
        return
    story.append(Spacer(1, 8))
    story.append(Paragraph("What the tags mean", ss["H2"]))
    for tag, text in idea_tags:
        story.append(Paragraph(f"<b>{tag}.</b> {text}", ss["Small"]))
        story.append(Spacer(1, 2))


def render(model: dict, path: str):
    ss = _styles()
    doc = SimpleDocTemplate(path, pagesize=A4,
                            leftMargin=16 * mm, rightMargin=16 * mm,
                            topMargin=14 * mm, bottomMargin=14 * mm,
                            title="Portfolio report")
    story = []
    story.append(Paragraph("Portfolio report", ss["H1"]))
    story.append(Paragraph(
        f"{model.get('focus', '')} &nbsp;&bull;&nbsp; {model.get('generated_at', '')}",
        ss["Sub"]))

    if not model.get("data_complete", True):
        story.append(Paragraph(
            "Note: some company details (sector, country) could not be "
            "loaded, so sector and geography sections may be partial.",
            ss["Small"]))
        story.append(Spacer(1, 4))

    story.append(Paragraph("Snapshot", ss["H2"]))
    story.append(_snapshot_table(model.get("snapshot", {}), ss))

    _considerations_block(model.get("considerations", {}), ss, story)
    _ideas_block(model.get("ideas", []), ss, story)
    _findings_block(model.get("findings", []), ss, story)

    bd = model.get("breakdowns", {})
    if bd.get("sector") or bd.get("country"):
        story.append(Paragraph("Breakdowns", ss["H2"]))
        _weights_table("By sector", bd.get("sector", []), ss, story)
        _weights_table("By country", bd.get("country", []), ss, story)

    _holdings_table(model.get("holdings", []), ss, story)

    _appendix_block(model.get("idea_tags", []), ss, story)

    story.append(Spacer(1, 10))
    story.append(Paragraph(
        "This report is information, not financial advice. Prices from Yahoo "
        "Finance can lag ~15 minutes. All levels are in each stock's own "
        "currency (pence for London listings). Every trade is your own "
        "decision, made manually in Trading 212.", ss["Small"]))

    doc.build(story)
    return path
