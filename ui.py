"""Visual components for the CargoClaim console. Each function returns an HTML string for st.markdown(unsafe_allow_html=True).
Keep HTML on single lines: Markdown treats indented lines as code blocks."""
from datetime import date
from html import escape as e

CSS = """
<style>
:root{--bg:#F3F4F6;--panel:#FFFFFF;--line:#E2E5EA;--text:#18212B;--muted:#5E6977;--brand:#1C4E80;--brandsoft:#E8EFF7;
--ok:#1D7A4F;--okbg:#E6F4EC;--warn:#94590A;--warnbg:#FDF1DC;--bad:#B42318;--badbg:#FDE8E6;--idle:#5E6977;--idlebg:#EEF0F3;
--mono:'IBM Plex Mono',ui-monospace,monospace}
[data-testid="stHeader"]{display:none}
[data-testid="stMainBlockContainer"]{padding-top:1rem;padding-bottom:3rem;max-width:1240px}
[data-testid="stSidebarCollapsedControl"],[data-testid="stHeaderActionElements"]{display:none}
h1,h2,h3{letter-spacing:-.01em}
[data-testid="stVerticalBlockBorderWrapper"]{background:var(--panel)}
[data-baseweb="tab-list"]{gap:4px;border-bottom:1px solid var(--line)}
[data-baseweb="tab"]{padding:8px 12px!important}
[data-baseweb="tab"] p{font-size:.9rem!important;font-weight:500}
[data-testid="stExpander"] details{background:var(--panel)}
.small{font-size:.82rem;color:var(--muted)}
/* app bar */
.appbar{display:flex;align-items:center;gap:12px;height:44px}
.logo{width:30px;height:30px;border-radius:7px;background:var(--brand);display:grid;place-items:center}
.appbar .name{font-weight:650;font-size:1.05rem}
.appbar .sep{width:1px;height:20px;background:var(--line)}
.appbar .sec{color:var(--muted);font-size:.92rem}
.rule{height:1px;background:var(--line);margin:6px 0 22px}
/* page heading */
.ph h2{font-size:1.55rem;margin:0;padding:0;font-weight:650}
.ph p{color:var(--muted);margin:4px 0 0;font-size:.93rem}
/* pills */
.pill{display:inline-flex;align-items:center;gap:6px;font-size:.78rem;font-weight:600;padding:3px 10px;border-radius:999px;color:var(--c);background:var(--cb);white-space:nowrap}
.pill:before{content:"";width:6px;height:6px;border-radius:50%;background:var(--c)}
.id{font-family:var(--mono);font-size:.88rem}
/* queue */
.qh{font-size:.76rem;font-weight:600;color:var(--muted);text-transform:none;padding:2px 0}
.qc{font-size:.92rem;line-height:1.35;padding-top:6px}.qc .sub{color:var(--muted);font-size:.82rem}
.bar{height:6px;border-radius:3px;background:var(--idlebg);overflow:hidden;width:110px;margin-top:6px}.bar i{display:block;height:100%;background:var(--c)}
/* claim header */
.head{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:18px 22px;margin-bottom:14px}
.head .top{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
.head .top .t{font-size:1.45rem;font-weight:650}
.meta{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:14px;margin-top:16px;padding-top:14px;border-top:1px solid var(--line)}
.meta div span{display:block;font-size:.76rem;color:var(--muted);margin-bottom:3px}.meta div b{font-weight:550;font-size:.93rem}
/* alert */
.alert{display:flex;gap:12px;align-items:flex-start;border-radius:10px;padding:13px 16px;background:var(--cb);color:var(--text);margin-bottom:16px;font-size:.93rem;line-height:1.5}
.alert .ic{width:22px;height:22px;flex:none;border-radius:50%;background:var(--c);color:#fff;display:grid;place-items:center;font-size:.78rem;font-weight:700;margin-top:1px}
/* side panel */
.panel{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:14px 16px;margin-bottom:14px}
.panel h4{font-size:.9rem;font-weight:650;margin:0 0 8px;padding:0}
.drow{display:flex;align-items:center;gap:10px;padding:8px 0;border-top:1px solid var(--line)}.drow:first-of-type{border-top:0}
.drow .ic{width:24px;height:24px;flex:none;border-radius:6px;display:grid;place-items:center;font-size:.75rem;font-weight:700;color:var(--c);background:var(--cb)}
.drow .nm{font-size:.9rem;font-weight:500;line-height:1.25}.drow .sub{font-size:.8rem;color:var(--muted)}
.drow.miss .nm{color:var(--muted)}
.mem{font-size:.88rem;line-height:1.45}.mem b{font-weight:600}
/* requests */
.req{display:grid;grid-template-columns:28px 1fr;gap:12px;padding:14px 0;border-top:1px solid var(--line)}.req:first-child{border-top:0;padding-top:4px}
.req .n{width:26px;height:26px;border-radius:50%;background:var(--brandsoft);color:var(--brand);display:grid;place-items:center;font-weight:650;font-size:.82rem}
.req .tx{font-weight:550;line-height:1.45}.req .why{color:var(--muted);font-size:.85rem;line-height:1.5;margin-top:4px}
.tag{font-size:.72rem;font-weight:600;color:var(--warn);background:var(--warnbg);padding:2px 8px;border-radius:999px;margin-left:8px;white-space:nowrap}
/* checklist */
.ck{display:grid;grid-template-columns:24px 200px 1fr;gap:12px;padding:12px 0;border-top:1px solid var(--line);align-items:start}.ck:first-child{border-top:0}
.ck .ic{width:22px;height:22px;border-radius:6px;display:grid;place-items:center;font-size:.72rem;font-weight:700;color:var(--c);background:var(--cb)}
.ck .nm{font-weight:550;font-size:.92rem}.ck .nm div{font-weight:400;color:var(--muted);font-size:.8rem;margin-top:2px}
.ck .rq{font-size:.9rem;color:#3A4552;line-height:1.5}.ck .nt{font-size:.85rem;color:var(--warn);margin-top:4px}
/* cartons */
.eq{font-size:1rem;margin:2px 0 12px}.eq b{font-weight:650}
.grid{display:flex;flex-wrap:wrap;gap:3px;max-width:720px;margin:4px 0 10px}.grid i{width:14px;height:14px;border-radius:3px;display:block}
.g-good{background:#3F8F6B}.g-dmg{background:#D98A1E}.g-lost{border:1.5px dashed var(--bad)}
.legend{display:flex;gap:18px;flex-wrap:wrap;font-size:.84rem;color:var(--muted);margin-bottom:14px}.legend i{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:6px}
.finding{border:1px solid var(--line);border-radius:8px;padding:12px 14px;margin:8px 0;font-size:.92rem;line-height:1.5;background:var(--panel)}
.finding .why{color:var(--muted);font-size:.84rem;margin-top:4px}
/* timeline */
.tl{position:relative;margin:6px 0 0 6px}
.ev{display:grid;grid-template-columns:96px 18px 1fr;gap:12px;padding-bottom:16px;position:relative}
.ev:before{content:"";position:absolute;left:104px;top:16px;bottom:-2px;border-left:2px solid var(--line)}.ev:last-child:before{display:none}
.ev .d{font-size:.84rem;color:var(--muted);padding-top:1px}
.ev .dot{width:12px;height:12px;border-radius:50%;background:var(--brand);margin-top:4px;position:relative;z-index:1}
.ev.unc .dot{background:var(--panel);border:2px dashed var(--warn)}
.ev .what{font-weight:550;font-size:.92rem}.ev .src{font-size:.8rem;color:var(--muted);margin-top:2px}
/* summary */
.sum{display:grid;grid-template-columns:200px 1fr;margin:0}
.sum dt{font-size:.84rem;color:var(--muted);padding:10px 0;border-top:1px solid var(--line)}
.sum dd{margin:0;padding:10px 0;border-top:1px solid var(--line);font-size:.92rem;line-height:1.55}
.sum dt:first-of-type,.sum dd:first-of-type{border-top:0}
/* audit log */
.log{display:grid;grid-template-columns:30px 1fr;gap:10px;padding:10px 0;border-top:1px solid var(--line)}.log:first-child{border-top:0}
.log .n{font-size:.8rem;color:var(--muted);padding-top:2px}.log .th{font-weight:550;font-size:.92rem}
.log .tool{font-family:var(--mono);font-size:.78rem;color:var(--brand);margin:3px 0}.log .ob{font-size:.86rem;color:#3A4552}
@media (max-width:820px){.meta{grid-template-columns:1fr 1fr}.ck{grid-template-columns:24px 1fr}.ck .rq{grid-column:2}.sum{grid-template-columns:1fr}}
</style>
"""

TONES = {"ok": ("var(--ok)", "var(--okbg)"), "warn": ("var(--warn)", "var(--warnbg)"),
         "bad": ("var(--bad)", "var(--badbg)"), "idle": ("var(--idle)", "var(--idlebg)"), "brand": ("var(--brand)", "var(--brandsoft)")}
def _v(tone): c, cb = TONES[tone]; return f"--c:{c};--cb:{cb}"

LOGO = ('<div class="logo"><svg width="18" height="18" viewBox="0 0 18 18" fill="none"><rect x="1" y="4" width="16" height="10" rx="1.5" stroke="#fff" stroke-width="1.5"/>'
        '<path d="M5 6.5v5M9 6.5v5M13 6.5v5" stroke="#fff" stroke-width="1.3"/></svg></div>')

def nice_date(iso):
    try: return date.fromisoformat(str(iso)[:10]).strftime("%-d %b %Y")
    except Exception: return str(iso or "")

def appbar(section):
    return f'<div class="appbar">{LOGO}<span class="name">CargoClaim</span><span class="sep"></span><span class="sec">{e(section)}</span></div>'

RULE = '<div class="rule"></div>'

def page_heading(title, sub):
    return f'<div class="ph"><h2>{e(title)}</h2><p>{e(sub)}</p></div>'

def pill(tone, text): return f'<span class="pill" style="{_v(tone)}">{e(text)}</span>'

def qh(text): return f'<div class="qh">{e(text)}</div>'

def qcell(main, sub="", mono=False):
    m = f'<span class="id">{e(main)}</span>' if mono else e(main)
    return f'<div class="qc">{m}' + (f'<div class="sub">{e(sub)}</div>' if sub else "") + "</div>"

def qdocs(have, need, tone):
    pct = 0 if not need else int(100 * have / need)
    return f'<div class="qc">{have} of {need}<div class="bar" style="{_v(tone)}"><i style="width:{pct}%"></i></div></div>'

def qstatus(tone, text): return f'<div class="qc">{pill(tone, text)}</div>'

def claim_header(shipment, tone, status, meta):
    cells = "".join(f"<div><span>{e(k)}</span><b>{e(str(v))}</b></div>" for k, v in meta)
    return (f'<div class="head"><div class="top"><span class="t">Shipment <span class="id" style="font-size:1.35rem">{e(shipment or "—")}</span></span>'
            f'{pill(tone, status)}</div><div class="meta">{cells}</div></div>')

def alert(tone, html_text):
    icon = {"ok": "✓", "warn": "!", "bad": "!", "idle": "i", "brand": "i"}[tone]
    return f'<div class="alert" style="{_v(tone)}"><div class="ic">{icon}</div><div>{html_text}</div></div>'

def doc_panel(title, rows):
    body = ""
    for tone, icon, name, sub, missing in rows:
        body += (f'<div class="drow{" miss" if missing else ""}" style="{_v(tone)}"><div class="ic">{icon}</div>'
                 f'<div><div class="nm">{e(name)}</div><div class="sub">{e(sub)}</div></div></div>')
    return f'<div class="panel"><h4>{e(title)}</h4>{body}</div>'

def mem_panel(shipper, items):
    body = (f'<div class="mem"><b>{e(shipper)}</b> has often forgotten the {e(items)}. These are asked for first.</div>' if items
            else f'<div class="mem small">No history saved for {e(shipper or "this shipper")} yet.</div>')
    return f'<div class="panel"><h4>Shipper history</h4>{body}</div>'

def requests(questions):
    out = ""
    for i, q in enumerate(questions, 1):
        tag = '<span class="tag">Often forgotten</span>' if q.get("recurring") else ""
        why = f'<div class="why">Why: {e(q["basis"]["text"])}</div>' if q.get("basis") else ""
        out += f'<div class="req"><div class="n">{i}</div><div><div class="tx">{e(q["question"])}{tag}</div>{why}</div></div>'
    return out

def check_row(status, name, source, requirement, note):
    tone, icon = {"present": ("ok", "✓"), "missing": ("bad", "✕"), "incomplete": ("warn", "!")}[status]
    sub = {"present": f"Received · {source}", "missing": "Missing", "incomplete": f"Incomplete · {source}"}[status]
    nt = f'<div class="nt">{e(note)}.</div>' if note else ""
    return (f'<div class="ck" style="{_v(tone)}"><div class="ic">{icon}</div><div class="nm">{e(name)}<div>{e(sub)}</div></div>'
            f'<div><div class="rq">{e(requirement)}</div>{nt}</div></div>')

def cartons(r):
    cells = ["g-good"] * r["received_in_good_order"] + ["g-dmg"] * r["damaged"] + ["g-lost"] * r["lost"]
    grid = '<div class="grid">' + "".join(f'<i class="{c}"></i>' for c in cells[:400]) + "</div>"
    eq = (f'<div class="eq"><b>{r["shipped"]}</b> shipped = <b>{r["received_in_good_order"]}</b> in good condition + '
          f'<b>{r["damaged"]}</b> damaged + <b>{r["lost"]}</b> never arrived</div>')
    legend = ('<div class="legend"><span><i class="g-good"></i>Good condition</span><span><i class="g-dmg"></i>Damaged</span>'
              '<span><i class="g-lost"></i>Never arrived</span></div>')
    return eq + grid + legend

def finding(text, why=None, tone="idle"):
    w = f'<div class="why">Why it matters: {e(why)}</div>' if why else ""
    return f'<div class="finding" style="border-left:3px solid {TONES[tone][0]}">{e(text)}{w}</div>'

def timeline(events):
    rows = ""
    for ev in events:
        unc = ev["status"] != "confirmed"
        rows += (f'<div class="ev{" unc" if unc else ""}"><div class="d">{e(nice_date(ev["date"]))}</div><div class="dot"></div>'
                 f'<div><div class="what">{e(ev["event"].split(" (")[0])}</div>'
                 f'<div class="src">{e(ev["source_document"])} · {"not confirmed, from an email" if unc else "confirmed"}</div></div></div>')
    return f'<div class="tl">{rows}</div>'

def summary(rows):
    return '<dl class="sum">' + "".join(f"<dt>{e(k)}</dt><dd>{v}</dd>" for k, v in rows) + "</dl>"

def audit(steps):
    return "".join(f'<div class="log"><div class="n">{i}</div><div><div class="th">{e(t["thought"])}</div>'
                   f'<div class="tool">{e(t["action"])}</div><div class="ob">{e(t["observation"])}</div></div></div>'
                   for i, t in enumerate(steps, 1))
