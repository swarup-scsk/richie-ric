"""Render the report model as an inline HTML email (same model as the PDF).

Built for Gmail on a phone: one 600px column, inline styles only, tables for
layout, no scripts (Gmail strips them). Interactivity is links: buttons open
the app (My Plan for proposals) and stock names open that stock in the app,
or Yahoo Finance if APP_URL is not set. Nothing in the email can change your
plan or your account; approvals happen in the app behind your passcode.
"""

from __future__ import annotations

import datetime as dt
import html
import os
from urllib.parse import quote as _q

INK, MUTED, LINE, BG = "#111827", "#6B7280", "#E5E7EB", "#F6F7F9"
RED, GREEN, AMBER, MINT = "#B42318", "#0F7B3F", "#B54708", "#0E9384"
FONT = ("-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,"
        "sans-serif")
UPCOMING_DAYS = 14


def _e(s) -> str:
    return html.escape(str(s if s is not None else ""))


def _app() -> str:
    return (os.getenv("APP_URL") or "").strip().rstrip("/")


def stock_link(symbol: str | None, name: str) -> str:
    if not symbol or symbol == "unmapped":
        return _e(name)
    url = (f"{_app()}/?symbol={_q(symbol)}" if _app()
           else f"https://finance.yahoo.com/quote/{_q(symbol)}")
    return (f'<a href="{_e(url)}" style="color:{INK};text-decoration:none;'
            f'border-bottom:1px dotted {MUTED}">{_e(name)}</a>')


def _button(label: str, url: str, colour: str = MINT) -> str:
    return (f'<a href="{_e(url)}" style="display:inline-block;background:{colour};'
            f'color:#ffffff;text-decoration:none;font-weight:600;font-size:14px;'
            f'padding:10px 16px;border-radius:8px">{_e(label)}</a>')


def _chip(text: str, colour: str) -> str:
    return (f'<span style="display:inline-block;font-size:12px;font-weight:600;'
            f'color:{colour};border:1px solid {colour};border-radius:999px;'
            f'padding:1px 8px;white-space:nowrap">{_e(text)}</span>')


def _money(v, signed=False) -> str:
    if not isinstance(v, (int, float)):
        return "-"
    if signed:
        return f"{'+' if v >= 0 else '-'}£{abs(v):,.0f}"
    return f"£{v:,.0f}"


def _pct(v, signed=True) -> str:
    if not isinstance(v, (int, float)):
        return "-"
    return f"{v:+.1f}%" if signed else f"{v:.1f}%"


def _tone(v) -> str:
    return GREEN if isinstance(v, (int, float)) and v >= 0 else (
        RED if isinstance(v, (int, float)) else MUTED)


def _section(title: str, inner: str, note: str = "") -> str:
    n = (f'<div style="font-size:12px;color:{MUTED};margin:2px 0 8px">'
         f'{_e(note)}</div>') if note else ""
    return (f'<tr><td style="padding:18px 20px 0">'
            f'<div style="font-size:15px;font-weight:700;color:{INK};'
            f'border-bottom:2px solid {MINT};padding-bottom:4px;margin-bottom:6px">'
            f'{_e(title)}</div>{n}{inner}</td></tr>')


def _rows(rows: list[str]) -> str:
    return ('<table role="presentation" width="100%" cellpadding="0" '
            'cellspacing="0" style="border-collapse:collapse">'
            + "".join(rows) + "</table>")


def _row(left: str, right: str = "", sub: str = "", shade=False) -> str:
    bg = f"background:{BG};" if shade else ""
    s = (f'<div style="font-size:12px;color:{MUTED};margin-top:2px">{sub}</div>'
         if sub else "")
    return (f'<tr><td style="{bg}padding:8px 6px;border-bottom:1px solid {LINE};'
            f'font-size:14px;color:{INK};vertical-align:top">{left}{s}</td>'
            f'<td style="{bg}padding:8px 6px;border-bottom:1px solid {LINE};'
            f'text-align:right;vertical-align:top;white-space:nowrap">{right}</td></tr>')


# ------------------------------------------------------------------ blocks

def _tiles(snap: dict) -> str:
    def tile(label, value, sub="", colour=INK):
        return (f'<td width="50%" style="padding:6px;vertical-align:top">'
                f'<div style="background:{BG};border-radius:10px;padding:10px 12px">'
                f'<div style="font-size:12px;color:{MUTED}">{_e(label)}</div>'
                f'<div style="font-size:18px;font-weight:700;color:{colour}">{value}</div>'
                f'<div style="font-size:12px;color:{MUTED}">{sub}</div></div></td>')
    cash_sub = (f"{snap['cash_pct']:.0f}% of account"
                if isinstance(snap.get("cash_pct"), (int, float)) else "")
    return ('<table role="presentation" width="100%" cellpadding="0" cellspacing="0">'
            '<tr>' + tile("Account value", _money(snap.get("account_value")))
            + tile("Today (est.)", _money(snap.get("day_gbp"), True),
                   _pct(snap.get("day_pct")), _tone(snap.get("day_gbp")))
            + '</tr><tr>'
            + tile("Total profit/loss", _money(snap.get("pnl_gbp"), True),
                   _pct(snap.get("pnl_pct")), _tone(snap.get("pnl_gbp")))
            + tile("Cash free", _money(snap.get("cash_free")), cash_sub)
            + '</tr></table>')


def _needs_you(model: dict) -> str:
    rows = []
    for a in model.get("crossed") or []:
        sell = "stop" in a["label"].lower() or "Trim" in a["label"]
        lvl = (f"{a['level']:,.2f}" if isinstance(a.get("level"), (int, float))
               else "-")
        px = (f"{a['price']:,.2f}" if isinstance(a.get("price"), (int, float))
              else "-")
        rows.append(_row(stock_link(a.get("symbol"), a["name"]),
                         _chip(a["label"], RED if sell else GREEN),
                         f"Price {px} · your level {lvl}"
                         + (f" · {_e(a['basis'])}" if a.get("basis") else "")))
    import proposer
    for p in model.get("proposals") or []:
        label, before, after = proposer.describe_change(p)
        rows.append(_row(
            stock_link(p.get("symbol"), p.get("name") or p.get("symbol")),
            _chip("Proposal", AMBER),
            f"{_e(label)}: {_e(before)} &rarr; <b>{_e(after)}</b><br>"
            f"Why: {_e(p.get('why'))}<br>Cancel if: {_e(p.get('cancel_if'))}"))
    if not rows:
        return ""
    btn = ""
    n = len(model.get("proposals") or [])
    if n and _app():
        btn = (f'<div style="padding:12px 0 0">'
               + _button(f"Review {n} proposal{'s' if n != 1 else ''} in the app",
                         f"{_app()}/?page=plan") + "</div>")
    return _section("Needs you", _rows(rows) + btn,
                    "Plan levels crossed and AI proposals waiting for your "
                    "approval. Nothing changes until you act.")


def _watching(cons: dict) -> str:
    rows = []
    for it in cons.get("sell", []):
        rows.append(_row(_e(it["subject"]), _chip(it["status"], RED),
                         _e(it.get("detail", ""))))
    for it in cons.get("buy", []):
        rows.append(_row(_e(it["subject"]), _chip(it["status"], GREEN),
                         _e(it.get("detail", ""))))
    if not rows:
        return ""
    return _section("Worth watching", _rows(rows),
                    "Matched against your own stops, trims and buy zones. "
                    "Observations, not recommendations.")


def _upcoming(model: dict, today: dt.date | None = None) -> str:
    today = today or dt.date.today()
    rows = []
    for e in sorted(model.get("events") or [], key=lambda e: e.get("date", "")):
        try:
            d = dt.date.fromisoformat(str(e.get("date"))[:10])
        except ValueError:
            continue
        days = (d - today).days
        if 0 <= days <= UPCOMING_DAYS:
            when = "today" if days == 0 else (
                "tomorrow" if days == 1 else f"in {days} days")
            risk = e.get("gap_risk")
            rows.append(_row(_e(e.get("event")),
                             _chip(f"{d:%a %d %b}", MUTED),
                             _e(when) + (f" · gap risk {_e(risk)}" if risk else "")))
    if not rows:
        return ""
    return _section("Coming up", _rows(rows),
                    f"Results and events in the next {UPCOMING_DAYS} days.")


def _stands_out(findings: list) -> str:
    sev = {"high": RED, "medium": AMBER}
    rows = [_row(f'<span style="color:{sev[f["severity"]]}">&#9679;</span> '
                 f'<b>{_e(f["headline"])}</b>', "", _e(f.get("detail", "")))
            for f in findings if f.get("severity") in sev]
    return _section("What stands out", _rows(rows)) if rows else ""


def _holdings(hold: list) -> str:
    if not hold:
        return ""
    head = (f'<tr><td style="font-size:12px;color:{MUTED};padding:4px 6px">'
            f'Company · weight</td><td style="font-size:12px;color:{MUTED};'
            f'padding:4px 6px;text-align:right">P/L · off high</td></tr>')
    rows = [head]
    for i, h in enumerate(hold):
        gl, off = h.get("Gain/Loss %"), h.get("Off 52w high %")
        rows.append(_row(
            stock_link(h.get("Symbol"), str(h["Name"])[:34])
            + f' <span style="color:{MUTED};font-size:12px">'
              f'{_pct(h.get("Weight %"), False)}</span>',
            f'<span style="color:{_tone(gl)};font-weight:600">{_pct(gl)}</span>'
            f'<div style="font-size:12px;color:{MUTED}">{_pct(off)}</div>',
            shade=i % 2 == 1))
    return _section("Every holding", _rows(rows))


def _ideas(ideas: list, top: int = 5) -> str:
    if not ideas:
        return ""
    rows = []
    for it in ideas[:top]:
        up = it.get("upside")
        tags = " ".join(_chip(t, MUTED) for t in (it.get("tags") or [])[:3])
        rows.append(_row(
            stock_link(it.get("symbol"), it.get("name") or it.get("symbol")),
            f'<span style="color:{_tone(up)};font-weight:600">'
            f'{_pct(up, True) if isinstance(up, (int, float)) else "-"}</span>'
            f'<div style="font-size:12px;color:{MUTED}">to target</div>',
            tags + (f"<br>{_e(it.get('why'))}" if it.get("why") else "")))
    more = len(ideas) - top
    note = ("Screened candidates for your own research, not recommendations."
            + (f" {more} more in the attached PDF." if more > 0 else ""))
    return _section("Ideas to research", _rows(rows), note)


def _footer(model: dict) -> str:
    warn = []
    if model.get("unchecked"):
        warn.append("Some levels could not be checked today (no price history): "
                    + ", ".join(model["unchecked"]))
    if model.get("price_mismatches"):
        warn.append("Price check failed, Yahoo data ignored for: "
                    + ", ".join(model["price_mismatches"]))
    w = "".join(f'<div style="font-size:12px;color:{AMBER};margin-bottom:6px">'
                f'{_e(x)}</div>' for x in warn)
    btn = (f'<div style="padding:4px 0 14px">'
           + _button("Open dashboard", _app() + "/", INK) + "</div>"
           if _app() else "")
    return (f'<tr><td style="padding:20px">{btn}{w}'
            f'<div style="font-size:12px;color:{MUTED};line-height:1.5">'
            "The full report is attached as a PDF. Information, not financial "
            "advice. Prices can lag about 15 minutes; levels are in each stock's "
            "own currency (pence for London listings). Every trade is your own "
            "decision, made in Trading 212.</div></td></tr>")


def verdict(model: dict) -> tuple[str, str]:
    n = len(model.get("crossed") or []) + len(model.get("proposals") or [])
    if n:
        return f"{n} thing{'s' if n != 1 else ''} need{'' if n != 1 else 's'} you", AMBER
    return "Nothing needs you today", GREEN


# ------------------------------------------------------------------ public

def render(model: dict, today: dt.date | None = None) -> str:
    text, colour = verdict(model)
    body = "".join([
        _section("Snapshot", _tiles(model.get("snapshot") or {})),
        _needs_you(model),
        _upcoming(model, today),
        _watching(model.get("considerations") or {}),
        _stands_out(model.get("findings") or []),
        _holdings(model.get("holdings") or []),
        _ideas(model.get("ideas") or []),
        _footer(model),
    ])
    return f"""<!doctype html>
<html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light only">
<title>Portfolio report</title></head>
<body style="margin:0;padding:0;background:#EEF0F3;font-family:{FONT}">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0"
 style="background:#EEF0F3"><tr><td align="center" style="padding:12px 8px">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0"
 style="max-width:600px;background:#ffffff;border-radius:12px;overflow:hidden">
<tr><td style="padding:18px 20px 0">
<div style="font-size:12px;color:{MUTED}">Richie Rich · {_e(model.get('generated_at'))}</div>
<div style="font-size:22px;font-weight:800;color:{colour};margin-top:4px">{_e(text)}</div>
</td></tr>
{body}
</table></td></tr></table></body></html>"""


def plain_text(model: dict) -> str:
    """Fallback for mail apps that do not show HTML."""
    text, _ = verdict(model)
    lines = [f"Portfolio report - {model.get('generated_at', '')}", "", text, ""]
    for a in model.get("crossed") or []:
        lines.append(f"- {a['name']}: {a['label']}")
    n = len(model.get("proposals") or [])
    if n:
        lines.append(f"- {n} plan proposal{'s' if n != 1 else ''} waiting on "
                     "the app's My Plan tab")
    if _app():
        lines += ["", f"Open the app: {_app()}/"]
    lines += ["", "The full report is attached as a PDF.",
              "Information, not financial advice."]
    return "\n".join(lines)
