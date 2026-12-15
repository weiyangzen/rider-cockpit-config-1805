#!/usr/bin/env python3
"""Independent 10,200-Event PostgreSQL 16 7-KPI Exact Parity & Zero-PII Fuzzer (#1805 AC 1 & AC 2)."""

from __future__ import annotations

import json
import os
import pathlib
import re
import subprocess
import sys
import urllib.request
from typing import Any

PHONE_RE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
BANNED_PII_KEYS = {"phone", "phone_plain", "id_card", "bank_card", "address", "candidate_name"}


def _api_json(base_url: str, path: str, *, method: str = "GET", token: str | None = None) -> dict[str, Any]:
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(f"{base_url}{path}", method=method, headers=headers)
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _independent_psql_kpis(compose_project: str, where_clause: str) -> dict[str, Any]:
    sql = f"""
    SELECT json_build_object(
        'total_leads', COUNT(*) FILTER (WHERE stage = 'lead'),
        'completed_enrollments', COUNT(*) FILTER (WHERE stage = 'completed'),
        'booked_interviews', COUNT(*) FILTER (WHERE stage = 'booked'),
        'completed_interviews', COUNT(*) FILTER (WHERE stage = 'interviewed'),
        'hired_riders', COUNT(*) FILTER (WHERE stage = 'hired'),
        'qa_total', COUNT(*) FILTER (WHERE qa_checked),
        'qa_pass', COUNT(*) FILTER (WHERE qa_passed),
        'total_events', COUNT(*)
    )
    FROM recruitment_events {where_clause};
    """
    env = dict(os.environ)
    env["PATH"] = "/opt/homebrew/bin:/usr/local/bin:" + env.get("PATH", "")
    out = subprocess.check_output(
        [
            "docker",
            "compose",
            "-p",
            compose_project,
            "exec",
            "-T",
            "postgres",
            "psql",
            "-U",
            "ck_user",
            "-d",
            "rider_cockpit",
            "-t",
            "-A",
            "-c",
            sql,
        ],
        env=env,
        text=True,
    ).strip()
    raw = json.loads(out)
    leads = int(raw["total_leads"])
    hired = int(raw["hired_riders"])
    qa_tot = int(raw["qa_total"])
    qa_ok = int(raw["qa_pass"])
    return {
        "total_events": int(raw["total_events"]),
        "kpis": {
            "total_leads": leads,
            "completed_enrollments": int(raw["completed_enrollments"]),
            "booked_interviews": int(raw["booked_interviews"]),
            "completed_interviews": int(raw["completed_interviews"]),
            "hired_riders": hired,
            "conversion_rate_pct": round(100.0 * hired / max(1, leads), 2),
            "ai_qa_pass_rate_pct": round(100.0 * qa_ok / max(1, qa_tot), 2),
        },
    }


def main() -> int:
    base_url = os.getenv("CK_BASE_URL", "http://127.0.0.1:28050")
    compose_project = os.getenv("CK_COMPOSE_PROJECT", "rider1805verify")
    out_file = pathlib.Path(
        os.getenv("PARITY_OUT_FILE", "tasks/rider_1805_cockpit_config/e2e_and_parity/artifacts/parity_10k_report.json")
    )
    out_file.parent.mkdir(parents=True, exist_ok=True)

    token = _api_json(base_url, "/api/v1/auth/demo-token?persona=author", method="POST")["access_token"]

    slices = [
        ("all_10200", "", ""),
        ("city_shanghai", "?city=shanghai", "WHERE city = 'shanghai'"),
        ("channel_boss", "?channel=boss_zhipin", "WHERE channel = 'boss_zhipin'"),
        ("station_pd01", "?station_id=st_sh_pd_01", "WHERE station_id = 'st_sh_pd_01'"),
        (
            "multi_dim_filter",
            "?city=hangzhou&channel=kuaishou_ad&date_from=2026-12-03&date_to=2026-12-12",
            "WHERE city = 'hangzhou' AND channel = 'kuaishou_ad' AND event_date >= '2026-12-03' AND event_date <= '2026-12-12'",
        ),
    ]

    results: list[dict[str, Any]] = []
    pii_leaks: list[str] = []
    all_exact = True

    for label, qs, where_sql in slices:
        api_res = _api_json(base_url, f"/api/v1/cockpit/summary{qs}", token=token)
        sql_res = _independent_psql_kpis(compose_project, where_sql)
        exact = api_res["kpis"] == sql_res["kpis"] and api_res["total_events_scanned"] == sql_res["total_events"]
        if not exact:
            all_exact = False
        blob = json.dumps(api_res, ensure_ascii=False)
        if PHONE_RE.search(blob):
            pii_leaks.append(f"{label}:phone_regex")
        for bk in BANNED_PII_KEYS:
            if f'"{bk}"' in blob:
                pii_leaks.append(f"{label}:key_{bk}")
        results.append(
            {
                "slice": label,
                "events": sql_res["total_events"],
                "api_kpis": api_res["kpis"],
                "sql_kpis": sql_res["kpis"],
                "exact_100pct_match": exact,
            }
        )

    # Also verify llm_visible=false export contract on live container (AC 5)
    llm_exp = _api_json(base_url, "/api/v1/configs/llm-export")
    item_keys = {x["key"] for x in llm_exp.get("items", [])}
    forbidden_map = {x["key"]: x for x in llm_exp.get("forbidden_for_llm", [])}
    raw_llm_blob = json.dumps(llm_exp)
    llm_ok = (
        "internal_commission_floor" not in item_keys
        and "fraud_blacklist_rules" not in item_keys
        and "CONFIDENTIAL_BAND_B" not in raw_llm_blob
        and "RULE_SET_99_INTERNAL" not in raw_llm_blob
        and forbidden_map.get("internal_commission_floor", {}).get("forbid_send_to_llm") is True
        and forbidden_map.get("fraud_blacklist_rules", {}).get("forbid_send_to_llm") is True
    )

    report = {
        "base_url": base_url,
        "total_events_verified": results[0]["events"],
        "slices_checked": len(results),
        "all_7_kpis_exact_match": all_exact,
        "zero_pii_leaks": len(pii_leaks) == 0,
        "pii_leaks": pii_leaks,
        "llm_visible_false_stripped": llm_ok,
        "slices": results,
        "passed": all_exact and len(pii_leaks) == 0 and llm_ok and results[0]["events"] >= 10000,
    }
    out_file.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
