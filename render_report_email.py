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


# ------------------------------------------------------------------ v1.2
# Calm, Apple-like styling (theme_v12): system font, soft canvas, white cards,
# hairlines, one blue accent, muted status dots. v1.1 above is unchanged.

import theme_v12 as _t

_GROUP_STYLE = {g: v for g, v in _t.STATUS.items()}


def _chip12(group: str) -> str:
    label, dot, tint, text = _t.STATUS[group]
    return (f'<span style="display:inline-block;font-size:12px;font-weight:500;'
            f'color:{text};background:{tint};border-radius:999px;padding:2px 10px;'
            f'white-space:nowrap">&#9679;&nbsp;{label}</span>')


def _sec12(title: str, inner: str, note: str = "") -> str:
    n = (f'<div style="font-size:13px;color:{_t.SECOND};margin:2px 0 10px">'
         f'{_e(note)}</div>') if note else ""
    return (f'<tr><td style="padding:22px 22px 0">'
            f'<div style="font-size:17px;font-weight:600;letter-spacing:-0.01em;'
            f'color:{_t.INK};margin-bottom:4px">{_e(title)}</div>{n}{inner}</td></tr>')


def _row12(left: str, right: str = "", sub: str = "") -> str:
    s_ = (f'<div style="font-size:13px;color:{_t.SECOND};margin-top:3px;'
          f'line-height:1.45">{sub}</div>' if sub else "")
    return (f'<tr><td style="padding:12px 0;border-bottom:1px solid {_t.HAIR};'
            f'font-size:15px;color:{_t.INK};vertical-align:top">{left}{s_}</td>'
            f'<td style="padding:12px 0 12px 8px;border-bottom:1px solid {_t.HAIR};'
            f'text-align:right;vertical-align:top;white-space:nowrap">{right}</td></tr>')


def _ticket_html(t: dict, name: str) -> str:
    import actions
    txt = _e(actions.ticket_text(t, name)).replace("\n", "<br>")
    return (f'<div style="font-family:{_t.MONO};font-size:13px;line-height:1.6;'
            f'background:{_t.CANVAS};border-radius:12px;padding:10px 12px;'
            f'margin-top:8px;color:{_t.INK}">{txt}</div>')


def _action_rows(acts: list) -> str:
    rows = []
    for a in acts:
        body = _e(a["detail"])
        if a.get("blocked"):
            body += (f'<div style="color:{_t.AMBER};margin-top:4px">Not now: '
                     f'{_e(a["blocked"])}.</div>')
        elif a.get("ticket"):
            body += _ticket_html(a["ticket"], a["name"])
        title = (stock_link(a.get("symbol"), a["name"]) if a.get("symbol")
                 else _e(a["name"]))
        rows.append(_row12(f"<span style='font-weight:600'>{_e(a['title'])}</span>"
                           f" · {title}", _chip12(a["group"]), body))
    return _rows(rows)


def _tiles_v12(model: dict, metrics: dict, cfg: dict) -> str:
    snap = model.get("snapshot") or {}

    def tile(label, value, sub="", colour=_t.INK):
        return (f'<td width="50%" style="padding:5px;vertical-align:top">'
                f'<div style="background:{_t.CANVAS};border-radius:14px;padding:12px 14px">'
                f'<div style="font-size:12px;color:{_t.SECOND}">{_e(label)}</div>'
                f'<div style="font-size:20px;font-weight:600;letter-spacing:-0.02em;'
                f'color:{colour}">{value}</div>'
                f'<div style="font-size:12px;color:{_t.SECOND}">{sub}</div></div></td>')
    orisk, cov, band = (metrics.get("open_risk_pct"),
                        metrics.get("stop_coverage_pct"), metrics.get("cash"))
    dd = model.get("drawdown_pct")
    return ('<table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr>'
            + tile("Account value", _money(snap.get("account_value")),
                   f"today {_money(snap.get('day_gbp'), True)}")
            + tile("Drawdown from peak", f"{dd:+.1f}%" if isinstance(dd, (int, float))
                   else "-", f"review at {cfg['drawdown_review_pct']:g}%")
            + '</tr><tr>'
            + tile("Open risk", f"{orisk:.1f}%" if orisk is not None else "-",
                   f"cap {cfg['max_open_risk_pct']:g}%",
                   _t.RED if orisk and orisk >= cfg["max_open_risk_pct"] else _t.INK)
            + tile("Stop orders resting", f"{cov:.0f}%" if cov is not None
                   else "unknown", "of single-stock value")
            + '</tr><tr>'
            + tile("Cash", f"{band['pct']:.0f}%" if band else "-",
                   f"band {band['low']:g}-{band['high']:g}% · {band['status']}"
                   if band else "")
            + tile("Positions", str(metrics.get("positions", "-")),
                   f"maximum {metrics.get('max_positions', '-')}")
            + '</tr></table>')


def verdict_v12(res: dict) -> tuple[str, str]:
    c = res["metrics"]["counts"]
    if c["protect"]:
        return (f"{c['protect']} to protect"
                + (f", {c['check']} to check" if c["check"] else ""), _t.INK)
    if c["check"] or c["ready"]:
        parts = [f"{c['check']} to check" if c["check"] else "",
                 f"{c['ready']} ready" if c["ready"] else ""]
        return ", ".join(p for p in parts if p).capitalize(), _t.INK
    return "Nothing needs you today", _t.INK


def render_v12(model: dict, res: dict, today: dt.date | None = None) -> str:
    """Protect first, then at most three tickets, coming up, snapshot."""
    text, colour = verdict_v12(res)
    acts, cfg = res["actions"], res["settings"]
    by = {g: [a for a in acts if a["group"] == g] for g in ("protect", "check", "ready")}
    secs = []
    if by["protect"]:
        btn = (f'<div style="padding:12px 0 0">'
               + _button("Open Today in the app", f"{_app()}/?page=today&v=1.2", _t.BLUE)
               + "</div>") if _app() else ""
        secs.append(_sec12("Protect", _action_rows(by["protect"]) + btn,
                             "Do these first. Each has the order to place in "
                             "Trading 212."))
    if by["ready"]:
        secs.append(_sec12("Ready tickets", _action_rows(by["ready"]),
                             "Sized so a stop-out loses about "
                             f"{cfg['risk_per_trade_pct']:g}% of the account. "
                             "Place the stop the same day."))
    if by["check"]:
        secs.append(_sec12("Check", _action_rows(by["check"])))
    up = _upcoming(model, today)
    secs.append(up.replace(f"border-bottom:2px solid {MINT}", "border:0")
                .replace("font-size:15px;font-weight:700", "font-size:17px;font-weight:600"))
    secs.append(_sec12("Snapshot", _tiles_v12(model, res["metrics"], cfg)))
    hl = res.get("health") or {}
    if hl.get("issues"):
        secs.append(_sec12(f"Plan health {hl['score']}%",
                             _rows([_row12(_e(i)) for i in hl["issues"][:6]])))
    n_ideas = len(model.get("ideas") or [])
    ideas = (f'<div style="font-size:13px;color:{_t.SECOND}">{n_ideas} screened '
             "ideas are in the attached PDF and the weekly scan. They are "
             "research, not tickets.</div>") if n_ideas else ""
    footer = (f'<tr><td style="padding:20px">{ideas}'
              f'<div style="font-size:12px;color:{_t.SECOND};line-height:1.5;margin-top:8px">'
              "Information, not financial advice. Prices can lag about 15 "
              "minutes; levels are in each stock's own currency (pence for "
              "London listings). Every trade is your own decision, made in "
              "Trading 212.</div></td></tr>")
    return f"""<!doctype html>
<html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light only">
<title>Portfolio report</title></head>
<body style="margin:0;padding:0;background:{_t.CANVAS};font-family:{_t.FONT};-webkit-font-smoothing:antialiased">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0"
 style="background:{_t.CANVAS}"><tr><td align="center" style="padding:16px 10px">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0"
 style="max-width:600px;background:#ffffff;border-radius:20px;overflow:hidden">
<tr><td style="padding:24px 22px 0">
<div style="font-size:12px;color:{_t.SECOND};letter-spacing:.02em">RICHIE RICH · {_e(model.get('generated_at'))}</div>
<div style="font-size:26px;font-weight:700;letter-spacing:-0.025em;color:{colour};margin-top:6px">{_e(text)}</div>
</td></tr>
{"".join(secs)}
{footer}
</table></td></tr></table></body></html>"""


def plain_text_v12(model: dict, res: dict) -> str:
    import actions
    text, _ = verdict_v12(res)
    lines = [f"Portfolio report v1.2 - {model.get('generated_at', '')}", "", text, ""]
    for a in res["actions"]:
        lines.append(f"[{a['group'].upper()}] {a['name']}: {a['title']}")
        if a.get("ticket") and not a.get("blocked"):
            lines += ["  " + ln for ln in
                      actions.ticket_text(a["ticket"], a["name"]).splitlines()]
    lines += ["", "Information, not financial advice."]
    return "\n".join(lines)
