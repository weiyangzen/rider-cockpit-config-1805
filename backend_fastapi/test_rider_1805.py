"""Unit & Contract Tests for Task 4 (#1805): Cockpit 10k Parity, Zero-PII, Dual-Review & Export."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from fastapi.testclient import TestClient

TASK_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = TASK_ROOT.parents[1] if len(TASK_ROOT.parents) >= 2 else TASK_ROOT
for _p in (str(TASK_ROOT), str(REPO_ROOT / "platform")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from backend_fastapi.app import create_app  # noqa: E402
from backend_fastapi.repository import CockpitRepository  # noqa: E402


def _hdr(client: TestClient, persona: str = "author") -> dict[str, str]:
    tok = client.post(f"/api/v1/auth/demo-token?persona={persona}").json()["access_token"]
    return {"Authorization": f"Bearer {tok}"}


def test_ac1_ac2_10200_events_and_zero_pii_response_fuzz() -> None:
    repo = CockpitRepository(database_url=None)
    client = TestClient(create_app(repo))
    hdr = _hdr(client)

    permutations = [
        "",
        "?city=shanghai",
        "?channel=boss_zhipin",
        "?station_id=st_sh_pd_01",
        "?date_from=2026-12-03&date_to=2026-12-10",
        "?city=hangzhou&channel=kuaishou_ad",
    ]
    phone_re = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
    banned_keys = {"phone", "phone_plain", "id_card", "bank_card", "address", "candidate_name"}

    for qs in permutations:
        r = client.get(f"/api/v1/cockpit/summary{qs}", headers=hdr)
        assert r.status_code == 200
        body = r.json()
        if qs == "":
            assert body["total_events_scanned"] == 10200
        blob = json.dumps(body, ensure_ascii=False)
        assert not phone_re.search(blob), f"Phone PII leaked in {qs}"
        for bk in banned_keys:
            assert f'"{bk}"' not in blob, f"Banned PII key {bk} leaked in {qs}"


def test_ac4_ac5_dual_review_separation_diff_rollback_and_llm_visible_contract() -> None:
    repo = CockpitRepository(database_url=None)
    client = TestClient(create_app(repo))
    author_hdr = _hdr(client, "author")
    reviewer_hdr = _hdr(client, "reviewer")

    draft_items = [
        {"key": "policy_version", "value": "v2027.01", "llm_visible": True, "description": "新年度政策版本"},
        {"key": "min_age_years", "value": 18, "llm_visible": True, "description": "法定年龄"},
        {"key": "internal_commission_floor", "value": "SECRET_99", "llm_visible": False, "description": "禁止入模"},
    ]
    d_res = client.post("/api/v1/configs/drafts", headers=author_hdr, json={"items": draft_items})
    assert d_res.status_code == 200
    cid = d_res.json()["config_id"]

    # Diff must show changed keys
    diff = client.get(f"/api/v1/configs/{cid}/diff", headers=author_hdr).json()
    assert any(x["key"] == "policy_version" and x["after"] == "v2027.01" for x in diff["diffs"])

    # Same author attempting self-approval MUST fail 403!
    r_self = client.post(f"/api/v1/configs/{cid}/approve", headers=author_hdr)
    assert r_self.status_code == 403

    # Independent second reviewer approves -> published + Task 1 notified!
    r_pub = client.post(f"/api/v1/configs/{cid}/approve", headers=reviewer_hdr)
    assert r_pub.status_code == 200
    assert r_pub.json()["task1_sync_receipt"]["notified"] is True

    # AC 5: llm_visible=false keys MUST NEVER appear in items/values and MUST be explicitly marked forbid_send_to_llm
    llm_exp = client.get("/api/v1/configs/llm-export").json()
    exported_keys = {x["key"] for x in llm_exp["items"]}
    assert "policy_version" in exported_keys
    assert "internal_commission_floor" not in exported_keys
    assert "SECRET_99" not in json.dumps(llm_exp)
    forbidden_map = {x["key"]: x for x in llm_exp["forbidden_for_llm"]}
    assert "internal_commission_floor" in forbidden_map
    assert forbidden_map["internal_commission_floor"]["llm_visible"] is False
    assert forbidden_map["internal_commission_floor"]["forbid_send_to_llm"] is True
    assert forbidden_map["internal_commission_floor"]["send_to_llm"] == "FORBIDDEN"
    assert "value" not in forbidden_map["internal_commission_floor"]

    # 1-click rollback restores v1 + notifies Task 1!
    rb = client.post("/api/v1/configs/rollback", headers=reviewer_hdr)
    assert rb.status_code == 200
    assert rb.json()["active_config_id"] == "cfg_v1_init"
    assert rb.json()["task1_sync_receipt"]["notified"] is True


def test_ac6_watermarked_csv_and_xlsx_export_with_audit() -> None:
    repo = CockpitRepository(database_url=None)
    client = TestClient(create_app(repo))
    hdr = _hdr(client)

    r_csv = client.get("/api/v1/cockpit/export?fmt=csv", headers=hdr)
    assert r_csv.status_code == 200
    assert "WATERMARK:" in r_csv.text and "EMP008" in r_csv.text

    r_xlsx = client.get("/api/v1/cockpit/export?fmt=xlsx", headers=hdr)
    assert r_xlsx.status_code == 200
    assert r_xlsx.content[:2] == b"PK"  # Valid ZIP/XLSX container
    assert "EMP008" in r_xlsx.headers.get("X-Export-Watermark", "")

    audits = client.get("/api/v1/cockpit/export-audits", headers=hdr).json()
    assert audits["count"] == 2
