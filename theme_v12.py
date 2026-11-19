"""v1.2 look: calm, Apple-like. The device's own system font (San Francisco on
iPhone and Mac, Segoe UI Variable on Windows), a soft grey canvas, white cards
with gentle shadows, hairline dividers, one blue accent, and muted status
colours used as small dots and tints rather than loud blocks.

Injected only when the v1.2 layout is chosen, so v1.1 is unchanged (A/B).
"""

# single quotes inside, so the stacks can sit in HTML style="..." attributes
FONT = ("-apple-system, BlinkMacSystemFont, 'SF Pro Text', 'SF Pro Display', "
        "'Segoe UI Variable Text', 'Segoe UI', system-ui, 'Helvetica Neue', "
        "Arial, sans-serif")
MONO = "ui-monospace, 'SF Mono', 'Cascadia Mono', Menlo, Consolas, monospace"

INK = "#1D1D1F"        # primary text
SECOND = "#6E6E73"     # secondary text
HAIR = "#E5E5EA"       # dividers
CANVAS = "#F5F5F7"     # wells: tiles, tickets, sidebar
PAGE = "#FFFFFF"       # page background
CARD = "#FFFFFF"
BLUE = "#0071E3"       # the one accent
RED = "#E5484D"        # status dots and tints, never big blocks
AMBER = "#D9822B"
GREEN = "#30A46C"      # gains only

# status: (label, dot colour, tint background, text colour)
STATUS = {
    "protect": ("Protect", RED, "#FDF0F0", "#B4232A"),
    "check": ("Check", AMBER, "#FDF5EB", "#9A5A10"),
    "ready": ("Ready", BLUE, "#EEF5FF", "#0058B0"),
}

CSS = f"""
<style>
html, body, .stApp {{background: {PAGE} !important;}}
html, body {{font-family: {FONT}; -webkit-font-smoothing: antialiased;}}
p, li, label, input, textarea, td, th, h1, h2, h3, h4, h5, h6,
[data-testid="stMarkdownContainer"], [data-testid="stMetricValue"],
[data-testid="stMetricLabel"], .stButton button {{
  font-family: {FONT} !important; color: {INK};
}}
h1 {{font-size: 1.9rem !important; font-weight: 700 !important; letter-spacing: -0.025em !important;}}
h2 {{font-size: 1.45rem !important; font-weight: 600 !important; letter-spacing: -0.02em !important;}}
h3 {{font-size: 1.25rem !important; font-weight: 600 !important; letter-spacing: -0.015em !important;}}
h4 {{font-size: 1.02rem !important; font-weight: 600 !important; letter-spacing: -0.01em !important;}}
p, li {{font-size: 0.95rem; line-height: 1.55; font-weight: 400;}}
strong, b {{font-weight: 600;}}
[data-testid="stCaptionContainer"] p {{font-size: 0.8rem; color: {SECOND} !important;}}
a {{color: {BLUE} !important; text-decoration: none !important;}}

.block-container {{padding-top: 3.2rem; max-width: 980px;}}

/* navigation: a segmented control */
div[role="radiogroup"] {{background: #E9E9EE; border-radius: 10px; padding: 3px;
  gap: 2px !important; display: inline-flex !important; flex-wrap: wrap;}}
div[role="radiogroup"] > label {{background: transparent !important; border: 0 !important;
  border-radius: 8px !important; padding: 5px 14px !important; box-shadow: none !important;}}
div[role="radiogroup"] > label p {{font-size: 0.86rem !important; font-weight: 500 !important;
  color: {INK} !important;}}
div[role="radiogroup"] > label:has(input:checked) {{background: {CARD} !important;
  box-shadow: 0 1px 3px rgba(0,0,0,.10), 0 1px 1px rgba(0,0,0,.04) !important;}}
div[role="radiogroup"] > label:has(input:checked) p {{font-weight: 600 !important;}}
div[role="radiogroup"] > label > div:first-child {{display: none !important;}}

/* cards: hairline, generous radius (only bordered containers have a border) */
div[data-testid="stVerticalBlockBorderWrapper"] {{border-color: {HAIR} !important;
  border-radius: 18px !important;}}
details[data-testid="stExpander"] {{background: {PAGE}; border: 1px solid {HAIR} !important;
  border-radius: 14px !important; box-shadow: none !important;}}
details[data-testid="stExpander"] summary p {{font-size: 0.88rem !important; color: {SECOND} !important;}}

/* buttons: quiet pills, blue text */
.stButton > button, [data-testid="stPopover"] button {{
  background: #F2F2F7 !important; color: {BLUE} !important; border: 0 !important;
  border-radius: 999px !important; font-weight: 500 !important; font-size: 0.88rem !important;
  box-shadow: none !important;}}
.stButton > button:hover, [data-testid="stPopover"] button:hover {{background: #E8E8ED !important;}}
.stButton > button p, [data-testid="stPopover"] button p {{color: {BLUE} !important;}}

/* order tickets: soft grey well, monospaced numbers */
[data-testid="stCode"] pre, .stCode pre {{background: {CANVAS} !important;
  border: 0 !important; border-radius: 12px !important;}}
[data-testid="stCode"] code, .stCode code {{font-family: {MONO} !important;
  font-size: 0.85rem !important; color: {INK} !important; line-height: 1.6 !important;}}

div[data-testid="stAlert"] {{border-radius: 12px; border: 0;}}
section[data-testid="stSidebar"] {{background: {CANVAS} !important; border-right: 1px solid {HAIR};}}
hr {{border-color: {HAIR} !important;}}
</style>
"""


def chip(group: str) -> str:
    label, dot, tint, text = STATUS[group]
    return ('<span style="display:inline-flex;align-items:center;gap:6px;'
            f'font-size:12px;font-weight:500;color:{text};background:{tint};'
            'border-radius:999px;padding:2px 10px 2px 8px;">'
            '<span style="width:7px;height:7px;border-radius:50%;'
            f'background:{dot};display:inline-block"></span>{label}</span>')


def tile(label: str, value: str, sub: str, alert: bool = False) -> str:
    colour = RED if alert else INK
    return (f'<div style="background:{CANVAS};border-radius:16px;padding:14px 16px;'
            f'font-family:{FONT}">'
            f'<div style="font-size:12px;color:{SECOND};font-weight:500">{label}</div>'
            f'<div style="font-size:24px;font-weight:600;letter-spacing:-0.02em;'
            f'color:{colour};font-variant-numeric:tabular-nums;margin-top:2px">{value}</div>'
            f'<div style="font-size:12px;color:{SECOND};margin-top:2px">{sub}</div></div>')
