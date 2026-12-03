"""Public web page + machine-readable copies of the daily report.

Renders ONLY the portfolio/market sections of the report model: snapshot,
findings, considerations, ideas, breakdowns, holdings. It deliberately omits
anything identifying or sensitive - no name/email/address, no AI proposals,
no approval links or tokens - so the output is safe to publish on a public
GitHub Pages site. The model is produced by build_report.build_report_model.

Three outputs: render_html (a styled page for people and agents),
render_markdown (easiest for another agent to parse), and safe_subset (the
JSON the page is built from, already stripped to safe fields).
"""

# only these keys are ever published; everything else in the model is dropped
SAFE_KEYS = ("generated_at", "focus", "data_complete", "snapshot",
             "considerations", "ideas", "idea_tags", "findings",
             "breakdowns", "holdings")

_TAG_COLOR = {
    "Bargain": "#0E7C86", "Deep value": "#0F7B3F",
    "Quality compounder": "#3F3FA3", "Momentum": "#C2600A",
    "Dip in uptrend": "#1F6FEB", "Sharp fall": "#B3261E",
}


def safe_subset(model: dict) -> dict:
    return {k: model.get(k) for k in SAFE_KEYS}


# ---------- formatting helpers ----------
def _money(v):
    return f"£{v:,.0f}" if isinstance(v, (int, float)) else "-"


def _smoney(v):
    return f"£{v:+,.0f}" if isinstance(v, (int, float)) else "-"


def _pct(v, signed=True):
    if not isinstance(v, (int, float)):
        return "-"
    return f"{v:+.1f}%" if signed else f"{v:.1f}%"


def _pct_html(v):
    if not isinstance(v, (int, float)):
        return "-"
    return f"<span style='color:{'#0F7B3F' if v >= 0 else '#B3261E'}'>{v:+.1f}%</span>"


def _tags_html(tags):
    sep = " <span style='color:#C8CDD3'>&middot;</span> "
    return sep.join(f"<span style='color:{_TAG_COLOR.get(t, '#333')};"
                    f"font-weight:600'>{t}</span>" for t in (tags or []))


# ---------- HTML ----------
def render_html(model: dict) -> str:
    s = model.get("snapshot", {}) or {}
    th = "text-align:left;border-bottom:2px solid #00C389;padding:6px;font-size:12px;color:#5b636e"
    td = "padding:6px;border-bottom:1px solid #eef0f3;font-size:13px;vertical-align:top"
    h = [f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex">
<title>Portfolio report</title>
<style>body{{font-family:-apple-system,Segoe UI,Helvetica,Arial,sans-serif;
color:#1E2330;max-width:860px;margin:0 auto;padding:24px;background:#fff}}
h1{{font-size:22px;margin:0}}h2{{font-size:15px;margin:22px 0 6px}}
table{{width:100%;border-collapse:collapse}}.sub{{color:#6b7280;font-size:12px;margin:4px 0 14px}}
.m{{display:inline-block;border:1px dashed #cfd4da;border-radius:8px;padding:8px 12px;margin:0 8px 8px 0}}
.m b{{display:block;font-size:17px}}.m span{{font-size:10px;color:#9aa1ab;text-transform:uppercase}}
.f{{margin:4px 0}}.dot{{font-weight:700}}.cap{{color:#6b7280;font-size:12px}}</style></head><body>
<h1>Portfolio report</h1>
<div class="sub">{model.get('focus','')} &bull; {model.get('generated_at','')} &bull; information, not advice</div>"""]

    # snapshot
    h.append("<h2>Snapshot</h2><div>")
    for lbl, val in (("Account value", _money(s.get("account_value"))),
                     ("Holdings", _money(s.get("holdings_value"))),
                     ("Cash free", _money(s.get("cash_free"))
                      + (f" ({s['cash_pct']:.0f}%)" if isinstance(s.get("cash_pct"), (int, float)) else "")),
                     ("Today (est.)", _smoney(s.get("day_gbp")) + "  " + _pct(s.get("day_pct"))),
                     ("Total P/L", _smoney(s.get("pnl_gbp")) + "  " + _pct(s.get("pnl_pct")))):
        h.append(f"<div class='m'><span>{lbl}</span><b>{val}</b></div>")
    up, dn = s.get("top_up"), s.get("top_down")
    if up:
        h.append(f"<div class='m'><span>Best today</span><b>{up[0]} {_pct(up[1])}</b></div>")
    if dn:
        h.append(f"<div class='m'><span>Weakest today</span><b>{dn[0]} {_pct(dn[1])}</b></div>")
    h.append("</div>")

    # findings
    findings = model.get("findings", []) or []
    if findings:
        h.append("<h2>What stands out</h2>")
        col = {"high": "#B3261E", "medium": "#E08A00", "low": "#B59A00", "info": "#6b7280"}
        for f in findings:
            c = col.get(f["severity"], "#6b7280")
            h.append(f"<div class='f'><span class='dot' style='color:{c}'>&#9679;</span> "
                     f"<b>{f['headline']}</b><br><span class='cap'>{f['detail']}</span></div>")

    # considerations
    cons = model.get("considerations", {}) or {}
    if cons.get("sell") or cons.get("buy"):
        h.append("<h2>Considerations to evaluate (your call)</h2>"
                 "<table><tr><th style='" + th + "'>Action</th><th style='" + th
                 + "'>Name</th><th style='" + th + "'>Signal</th><th style='" + th + "'>Detail</th></tr>")
        for side, colour, items in (("Trim / exit", "#B3261E", cons.get("sell", [])),
                                    ("Buy / add", "#0F7B3F", cons.get("buy", []))):
            for it in items:
                h.append(f"<tr><td style='{td};color:{colour};font-weight:600'>{side}</td>"
                         f"<td style='{td}'>{it['subject']}</td><td style='{td}'>{it['status']}</td>"
                         f"<td style='{td};color:#6b7280'>{it.get('detail','')}</td></tr>")
        h.append("</table>")

    # ideas
    ideas = model.get("ideas", []) or []
    if ideas:
        h.append("<h2>Ideas to evaluate (screened candidates)</h2>"
                 "<table><tr><th style='" + th + "'>Name</th><th style='" + th
                 + ";text-align:right'>Price</th><th style='" + th + ";text-align:right'>Consensus</th>"
                 "<th style='" + th + ";text-align:right'>Upside</th><th style='" + th
                 + "'>Tags</th><th style='" + th + "'>Why</th></tr>")
        for it in ideas:
            dot = "<span style='color:#0F7B3F'>&#9679;</span> " if it.get("held") else ""
            price = f"{it['price']:,.2f}" if isinstance(it.get("price"), (int, float)) else "-"
            tgt = f"{it['target']:,.2f}" if isinstance(it.get("target"), (int, float)) else "-"
            h.append(f"<tr><td style='{td};font-weight:600'>{dot}{it['name']}</td>"
                     f"<td style='{td};text-align:right'>{price}</td>"
                     f"<td style='{td};text-align:right'>{tgt}</td>"
                     f"<td style='{td};text-align:right'>{_pct_html(it.get('upside'))}</td>"
                     f"<td style='{td}'>{_tags_html(it.get('tags'))}</td>"
                     f"<td style='{td};color:#6b7280'>{it.get('why','')}</td></tr>")
        h.append("</table>")
        tags = model.get("idea_tags") or []
        if tags:
            h.append("<div class='cap' style='margin-top:6px'>&#9679; already held &bull; "
                     + " &bull; ".join(f"<b style='color:{_TAG_COLOR.get(t,'#333')}'>{t}</b>: {txt}"
                                       for t, txt in tags) + "</div>")

    # breakdowns
    bd = model.get("breakdowns", {}) or {}
    for title, rows in (("By sector", bd.get("sector")), ("By country", bd.get("country"))):
        if rows:
            h.append(f"<h2>{title} (% of account)</h2><table>")
            for n, w in rows:
                h.append(f"<tr><td style='{td}'>{n}</td><td style='{td};text-align:right;width:120px'>{w:.1f}%</td></tr>")
            h.append("</table>")

    # holdings
    hold = model.get("holdings", []) or []
    if hold:
        h.append("<h2>Holdings</h2><table><tr><th style='" + th + "'>Company</th><th style='"
                 + th + ";text-align:right'>Weight</th><th style='" + th + ";text-align:right'>Worth</th>"
                 "<th style='" + th + ";text-align:right'>P/L</th><th style='" + th
                 + ";text-align:right'>Off high</th></tr>")
        for r in hold:
            h.append(f"<tr><td style='{td}'>{r['Name']}</td>"
                     f"<td style='{td};text-align:right'>{_pct(r.get('Weight %'), signed=False)}</td>"
                     f"<td style='{td};text-align:right'>{_money(r.get('Worth now'))}</td>"
                     f"<td style='{td};text-align:right'>{_pct_html(r.get('Gain/Loss %'))}</td>"
                     f"<td style='{td};text-align:right'>{_pct_html(r.get('Off 52w high %'))}</td></tr>")
        h.append("</table>")

    h.append("<p class='cap' style='margin-top:20px'>Information, not financial advice. "
             "Prices from Yahoo Finance can lag ~15 minutes. Levels are in each stock's own "
             "currency. Every trade is decided manually in Trading 212.</p></body></html>")
    return "".join(h)


# ---------- Markdown (agent-friendly) ----------
def render_markdown(model: dict) -> str:
    s = model.get("snapshot", {}) or {}
    out = [f"# Portfolio report", f"_{model.get('focus','')} - {model.get('generated_at','')} - "
           "information, not advice_", "", "## Snapshot",
           f"- Account value: {_money(s.get('account_value'))}",
           f"- Holdings: {_money(s.get('holdings_value'))}",
           f"- Cash free: {_money(s.get('cash_free'))}"
           + (f" ({s['cash_pct']:.0f}%)" if isinstance(s.get('cash_pct'), (int, float)) else ""),
           f"- Today (est.): {_smoney(s.get('day_gbp'))} {_pct(s.get('day_pct'))}",
           f"- Total P/L: {_smoney(s.get('pnl_gbp'))} {_pct(s.get('pnl_pct'))}"]

    findings = model.get("findings", []) or []
    if findings:
        out += ["", "## What stands out"]
        out += [f"- **{f['headline']}** - {f['detail']}" for f in findings]

    cons = model.get("considerations", {}) or {}
    if cons.get("sell") or cons.get("buy"):
        out += ["", "## Considerations to evaluate (your call)"]
        for side, items in (("Trim / exit", cons.get("sell", [])),
                            ("Buy / add", cons.get("buy", []))):
            for it in items:
                out.append(f"- [{side}] **{it['subject']}** - {it['status']}: {it.get('detail','')}")

    ideas = model.get("ideas", []) or []
    if ideas:
        out += ["", "## Ideas to evaluate (screened candidates)",
                "| Name | Price | Consensus | Upside | Tags | Why |",
                "|---|---|---|---|---|---|"]
        for it in ideas:
            held = " (held)" if it.get("held") else ""
            price = f"{it['price']:,.2f}" if isinstance(it.get("price"), (int, float)) else "-"
            tgt = f"{it['target']:,.2f}" if isinstance(it.get("target"), (int, float)) else "-"
            up = _pct(it.get("upside"))
            tags = ", ".join(it.get("tags") or [])
            out.append(f"| {it['name']}{held} | {price} | {tgt} | {up} | {tags} | {it.get('why','')} |")

    bd = model.get("breakdowns", {}) or {}
    for title, rows in (("By sector", bd.get("sector")), ("By country", bd.get("country"))):
        if rows:
            out += ["", f"## {title} (% of account)"]
            out += [f"- {n}: {w:.1f}%" for n, w in rows]

    hold = model.get("holdings", []) or []
    if hold:
        out += ["", "## Holdings", "| Company | Weight | Worth | P/L | Off high |",
                "|---|---|---|---|---|"]
        for r in hold:
            out.append(f"| {r['Name']} | {_pct(r.get('Weight %'), signed=False)} | "
                       f"{_money(r.get('Worth now'))} | {_pct(r.get('Gain/Loss %'))} | "
                       f"{_pct(r.get('Off 52w high %'))} |")

    out += ["", "_Information, not financial advice. Prices can lag ~15 minutes._"]
    return "\n".join(out)
