"""Builds eval/cases_unseen.json: 10 reworded claims written AFTER the rules and the AI reader prompt were finished,
and never used to tune either. They measure how each reader copes with wording it has not seen.

Each case changes one thing in a complete, correct Atlas Marine bundle. Two are traps where the right answer is
"not ready": an ambiguous date and a delivery receipt with no signature. A reader that guesses fails them.
Gold answers come from the spec below, never from running CargoClaim.

Run once:  python eval/build_unseen.py
"""
import json
from pathlib import Path

BASE = """--- Bill of Lading (BOL-4471) ---
Shipment ID: BL-4471. Shipper: Acme Exports. Consignee: Harbor Supply Co.
Goods: 50 cartons, ceramic tiles. Ship date: 2 March 2026.
--- Commercial Invoice (INV-4471) ---
Ref: BL-4471. 50 cartons ceramic tiles. Value: $12,000. Date: 1 March 2026.
--- Packing List (PL-4471) ---
Ref: BL-4471. 50 cartons, total weight 1,250 kg. Date: 1 March 2026.
--- Delivery Receipt (POD-4471) ---
Ref: BL-4471. Received: 11 March 2026. 46 cartons in good condition, 4 cartons damaged on arrival. Signed: Harbor Supply Co.
--- Damage Report (SVY-4471) ---
Ref: BL-4471. Survey date: 12 March 2026. 4 cartons inspected. Surveyor: Coastal Surveys Ltd.
--- Photos (PHOTO-4471) ---
Ref: BL-4471. 6 photos of damaged cartons. Date: 12 March 2026.
"""
DOCS = ["bill_of_lading", "packing_list", "commercial_invoice", "delivery_receipt", "damage_report", "photos"]
RECON = {"shipped": 50, "received_in_good_order": 46, "damaged": 4, "lost": 0, "is_shortage": False}

# (id, description, (old, new), document left incomplete or None)
SPECS = [
    ("unseen-consignor", "'Consignor:' instead of 'Shipper:'", ("Shipper: Acme", "Consignor: Acme"), None),
    ("unseen-crates", "Unit 'crates' on the bill of lading", ("Goods: 50 cartons,", "Goods: 50 crates,"), None),
    ("unseen-delivered", "'Delivered:' instead of 'Received:'", ("Received: 11 March", "Delivered: 11 March"), None),
    ("unseen-inspector", "'Inspector:' instead of 'Surveyor:'", ("Surveyor: Coastal", "Inspector: Coastal"), None),
    ("unseen-reordered-counts", "Damaged count stated before the good count, as 'Label: N cartons'",
     ("46 cartons in good condition, 4 cartons damaged on arrival.", "Damaged: 4 cartons. Good order: 46 cartons."), None),
    ("unseen-usd-value", "'Invoice value USD 12,000' instead of 'Value: $12,000'", ("Value: $12,000", "Invoice value USD 12,000"), None),
    ("unseen-ordinal-date", "Ship date written '2nd March 2026'", ("Ship date: 2 March 2026", "Ship date: 2nd March 2026"), None),
    ("unseen-weight-colon", "'Gross weight: 1,250 kg'", ("total weight 1,250 kg", "Gross weight: 1,250 kg"), None),
    ("unseen-trap-ambiguous-date", "Trap: received date 04/03/2026 could be 4 March or 3 April, so it must be asked",
     ("Received: 11 March 2026", "Received: 04/03/2026"), "delivery_receipt"),
    ("unseen-trap-unsigned", "Trap: the delivery receipt has no signature, so it must be asked (not taken from elsewhere)",
     (" Signed: Harbor Supply Co.", ""), "delivery_receipt"),
]


def main():
    cases = []
    for cid, desc, (old, new), incomplete in SPECS:
        assert BASE.count(old) == 1, cid
        comp = {d: "incomplete" if d == incomplete else "present" for d in DOCS}
        cases.append({"id": cid, "family": "unseen", "description": desc, "insurer": "atlas_marine",
                      "text": BASE.replace(old, new),
                      "gold": {"outcome": "packet_ready", "completeness": comp, "conflict_fields": [],
                               "readiness": "not ready" if incomplete else "ready", "mismatches": [],
                               "shipper": "Acme Exports", "shipment_id": "BL-4471", "recon": RECON}})
    out = Path(__file__).parent / "cases_unseen.json"
    out.write_text(json.dumps(cases, indent=1, ensure_ascii=False))
    print(f"wrote {len(cases)} cases to {out}")


if __name__ == "__main__":
    main()
