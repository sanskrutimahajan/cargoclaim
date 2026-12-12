"""Visual components for the CargoClaim console. Each function returns an HTML string for st.markdown(unsafe_allow_html=True).
Keep HTML on single lines: Markdown treats indented lines as code blocks."""
from datetime import date
from html import escape as e

CSS = """
<style>
:root{--bg:#F6F7F8;--panel:#FFFFFF;--line:#D9DEE3;--line2:#EEF1F4;--text:#1D2330;--muted:#5F6B78;--ink:#16202B;--teal:#2BB3A3;
--brand:#16202B;--brandsoft:#E6EEF5;--urgent:#C2410C;
--ok:#2F855A;--okbg:#E8F3EC;--warn:#A1620A;--warnbg:#FBF1DE;--bad:#9B2C2C;--badbg:#FBE9E9;--idle:#5F6B78;--idlebg:#EEF1F4;
--mono:'IBM Plex Mono',ui-monospace,monospace}
[data-testid="stHeader"]{display:none}
[data-testid="stMainBlockContainer"]{padding-top:1rem;padding-bottom:3rem;max-width:1280px}
/* navigation rail */
.rail{position:fixed;left:0;top:0;bottom:0;width:56px;background:var(--ink);z-index:999990;display:flex;flex-direction:column;align-items:center;padding:14px 0;gap:20px}
.rail .mk{width:30px;height:30px;border-radius:6px;background:var(--teal);color:#0E2A27;font:600 12px var(--mono);display:grid;place-items:center}
.rail .it{width:36px;height:36px;border-radius:6px;display:grid;place-items:center;background:#24313F}
.rail .ver{margin-top:auto;font:500 10px var(--mono);color:#7F93A6}
.rail .ai{font:600 9px var(--mono);letter-spacing:.04em;padding:3px 5px;border-radius:3px;border:1px solid #3A4A5A;color:#7F93A6}
.rail .ai.on{border-color:var(--teal);color:var(--teal)}
.rm td.q{font-family:var(--mono);font-size:.84rem}
.rm td.id{white-space:nowrap;font-family:var(--mono);font-size:.84rem}
.rm td.why{color:var(--muted)}
.st-key-askfab{position:fixed!important;right:28px;bottom:28px;z-index:999995;width:auto!important}
.st-key-askfab button{width:60px!important;height:60px!important;min-height:60px;border-radius:50%!important;padding:0!important;
  background:var(--ink)!important;color:#fff!important;border:2px solid var(--teal)!important;box-shadow:0 6px 18px rgba(22,32,43,.28)}
.st-key-askfab button p{display:none}
.st-key-askfab button [data-testid="stIconMaterial"]{font-size:26px!important;color:var(--teal)!important;margin:0!important}
.st-key-askfab button svg,.st-key-askfab button [aria-hidden="true"]{display:none!important}
[data-testid="stPopoverBody"]:has(.chathead){width:420px!important;max-width:92vw;max-height:70vh}
.chathead{display:flex;align-items:center;gap:10px;margin-bottom:8px}
.chathead .dot{width:28px;height:28px;border-radius:50%;background:var(--ink);color:var(--teal);font:600 11px var(--mono);display:grid;place-items:center}
.chathead b{font-size:.95rem}.chathead span{display:block;font-size:.74rem;color:var(--muted)}
.chatempty{font-size:.85rem;color:var(--muted);padding:8px 0 10px}
.chatempty i{display:block;font-style:normal;color:var(--text,#1D2330);background:#F3F5F7;padding:5px 9px;margin-top:5px;border-radius:3px}
.cq{margin:8px 0 4px auto;max-width:85%;width:fit-content;background:var(--ink);color:#fff;padding:7px 11px;border-radius:10px 10px 2px 10px;font-size:.86rem}
.ca{max-width:92%;background:#F3FAF9;border-left:3px solid var(--teal);padding:8px 11px;font-size:.88rem;margin-bottom:6px}
.ca.warn{background:#FFF7EA;border-left-color:#B7791F}
.ca .as{font:500 .7rem var(--mono);color:var(--muted);margin-top:5px}
[data-testid="stMain"]{margin-left:56px}
@media (max-width:700px){.rail{display:none}[data-testid="stMain"]{margin-left:0}}
/* top bar */
.top h1{font-size:1.3rem!important;font-weight:600!important;margin:0!important;padding:0!important;color:var(--text)}
.top .sub{font-size:.8rem;color:var(--muted);margin-top:2px}.top .sub b{font-family:var(--mono);font-weight:500;color:var(--text)}
/* count strip */
.kpis{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;margin:4px 0 14px}
.kpi{background:var(--panel);border:1px solid var(--line);border-top:3px solid var(--c);padding:10px 14px}
.kpi span{display:block;font-size:.78rem;color:var(--muted)}.kpi b{font:600 1.55rem var(--mono);color:var(--text)}
@media (max-width:820px){.kpis{grid-template-columns:1fr 1fr}}
/* working rail buttons (st.container key="rail") */
.st-key-rail{position:fixed!important;left:0;top:60px;width:56px!important;z-index:999991;display:flex;flex-direction:column;align-items:center;gap:8px!important}
.st-key-rail [data-testid="stMarkdownContainer"]{display:none}
.st-key-rail [data-testid="stElementContainer"]{width:auto!important}
.st-key-rail button{width:38px!important;height:38px;min-height:38px;padding:0!important;border:0!important;background:transparent!important;color:#8FA3B5!important;display:grid;place-items:center}
.st-key-rail button:hover{background:#24313F!important;color:#fff!important}
.st-key-rail button[kind="primary"]{background:#24313F!important;color:#fff!important;box-shadow:inset 3px 0 0 var(--teal)}
.st-key-rail button span{margin:0!important}
@media (max-width:700px){.st-key-rail{position:static!important;flex-direction:row;width:auto!important;background:var(--ink);padding:6px}}
.newtag{font:600 .68rem var(--mono);color:#0E5E55;background:#DDF3F0;padding:1px 6px;margin-left:8px;vertical-align:1px}
.empty{padding:22px 4px;color:var(--muted);font-size:.9rem}
/* insurer rules */
.rm{width:100%;border-collapse:collapse;background:var(--panel);border:1px solid var(--line);font-size:.9rem}
.rm th{font-size:.78rem;font-weight:600;color:var(--muted);text-align:left;padding:10px 14px;border-bottom:1px solid var(--line);background:#FAFBFC}
.rm td{padding:10px 14px;border-bottom:1px solid var(--line2)}
.rm td.y{font-weight:600}.rm td.y:before{content:"";display:inline-block;width:10px;height:10px;background:var(--ink);margin-right:8px;vertical-align:-1px}
.rm td.n{color:var(--muted)}.rm td.n:before{content:"";display:inline-block;width:10px;height:10px;border:1.5px dashed #AEB7C0;margin-right:8px;vertical-align:-1px}
.rm tr.win td{font-family:var(--mono);font-weight:600;background:#FAFBFC}
/* reports */
.slo{width:100%;border-collapse:collapse;background:var(--panel);border:1px solid var(--line);font-size:.88rem;margin-top:6px}
.slo th{font-size:.76rem;color:var(--muted);text-align:left;padding:8px 12px;border-bottom:1px solid var(--line);font-weight:600}
.slo td{padding:8px 12px;border-bottom:1px solid var(--line2)}.slo td.v{font-family:var(--mono)}
.slo .ok{color:var(--ok);font-weight:600}.slo .al{color:var(--bad);font-weight:600}.slo .na{color:var(--muted)}
.hb{display:grid;grid-template-columns:200px 1fr 40px;gap:10px;align-items:center;font-size:.86rem;padding:5px 0}
.hb .tr{height:12px;background:var(--line2)}.hb .tr i{display:block;height:100%;background:var(--c)}.hb b{font-family:var(--mono);font-weight:500;text-align:right}
.rh{font-size:.95rem;font-weight:600;margin:18px 0 6px}
.act div{display:grid;grid-template-columns:56px 1fr;gap:10px;padding:8px 0;border-top:1px solid var(--line2);font-size:.9rem}.act div:first-child{border-top:0}.act span{font-family:var(--mono);color:var(--muted);font-size:.8rem;padding-top:1px}
/* claims table */
.qhead,.qr{display:grid;grid-template-columns:4px minmax(120px,1.1fr) minmax(180px,2fr) minmax(110px,1fr) minmax(130px,1.1fr) minmax(110px,1fr);gap:14px;align-items:center}
.qhead{font-size:.75rem;color:var(--muted);padding:2px 0}
.qr{min-height:50px;font-size:.88rem;line-height:1.3}
.qr .strip{align-self:stretch;background:var(--c)}
.qr .sub{font-size:.78rem;color:var(--muted);margin-top:2px}
.qr .next{font-size:.78rem;color:var(--muted);margin-top:2px}
.qr .st{font-weight:600;color:var(--c);font-size:.84rem}
.meter{font-family:var(--mono);font-size:.82rem;white-space:nowrap}.meter i{display:inline-block;width:9px;height:11px;margin-right:2px;background:var(--line);vertical-align:-1px}.meter i.on{background:var(--ink)}
.due b{font-weight:600}.due.urgent b{color:var(--urgent)}.due.over b{color:var(--bad)}
.qsep{height:1px;background:var(--line2);margin:0}
.box{background:var(--panel);border:1px solid var(--line);padding:14px 16px}
.box h4{font-size:.92rem;font-weight:600;margin:0 0 6px;padding:0}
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
.pill{display:inline-flex;align-items:center;font-size:.78rem;font-weight:600;padding:3px 9px;border-left:3px solid var(--c);color:var(--c);background:var(--cb);white-space:nowrap}
.id{font-family:var(--mono);font-size:.88rem}
/* queue */
.qh{font-size:.76rem;font-weight:600;color:var(--muted);text-transform:none;padding:2px 0}
.qc{font-size:.92rem;line-height:1.35;padding-top:6px}.qc .sub{color:var(--muted);font-size:.82rem}
.bar{height:6px;border-radius:3px;background:var(--idlebg);overflow:hidden;width:110px;margin-top:6px}.bar i{display:block;height:100%;background:var(--c)}
/* claim header */
.head{background:var(--panel);border:1px solid var(--line);border-radius:4px;padding:18px 22px;margin-bottom:14px}
.head .top{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
.head .top .t{font-size:1.45rem;font-weight:650}
.meta{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:14px;margin-top:16px;padding-top:14px;border-top:1px solid var(--line)}
.meta div span{display:block;font-size:.76rem;color:var(--muted);margin-bottom:3px}.meta div b{font-weight:550;font-size:.93rem}
/* claim record header */
.rec{background:var(--panel);border:1px solid var(--line);border-left:4px solid var(--c);padding:16px 20px;margin-bottom:12px}
.rtop{display:flex;justify-content:space-between;gap:24px;align-items:flex-start;flex-wrap:wrap}
.lab{font-size:.74rem;color:var(--muted);margin-bottom:2px}
.rid{display:flex;align-items:center;gap:12px}.rid .id{font-size:1.65rem;font-weight:600;letter-spacing:-.01em}
.rsub{font-size:.88rem;color:var(--muted);margin-top:4px}
.rdue{text-align:right}.rdue .due b{font-size:1.3rem}.rdue .due .sub{font-size:.8rem;color:var(--muted)}
.dstrip{display:grid;gap:4px;margin-top:16px}
.dc{padding:8px 10px;font-size:.8rem;line-height:1.3;min-width:0}.dc b{display:block;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.dc span{font-family:var(--mono);font-size:.74rem}
.dc.on{background:var(--ink);color:#fff}.dc.on span{color:#B8C4CF}
.dc.miss{border:1.5px dashed #AEB7C0;color:var(--muted);background:var(--panel)}
.dc.part{background:var(--warnbg);color:var(--warn);border:1px solid #E7C78C}
@media (max-width:820px){.dstrip{grid-template-columns:repeat(2,minmax(0,1fr))!important}.rdue{text-align:left}}
/* alert */
.alert{display:flex;gap:12px;align-items:flex-start;border-radius:0;border-left:4px solid var(--c);padding:12px 16px;background:var(--cb);color:var(--text);margin-bottom:16px;font-size:.93rem;line-height:1.5}
.alert .ic{width:20px;height:20px;flex:none;border-radius:3px;background:var(--c);color:#fff;display:grid;place-items:center;font-size:.78rem;font-weight:700;margin-top:1px}
/* side panel */
.panel{background:var(--panel);border:1px solid var(--line);border-radius:4px;padding:14px 16px;margin-bottom:14px}
.panel h4{font-size:.9rem;font-weight:650;margin:0 0 8px;padding:0}
.drow{display:flex;align-items:center;gap:10px;padding:8px 0;border-top:1px solid var(--line)}.drow:first-of-type{border-top:0}
.drow .ic{width:24px;height:24px;flex:none;border-radius:3px;display:grid;place-items:center;font-size:.75rem;font-weight:700;color:var(--c);background:var(--cb)}
.drow .nm{font-size:.9rem;font-weight:500;line-height:1.25}.drow .sub{font-size:.8rem;color:var(--muted)}
.drow.miss .nm{color:var(--muted)}
.mem{font-size:.88rem;line-height:1.45}.mem b{font-weight:600}
/* requests */
.req{display:grid;grid-template-columns:28px 1fr;gap:12px;padding:14px 0;border-top:1px solid var(--line)}.req:first-child{border-top:0;padding-top:4px}
.req .n{width:28px;height:24px;border-radius:3px;background:var(--ink);color:#fff;display:grid;place-items:center;font:600 .78rem var(--mono)}
.req .tx{font-weight:550;line-height:1.45}.req .why{color:var(--muted);font-size:.85rem;line-height:1.5;margin-top:4px}
.tag{font-size:.72rem;font-weight:600;color:var(--warn);background:var(--warnbg);padding:2px 7px;border-radius:2px;margin-left:8px;white-space:nowrap}
/* checklist */
.ck{display:grid;grid-template-columns:24px 200px 1fr;gap:12px;padding:12px 0;border-top:1px solid var(--line);align-items:start}.ck:first-child{border-top:0}
.ck .ic{width:22px;height:22px;border-radius:3px;display:grid;place-items:center;font-size:.72rem;font-weight:700;color:var(--c);background:var(--cb)}
.ck .nm{font-weight:550;font-size:.92rem}.ck .nm div{font-weight:400;color:var(--muted);font-size:.8rem;margin-top:2px}
.ck .rq{font-size:.9rem;color:#3A4552;line-height:1.5}.ck .nt{font-size:.85rem;color:var(--warn);margin-top:4px}
/* cartons */
.eq{font-size:1rem;margin:2px 0 12px}.eq b{font-weight:650}
.grid{display:flex;flex-wrap:wrap;gap:3px;max-width:720px;margin:4px 0 10px}.grid i{width:14px;height:14px;border-radius:3px;display:block}
.g-good{background:#3F8F6B}.g-dmg{background:#D98A1E}.g-lost{border:1.5px dashed var(--bad)}
.legend{display:flex;gap:18px;flex-wrap:wrap;font-size:.84rem;color:var(--muted);margin-bottom:14px}.legend i{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:6px}
.finding{border:1px solid var(--line);border-radius:4px;padding:12px 14px;margin:8px 0;font-size:.92rem;line-height:1.5;background:var(--panel)}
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

RAIL_ICON = ('<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="#FFFFFF" stroke-width="1.8" stroke-linecap="round" '
             'stroke-linejoin="round"><path d="M4 13h4l1.5 3h5l1.5-3h4"/><path d="M4 13V6a2 2 0 0 1 2-2h12a2 2 0 0 1 2 2v7v5a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2z"/></svg>')

def rail(version, ai_on=False):
    tip = "AI reader on: Gemini reads fields the rules miss" if ai_on else "AI reader off: no Gemini key on this server"
    ai = f'<div class="ai{" on" if ai_on else ""}" title="{e(tip)}">AI {"ON" if ai_on else "OFF"}</div>'
    return f'<div class="rail"><div class="mk" title="CargoClaim">CC</div><div style="margin-top:auto"></div>{ai}<div class="ver" style="margin-top:0">v{e(version)}</div></div>'

def topbar(title, as_of, insurer=""):
    lead = f"{e(insurer)} rules · " if insurer else ""
    return f'<div class="top"><h1>{e(title)}</h1><div class="sub">{lead}as of <b>{e(nice_date(as_of))}</b></div></div>'

RULE = '<div class="rule"></div>'

def pill(tone, text): return f'<span class="pill" style="{_v(tone)}">{e(text)}</span>'

KPI_COLORS = {"urgent": "var(--urgent)", "warn": "#B7791F", "bad": "var(--bad)", "ok": "var(--ok)"}

def kpis(items):
    """items: (label, count, color key)."""
    return '<div class="kpis">' + "".join(f'<div class="kpi" style="--c:{KPI_COLORS[c]}"><span>{e(label)}</span><b>{n}</b></div>'
                                          for label, n, c in items) + "</div>"

QHEAD = ('<div class="qhead"><span></span><span>Shipment</span><span>Shipper · next step</span><span>Documents</span>'
         '<span>Status</span><span>Notice due</span></div>')

def days_left(due_iso, as_of_iso):
    try: return (date.fromisoformat(str(due_iso)[:10]) - date.fromisoformat(str(as_of_iso)[:10])).days
    except Exception: return None

def due_cell(due_iso, as_of_iso, paused=False):
    if paused: return '<div class="due"><b>Not known yet</b><div class="sub">resolve the document first</div></div>'
    if not due_iso: return '<div class="due">—</div>'
    d = days_left(due_iso, as_of_iso)
    if d is None: return f'<div class="due">{e(nice_date(due_iso))}</div>'
    cls, txt = (("over", f"{-d} day{'s' if d != -1 else ''} overdue") if d < 0 else ("urgent", "Due today") if d == 0
                else ("urgent", f"{d} day{'s' if d != 1 else ''} left") if d <= 7 else ("", f"{d} days left"))
    return f'<div class="due {cls}"><b>{txt}</b><div class="sub">{e(nice_date(due_iso))}</div></div>'

def meter(have, need):
    if not need: return ""
    return '<span class="meter">' + "".join(f'<i class="{"on" if i < have else ""}"></i>' for i in range(need)) + f' {have}/{need}</span>'

def qrow(tone, shipment, goods, parties, next_step, docs_html, status, due_html, tag=""):
    t = f'<span class="newtag">{e(tag)}</span>' if tag else ""
    return (f'<div class="qr" style="{_v(tone)}"><span class="strip"></span>'
            f'<div><span class="id" style="font-weight:500">{e(shipment or "—")}</span>{t}<div class="sub">{e(goods)}</div></div>'
            f'<div>{e(parties)}<div class="next">{e(next_step)}</div></div>'
            f'<div>{docs_html}</div><div class="st">{e(status)}</div>{due_html}</div>')

def claim_header(shipment, tone, status, subline, due_html, strip_html=""):
    return (f'<div class="rec" style="{_v(tone)}"><div class="rtop"><div><div class="lab">Shipment</div>'
            f'<div class="rid"><span class="id">{e(shipment or "—")}</span>{pill(tone, status)}</div><div class="rsub">{e(subline)}</div></div>'
            f'<div class="rdue"><div class="lab">Notice of loss due</div>{due_html}</div></div>{strip_html}</div>')

def doc_strip(cells):
    """cells: (state, name, source) with state present | incomplete | missing."""
    body = ""
    for state, name, source in cells:
        cls = {"present": "on", "incomplete": "part", "missing": "miss"}[state]
        body += f'<div class="dc {cls}"><b>{e(name)}</b><span>{e(source or "Missing")}</span></div>'
    return f'<div class="dstrip" style="grid-template-columns:repeat({max(len(cells), 1)},minmax(0,1fr))">{body}</div>'

def alert(tone, html_text):
    icon = {"ok": "✓", "warn": "!", "bad": "!", "idle": "i", "brand": "i"}[tone]
    return f'<div class="alert" style="{_v(tone)}"><div class="ic">{icon}</div><div>{html_text}</div></div>'

def doc_panel(title, rows, empty=""):
    body = "" if rows else f'<div class="mem small">{e(empty)}</div>'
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
        out += f'<div class="req"><div class="n">{i:02d}</div><div><div class="tx">{e(q["question"])}{tag}</div>{why}</div></div>'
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


def rules_matrix(lists, names, label):
    """lists: insurer id -> checklist JSON. One row per document type, one column per insurer, plus the notice window."""
    order = []
    for cl in lists.values():
        for r in cl["requirements"]:
            if r["doc_type"] != "filing_window" and r["doc_type"] not in order: order.append(r["doc_type"])
    need = {i: {r["doc_type"] for r in cl["requirements"]} for i, cl in lists.items()}
    head = "<tr><th>Document</th>" + "".join(f"<th>{e(names[i])}</th>" for i in lists) + "</tr>"
    body = ""
    for dt in order:
        body += f"<tr><td>{e(label(dt))}</td>" + "".join(
            '<td class="y">Required</td>' if dt in need[i] else '<td class="n">Not required</td>' for i in lists) + "</tr>"
    win = []
    for cl in lists.values():
        w = next((r["text"] for r in cl["requirements"] if r["doc_type"] == "filing_window"), "")
        m = __import__("re").search(r"(\d+)\s*days", w)
        win.append(f"{m.group(1)} days after delivery" if m else "—")
    body += '<tr class="win"><td>Notice of loss</td>' + "".join(f"<td>{e(x)}</td>" for x in win) + "</tr>"
    counts = "<tr><td>Documents required</td>" + "".join(f"<td>{len(need[i] - {'filing_window'})}</td>" for i in lists) + "</tr>"
    return f'<table class="rm">{head}{body}{counts}</table>'

def _bars(title, items, color):
    if not items: return f'<div class="rh">{e(title)}</div><div class="small">No data yet.</div>'
    top = max(items.values()) or 1
    rows = "".join(f'<div class="hb" style="--c:{color}"><span>{e(str(k))}</span><span class="tr"><i style="width:{int(100 * v / top)}%"></i></span><b>{v}</b></div>'
                   for k, v in items.items())
    return f'<div class="rh">{e(title)}</div>{rows}'

def report_page(s, slo_rows):
    ready = sum(v for k, v in (s.get("readiness") or {}).items() if str(k).startswith("ready"))
    n = s.get("checks") or 0
    tiles = kpis([("Claim checks run", n, "ok"), ("Marked ready to file", ready, "ok"),
                  ("p95 check time (ms)", s.get("p95_latency_ms") if s.get("p95_latency_ms") is not None else 0, "warn"),
                  ("Feedback: useful / not useful", f'{s.get("thumbs_up", 0)} / {s.get("thumbs_down", 0)}', "urgent")])
    label = {"p95_latency_ms (rule-based checks)": "Check time, 95th percentile (ms)", "valid_input_rate": "Uploads that could be read",
             "security_notice_rate": "Checks that flagged suspicious text", "summary_withheld_rate (of LLM summaries)": "AI summaries held back",
             "guardrail_hit_rate": "Checks with fault or payout wording", "thumbs_up_share (n >= 10)": "Rated useful (needs 10 ratings)"}
    target = lambda t: t.replace("<=", "at most").replace(">=", "at least")
    rows = "".join(f'<tr><td>{e(label.get(a, a))}</td><td class="v">{e(b)}</td><td>{e(target(c))}</td>'
                   f'<td class="{ {"OK": "ok", "ALERT": "al"}.get(d, "na") }">{e(d)}</td></tr>' for a, b, c, d in slo_rows)
    slo = f'<div class="rh">Service targets</div><table class="slo"><tr><th>Signal</th><th>Value</th><th>Target</th><th>Status</th></tr>{rows}</table>'
    nice = {"packet_ready": "Checked fully", "asked_user": "Stopped to ask (on hold)", "response_only": "Rejected input"}
    outcomes = {nice.get(k, k): v for k, v in (s.get("outcomes") or {}).items()}
    acts = {k.replace("_", " ").capitalize(): v for k, v in (s.get("coordinator_actions") or {}).items()}
    down = {str(k).replace("_", " ").capitalize(): v for k, v in (s.get("down_reasons") or {}).items()}
    grid = (f'<div style="display:grid;grid-template-columns:1fr 1fr;gap:28px">'
            f'<div>{_bars("Check outcomes", outcomes, "var(--ink)")}{_bars("Coordinator decisions", acts, "#B7791F")}</div>'
            f'<div>{_bars("Why checks were rated not useful", down, "var(--bad)")}</div></div>')
    return tiles + slo + grid

def activity(items):
    if not items: return '<div class="small">Nothing yet.</div>'
    return '<div class="act">' + "".join(f'<div><span>{e(t)}</span>{e(what)}</div>' for t, what in reversed(items)) + "</div>"


def table(head, rows, cls=()):
    """Plain table in the rules-matrix style. rows: lists of already-escaped cell HTML; cls: CSS class per column."""
    th = "".join(f"<th>{e(h)}</th>" for h in head)
    tr = "".join("<tr>" + "".join(f'<td class="{cls[i] if i < len(cls) else ""}">{c}</td>' for i, c in enumerate(r)) + "</tr>"
                 for r in rows)
    return f'<table class="rm"><tr>{th}</tr>{tr}</table>'


def chat_head():
    return ('<div class="chathead"><div class="dot">AI</div><div><b>Desk assistant</b>'
            '<span>Answers from the check results on this desk. Read only.</span></div></div>')

def chat_empty():
    return ('<div class="chatempty">Try asking:<i>What is the status of FF-9120?</i><i>Which claims are due this week?</i>'
            '<i>Which claims are on hold and why?</i></div>')

def chat_turn(q_html, a_html, sources_html, tone="ok"):
    src = f'<div class="as">Looked at: {sources_html} · Gemini</div>' if sources_html else ""
    return f'<div class="cq">{q_html}</div><div class="ca{" warn" if tone == "warn" else ""}">{a_html}{src}</div>'
