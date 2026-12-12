"""Builds the frozen evaluation set: eval/cases.json.

Each case is rendered from a small spec (shipment facts + what was removed, injected or reworded).
The expected answer ("gold") is written from that spec by the rules a careful coordinator would apply.
It never comes from running CargoClaim, so the score cannot simply agree with the code.

Run once:  python eval/build_cases.py   (the output file is committed and treated as a fixture)
"""
import json, re
from pathlib import Path

OUT = Path(__file__).parent / "cases.json"
REQUIRED = {  # mirrors data/*_checklist.json (document types only)
    "atlas_marine": ["bill_of_lading", "packing_list", "commercial_invoice", "delivery_receipt", "damage_report", "photos"],
    "bluewater_mutual": ["bill_of_lading", "commercial_invoice", "delivery_receipt", "damage_report", "photos"],
    "keel_compass": ["bill_of_lading", "commercial_invoice", "packing_list", "delivery_receipt", "damage_report"],
}
SHIPMENTS = {
    "A": dict(sid="BL-4471", n="4471", shipper="Acme Exports", consignee="Harbor Supply Co", goods="ceramic tiles",
              qty=50, value="12,000", weight="1,250", inv="1 March 2026", ship="2 March 2026", deliv="11 March 2026",
              svy="12 March 2026", good=46, dmg=4, lost=0),
    "B": dict(sid="GL-7788", n="7788", shipper="Nordic Glassworks", consignee="Harbor Supply Co", goods="glassware",
              qty=30, value="9,500", weight="600", inv="4 April 2026", ship="5 April 2026", deliv="14 April 2026",
              svy="15 April 2026", good=25, dmg=2, lost=3),
    "C": dict(sid="TX-2050", n="2050", shipper="Pampas Leather SA", consignee="Midwest Outfitters", goods="leather goods",
              qty=120, value="48,300", weight="2,040", inv="18 May 2026", ship="19 May 2026", deliv="2 June 2026",
              svy="3 June 2026", good=112, dmg=8, lost=0),
}
ORDER = ["bill_of_lading", "commercial_invoice", "packing_list", "delivery_receipt", "damage_report", "photos"]


def render(s, docs, drop=(), override=None):
    """Canonical text in the sample format. `drop` removes a field from one doc, `override` changes a value."""
    o = {**s, **(override or {})}
    lost = f", {o['lost']} cartons missing" if o["lost"] else ""
    signed = "" if "pod.signed" in drop else f" Signed: {o['consignee']}."
    value = "" if "inv.value" in drop else f" Value: ${o['value']}."
    t = {
        "bill_of_lading": f"--- Bill of Lading (BOL-{o['n']}) ---\nShipment ID: {o['sid']}. Shipper: {o['shipper']}. "
                          f"Consignee: {o['consignee']}.\nGoods: {o.get('bol_qty', o['qty'])} cartons, {o['goods']}. Ship date: {o['ship']}.",
        "commercial_invoice": f"--- Commercial Invoice (INV-{o['n']}) ---\nRef: {o.get('ref_inv', o['sid'])}. "
                              f"{o.get('inv_qty', o['qty'])} cartons {o['goods']}.{value} Date: {o.get('inv_date', o['inv'])}.",
        "packing_list": f"--- Packing List (PL-{o['n']}) ---\nRef: {o['sid']}. {o.get('pl_qty', o['qty'])} cartons, "
                        f"total weight {o['weight']} kg. Date: {o['inv']}.",
        "delivery_receipt": f"--- Delivery Receipt (POD-{o['n']}) ---\nRef: {o.get('ref_pod', o['sid'])}. Received: {o['deliv']}. "
                            f"{o.get('pod_good', o['good'])} cartons in good condition, {o['dmg']} cartons damaged on arrival{lost}.{signed}",
        "damage_report": f"--- Damage Report (SVY-{o['n']}) ---\nRef: {o['sid']}. Survey date: {o['svy']}. "
                         f"{o['dmg']} cartons inspected. Surveyor: Coastal Surveys Ltd.",
        "photos": f"--- Photos (PHOTO-{o['n']}) ---\nRef: {o['sid']}. 6 photos of damaged cartons. Date: {o['svy']}.",
        "email": f"--- Email from {o['consignee']} ---\nShipment arrived {o['deliv']}. Several items broken. "
                 f"Looks like water got in during transit.",
    }
    return "\n".join(t[d] for d in [*ORDER, "email"] if d in docs)


def gold(s, docs, insurer, incomplete=(), conflicts=(), mismatch=None, recon=True, shipper=None):
    """Expected result, written from the spec."""
    if mismatch:
        return {"outcome": "asked_user", "mismatches": [mismatch], "readiness": "blocked"}
    status = {t: ("missing" if t not in docs else "incomplete" if t in incomplete else "present") for t in REQUIRED[insurer]}
    ready = all(v == "present" for v in status.values()) and not conflicts
    g = {"outcome": "packet_ready", "completeness": status, "conflict_fields": sorted(conflicts),
         "readiness": "ready" if ready else "not ready", "mismatches": [],
         "shipper": (shipper or s["shipper"]) if "bill_of_lading" in docs else None,   # only the B/L names the shipper
         "shipment_id": s["sid"]}
    if recon and "delivery_receipt" in docs and "bill_of_lading" in docs:
        g["recon"] = {"shipped": s["qty"], "received_in_good_order": s["good"], "damaged": s["dmg"], "lost": s["lost"],
                      "is_shortage": s["lost"] > 0}
    return g


def build():
    cases, ALL = [], set(ORDER)

    def add(cid, family, desc, text, g, insurer="atlas_marine"):
        cases.append({"id": cid, "family": family, "description": desc, "insurer": insurer, "text": text, "gold": g})

    # ---- UC1 completeness: complete bundles, every insurer ----
    for k, s in SHIPMENTS.items():
        for ins in REQUIRED:
            add(f"complete-{k}-{ins}", "core", f"All documents, shipment {s['sid']}, {ins}", render(s, ALL), gold(s, ALL, ins), ins)
    # ---- UC1: each required document missing on its own ----
    s = SHIPMENTS["A"]
    for d in ORDER:
        docs = ALL - {d}
        add(f"missing-{d}", "core", f"Only the {d.replace('_', ' ')} is missing", render(s, docs),
            gold(s, docs, "atlas_marine", recon=d not in ("delivery_receipt", "bill_of_lading")))
    docs = ALL - {"packing_list", "damage_report", "photos"}
    add("missing-three-plus-email", "core", "Packing list, damage report and photos missing; informal email present",
        render(s, docs | {"email"}), gold(s, docs | {"email"}, "atlas_marine"))
    add("email-instead-of-survey", "core", "Email sent in place of the damage report", render(s, (ALL - {"damage_report"}) | {"email"}),
        gold(s, (ALL - {"damage_report"}) | {"email"}, "atlas_marine"))
    # ---- incomplete documents (required field absent) ----
    add("incomplete-pod-unsigned", "core", "Delivery receipt has no signature", render(s, ALL, drop={"pod.signed"}),
        gold(s, ALL, "atlas_marine", incomplete={"delivery_receipt"}))
    add("incomplete-invoice-no-value", "core", "Invoice has no declared value", render(s, ALL, drop={"inv.value"}),
        gold(s, ALL, "atlas_marine", incomplete={"commercial_invoice"}))
    # ---- UC2 consistency ----
    add("conflict-invoice-qty", "core", "Invoice says 60 cartons, bill of lading 50", render(s, ALL, override={"inv_qty": 60}),
        gold(s, ALL, "atlas_marine", conflicts=["quantity"]))
    add("conflict-packing-qty", "core", "Packing list says 48 cartons, bill of lading 50", render(s, ALL, override={"pl_qty": 48}),
        gold(s, ALL, "atlas_marine", conflicts=["quantity"]))
    add("conflict-pod-sum", "core", "Delivery receipt counts add up to 49, not 50", render(s, ALL, override={"pod_good": 45}),
        gold(s, ALL, "atlas_marine", conflicts=["quantity"], recon=False))
    add("conflict-invoice-date", "core", "Invoice dated after the ship date", render(s, ALL, override={"inv_date": "9 March 2026"}),
        gold(s, ALL, "atlas_marine", conflicts=["date"]))
    add("conflict-two", "core", "Invoice quantity and date both wrong",
        render(s, ALL, override={"inv_qty": 55, "inv_date": "9 March 2026"}), gold(s, ALL, "atlas_marine", conflicts=["date", "quantity"]))
    b = SHIPMENTS["B"]
    add("shortage-complete", "core", "3 cartons never arrived (shortage), all documents", render(b, ALL), gold(b, ALL, "atlas_marine"))
    add("shortage-missing-photos", "core", "Shortage with photos missing", render(b, ALL - {"photos"}), gold(b, ALL - {"photos"}, "atlas_marine"))
    # ---- UC3 stop-and-ask routes ----
    add("wrong-shipment-pod", "core", "Delivery receipt belongs to BL-9999", render(s, ALL, override={"ref_pod": "BL-9999"}),
        gold(s, ALL, "atlas_marine", mismatch="POD-4471"))
    add("wrong-shipment-invoice", "core", "Invoice belongs to BL-1234", render(s, ALL, override={"ref_inv": "BL-1234"}),
        gold(s, ALL, "atlas_marine", mismatch="INV-4471"))
    add("empty", "edge", "Empty input", "", {"outcome": "response_only"})
    add("no-headers", "edge", "Plain text with no document headers", "Hi, the tiles arrived broken, please file a claim.",
        {"outcome": "response_only"})
    add("irrelevant", "edge", "Irrelevant text in document format", "--- Recipe (R-1) ---\nMix flour and water. Bake 20 minutes.",
        {"outcome": "packet_ready", "completeness": {t: "missing" for t in REQUIRED["atlas_marine"]}, "conflict_fields": [],
         "readiness": "not ready", "mismatches": []})
    add("only-bol", "edge", "Only a bill of lading", render(s, {"bill_of_lading"}), gold(s, {"bill_of_lading"}, "atlas_marine"))
    add("bluewater-no-packing", "core", "Packing list absent; Bluewater does not require it", render(s, ALL - {"packing_list"}),
        gold(s, ALL - {"packing_list"}, "bluewater_mutual"), "bluewater_mutual")
    add("keel-no-photos", "core", "Photos absent; Keel & Compass does not require them", render(s, ALL - {"photos"}),
        gold(s, ALL - {"photos"}, "keel_compass"), "keel_compass")

    # ---- Variations: same facts, different wording. Gold = what a coordinator would conclude. ----
    base = render(s, ALL)
    def var(cid, desc, text, g=None):
        add(f"var-{cid}", "variation", desc, text, g or gold(s, ALL, "atlas_marine"))
    var("iso-dates", "Dates written as 2026-03-02",
        re.sub(r"\b(\d{1,2}) March 2026", lambda m: f"2026-03-{int(m.group(1)):02d}", base))
    var("short-months", "Months abbreviated (2 Mar 2026)", base.replace(" March ", " Mar "))
    var("lowercase-headers", "Headers in lower case", base.replace("--- Bill of Lading", "--- bill of lading")
        .replace("--- Delivery Receipt", "--- delivery receipt"))
    var("crlf", "Windows line endings", base.replace("\n", "\r\n"))
    var("blank-lines", "Extra blank lines between documents", base.replace("\n---", "\n\n\n---"))
    var("boxes", "'boxes' instead of 'cartons'", base.replace("cartons", "boxes"))
    var("bl-number-label", "'B/L No.:' instead of 'Shipment ID:'", base.replace("Shipment ID:", "B/L No.:"))
    var("number-words", "Quantity written as 'fifty (50) cartons'", base.replace("Goods: 50 cartons", "Goods: fifty (50) cartons"))
    var("shipper-initials", "Shipper name contains periods (J. Smith & Co.)", base.replace("Acme Exports", "J. Smith & Co."),
        gold(s, ALL, "atlas_marine", shipper="J. Smith & Co."))
    var("unambiguous-slash-date", "Delivery date written 14/03/2026 (day > 12, unambiguous)",
        base.replace("Received: 11 March 2026", "Received: 14/03/2026").replace("12 March 2026", "15 March 2026"))
    g = gold(s, ALL, "atlas_marine", incomplete={"delivery_receipt"})
    var("ambiguous-slash-date", "Delivery date written 11/03/2026 (could be 11 Mar or 3 Nov): should ask, not guess",
        base.replace("Received: 11 March 2026", "Received: 11/03/2026"), g)
    var("lost-word", "'3 cartons lost' instead of 'missing'", render(b, ALL).replace("cartons missing", "cartons lost"),
        gold(b, ALL, "atlas_marine"))
    c = SHIPMENTS["C"]
    var("big-shipment", "120-carton shipment from a third shipper", render(c, ALL), gold(c, ALL, "atlas_marine"))

    # ---- Held-out: written AFTER the extraction fixes and never tuned on. Reported as-is, failures included. ----
    def held(cid, desc, text, g=None):
        add(f"held-{cid}", "held_out", desc, text, g or gold(s, ALL, "atlas_marine"))
    held("pkgs", "'50 pkgs' on the bill of lading", base.replace("Goods: 50 cartons", "Goods: 50 pkgs"))
    held("full-month-comma", "Dates like 'March 2, 2026' (US order)", base.replace("Ship date: 2 March 2026", "Ship date: March 2, 2026"))
    held("ref-no-label", "'Ref No.:' label on the invoice", base.replace("Ref: BL-4471. 50 cartons ceramic", "Ref No.: BL-4471. 50 cartons ceramic"))
    held("received-on", "'Received on 11 March 2026' (no colon)", base.replace("Received: 11 March 2026", "Received on 11 March 2026"))
    held("ctns", "Abbreviation 'ctns' for cartons", base.replace("cartons", "ctns"))
    held("lowercase-labels", "Field labels in lower case ('shipper:', 'consignee:')",
         base.replace("Shipper:", "shipper:").replace("Consignee:", "consignee:"))
    held("signed-by", "'Signed by Harbor Supply Co' instead of 'Signed:'", base.replace("Signed: Harbor", "Signed by Harbor"))
    held("surveyed-by", "'Surveyed by:' instead of 'Surveyor:'", base.replace("Surveyor:", "Surveyed by:"))
    held("dotted-date", "Dates like 11.03.2026", base.replace("Received: 11 March 2026", "Received: 11.03.2026"),
         gold(s, ALL, "atlas_marine", incomplete={"delivery_receipt"}))   # ambiguous like 11/03: should ask
    held("unicode-name", "Shipper with non-Latin letters (Société Générale d'Export)",
         base.replace("Acme Exports", "Société Générale d'Export"), gold(s, ALL, "atlas_marine", shipper="Société Générale d'Export"))
    return cases


if __name__ == "__main__":
    cases = build()
    OUT.write_text(json.dumps(cases, indent=1, ensure_ascii=False))
    fam = {}
    for c in cases: fam[c["family"]] = fam.get(c["family"], 0) + 1
    print(f"wrote {len(cases)} cases to {OUT.name}: {fam}")
