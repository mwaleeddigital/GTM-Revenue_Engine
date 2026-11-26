"""Revenue dashboard.

Python reads every number from the warehouse models into one JSON document.
The page is built with open-source frontend tooling (Tailwind CSS, Alpine.js,
Apache ECharts, Lucide icons, Fontsource fonts) compiled by
`frontend/build.mjs`; the compiled CSS and JS are inlined so the output is a
single self-contained HTML file that works offline and on GitHub Pages.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import yaml

from .config import CONFIG_DIR, ROOT
from .outbound import two_proportion_z
from .warehouse import Warehouse

TEMPLATE = Path(__file__).parent / "templates" / "dashboard.html"
DIST = ROOT / "frontend" / "dist"

STAGE_LABELS = {
    "appointmentscheduled": "Appointment scheduled",
    "qualifiedtobuy": "Qualified to buy",
    "presentationscheduled": "Presentation scheduled",
    "decisionmakerboughtin": "Decision maker bought in",
    "contractsent": "Contract sent",
}


def _pretty(reason: str) -> str:
    """Score reasons are stored with raw keys; show them in plain words."""
    for raw, nice in (("c_suite", "C-suite"), ("individual_contributor", "individual contributor"),
                      ("seniority: vp", "seniority: VP"), ("x12 edi", "X12 EDI"), ("rcm", "RCM")):
        reason = reason.replace(raw, nice)
    return reason


def money(v: float | None) -> str:
    v = float(v or 0)
    if abs(v) >= 1_000_000:
        return f"${v / 1_000_000:.2f}M"
    if abs(v) >= 10_000:
        return f"${v / 1000:.0f}K"
    return f"${v:,.0f}"


def _month(m: str, fmt: str) -> str:
    try:
        return datetime.strptime(m, "%Y-%m").strftime(fmt)
    except (TypeError, ValueError):
        return str(m)


SIZE_BANDS = [(1, 10, "1–10"), (11, 50, "11–50"), (51, 200, "51–200"), (201, 1000, "201–1K"),
              (1001, 10**9, "1K+")]


def fit_heat(wh: Warehouse) -> dict:
    """Average ICP score by industry (rows) and company size band (columns)."""
    leads = wh.query("SELECT industry, employees, score FROM raw_leads WHERE industry <> ''")
    by_ind: dict[str, int] = {}
    for l in leads:
        by_ind[l["industry"]] = by_ind.get(l["industry"], 0) + 1
    rows = sorted(by_ind, key=lambda k: -by_ind[k])[:9]
    cells, counts = [], []
    for ind in rows:
        r_cells, r_counts = [], []
        for lo, hi, _ in SIZE_BANDS:
            scores = [l["score"] for l in leads if l["industry"] == ind and lo <= (l["employees"] or 0) <= hi]
            r_cells.append(round(sum(scores) / len(scores)) if scores else 0)
            r_counts.append(len(scores))
        cells.append(r_cells)
        counts.append(r_counts)
    return {"rows": [r[0].upper() + r[1:] for r in rows], "cols": [b[2] for b in SIZE_BANDS],
            "cells": cells, "counts": counts, "levels": [30, 50, 70],
            "legend": ["under 30 or no leads", "30 to 49", "50 to 69", "70 and up (tier A)"]}


def build_data(wh: Warehouse) -> dict:
    m = (wh.query("SELECT * FROM metrics_summary") or [{}])[0]
    q = (wh.query("SELECT * FROM quality_runs ORDER BY run_at DESC LIMIT 1") or [{}])[0]
    tiers = {r["tier"]: r["n"] for r in wh.query("SELECT tier, COUNT(*) n FROM raw_leads GROUP BY tier")}
    a_leads = wh.query("SELECT l.crm_deal_id, d.is_won FROM raw_leads l LEFT JOIN stg_deals d "
                       "ON d.deal_id = l.crm_deal_id WHERE l.tier = 'A'")
    won_leads = sum(1 for r in a_leads if r["is_won"])
    deals_opened = len({r["crm_deal_id"] for r in a_leads if r["crm_deal_id"]})
    deals_won = len({r["crm_deal_id"] for r in a_leads if r["crm_deal_id"] and r["is_won"]})
    replied = wh.query("SELECT COALESCE(SUM(replied), 0) r, COUNT(*) n FROM raw_outbound_events")[0]

    clean = q.get("raw_records", 0) - q.get("invalid_dropped", 0) - q.get("duplicates_merged", 0)
    links = [
        ("Raw records", "Invalid, dropped", q.get("invalid_dropped", 0)),
        ("Raw records", "Duplicate, merged", q.get("duplicates_merged", 0)),
        ("Raw records", "Clean leads", clean),
        ("Clean leads", "Tier A: sales-ready", tiers.get("A", 0)),
        ("Clean leads", "Tier B: SDR outreach", tiers.get("B", 0)),
        ("Clean leads", "Tier C: nurture", tiers.get("C", 0)),
        ("Tier A: sales-ready", "Won deal", won_leads),
        ("Tier A: sales-ready", "Open deal", tiers.get("A", 0) - won_leads),
        ("Tier B: SDR outreach", "Replied", replied["r"]),
        ("Tier B: SDR outreach", "No reply yet", tiers.get("B", 0) - replied["r"]),
    ]
    links = [(s, t, v) for s, t, v in links if v > 0]
    nodes = list(dict.fromkeys([x for s, t, _ in links for x in (s, t)]))

    recon = wh.query("SELECT * FROM fct_revenue_reconciliation ORDER BY month")[-12:]
    stages = wh.query("SELECT * FROM fct_pipeline_by_stage ORDER BY stage_order")

    ab = {r["variant"]: r for r in wh.query("SELECT * FROM fct_outbound_ab")}
    a, b = ab.get("A", {}), ab.get("B", {})
    z, p = two_proportion_z(a.get("replies", 0), a.get("sent", 0), b.get("replies", 0), b.get("sent", 0))
    significant = p < 0.05 and (b.get("reply_rate") or 0) > (a.get("reply_rate") or 0)
    verdict = (f"Signal-based copy wins on replies (p = {p:.3f}, below 0.05). Roll it out to all tier B sequences, "
               "and keep testing meetings, where the sample is still too small to call."
               if significant else
               f"No clear winner yet (p = {p:.3f}). Keep both versions running until each has more sends.")

    owners_cfg = yaml.safe_load((CONFIG_DIR / "routing.yaml").read_text())["owners"]
    by_email = {o["email"]: o["name"] for o in owners_cfg.values()}
    by_key = {k: o["name"] for k, o in owners_cfg.items()}
    owners = wh.query("SELECT * FROM fct_owner_scorecard ORDER BY bookings DESC")
    for o in owners:
        o["name"] = by_email.get(o["owner_email"], o["owner_email"])

    top = wh.query(
        "SELECT company, first_name, last_name, title, score, tier, owner_key, routing_rule, score_reasons "
        "FROM (SELECT *, ROW_NUMBER() OVER (PARTITION BY COALESCE(NULLIF(domain, ''), company) "
        "ORDER BY score DESC, email) AS rn FROM raw_leads) WHERE rn = 1 ORDER BY score DESC, company LIMIT 10")
    rule_labels = {"enterprise": "Enterprise", "tier_a_east": "Tier A, East", "tier_a_west": "Tier A, West",
                   "tier_b": "Tier B round-robin", "tier_c": "Nurture", "default_round_robin": "Round-robin"}
    for t in top:
        t["owner_name"] = by_key.get(t["owner_key"], t["owner_key"])
        t["rule_label"] = rule_labels.get(t["routing_rule"], t["routing_rule"].replace("_", " "))
        t["reasons"] = [_pretty(r.strip()) for r in (t.pop("score_reasons") or "").split(";")
                        if r.strip() and not r.strip().startswith("+0")]

    leads = m.get("leads_processed", 0)
    strip = [
        {"label": "Bookings", "value": money(m.get("total_bookings")), "note": "closed-won, all time"},
        {"label": "Billed revenue", "value": money(m.get("total_billed")), "note": "paid invoices"},
        {"label": "Average deal", "value": money(m.get("avg_deal_size")), "note": "closed-won"},
        {"label": "Leads processed", "value": f"{leads:,}", "note": "after cleanup"},
    ]
    return {
        "strip": strip,
        "fit": fit_heat(wh),
        "revenue_totals": {"bookings": sum(r["bookings"] for r in recon), "billed": sum(r["billed_revenue"] for r in recon)},
        "owner_max": max([o["open_pipeline"] or 0 for o in owners] or [1]),
        "generated": datetime.now(timezone.utc).strftime("%d %b %Y, %H:%M UTC"),
        "headline": (f"{q.get('raw_records', 0)} raw leads became {clean} clean records, "
                     f"{tiers.get('A', 0)} sales-ready leads and {deals_opened} deals."),
        "subhead": (f"Paid invoices have already closed {deals_won} of those deals. Across the whole book, "
                    f"{money(m.get('total_bookings'))} is booked and {money(m.get('total_billed'))} has been billed."),
        "flow": {"nodes": nodes, "links": [{"source": s, "target": t, "value": v} for s, t, v in links]},
        "kpis": [
            {"label": "Open pipeline", "value": money(m.get("open_pipeline")), "note": f'{m.get("open_deals", 0)} open deals'},
            {"label": "Bookings", "value": money(m.get("total_bookings")), "note": "closed-won value, all time"},
            {"label": "Billed revenue", "value": money(m.get("total_billed")), "note": "from paid invoices"},
            {"label": "Win rate", "value": f'{(m.get("win_rate") or 0) * 100:.0f}%', "note": "won out of closed"},
            {"label": "Average deal", "value": money(m.get("avg_deal_size")), "note": "closed-won"},
            {"label": "Leads processed", "value": f"{leads:,}", "note": "after cleanup"},
        ],
        "metrics": m,
        "revenue": [{"month": r["month"], "label": _month(r["month"], "%b %y"), "label_long": _month(r["month"], "%B %Y"),
                     "bookings": r["bookings"], "billed_revenue": r["billed_revenue"]} for r in recon],
        "stages": [{**s, "label": STAGE_LABELS.get(s["stage"], s["stage"])} for s in stages],
        "stage_max": max([s["pipeline_amount"] for s in stages] or [0]),
        "quality": q,
        "ab": {
            "metrics": [
                {"label": "Reply rate", "a": a.get("reply_rate") or 0, "b": b.get("reply_rate") or 0,
                 "a_n": a.get("replies", 0), "b_n": b.get("replies", 0),
                 "sent": {"a": a.get("sent", 0), "b": b.get("sent", 0)}},
                {"label": "Meeting rate", "a": a.get("meeting_rate") or 0, "b": b.get("meeting_rate") or 0,
                 "a_n": a.get("meetings", 0), "b_n": b.get("meetings", 0),
                 "sent": {"a": a.get("sent", 0), "b": b.get("sent", 0)}},
            ],
            "z": z, "p": p, "significant": significant, "verdict": verdict,
        },
        "owners": owners,
        "top_leads": top,
    }


def render(warehouse_path: str, out_path: str | Path) -> Path:
    data = build_data(Warehouse(warehouse_path))
    css = (DIST / "dashboard.css").read_text(encoding="utf-8")
    js = (DIST / "dashboard.js").read_text(encoding="utf-8")
    payload = json.dumps(data, ensure_ascii=False, default=str).replace("</", "<\\/")
    page = (TEMPLATE.read_text(encoding="utf-8")
            .replace("/*__CSS__*/", css)
            .replace("__DATA__", payload)
            .replace("/*__JS__*/", js.replace("</script", "<\\/script")))
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(page, encoding="utf-8")
    return out_path
