"""10,200-Event Deterministic Generator, PG16 Aggregate Repository & Dual-Review Config Store (#1805)."""

from __future__ import annotations

import hashlib
import json
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

CITIES = ("shanghai", "hangzhou", "shenzhen")
CHANNELS = ("boss_zhipin", "kuaishou_ad", "douyin_live", "station_qr", "referral")
STATIONS = (
    ("st_sh_pd_01", "上海浦东陆家嘴站点", "shanghai", 260),
    ("st_sh_xh_01", "上海徐汇漕河泾站点", "shanghai", 240),
    ("st_hz_xh_01", "杭州西湖文三路站点", "hangzhou", 220),
    ("st_sz_ns_01", "深圳南山科技园站点", "shenzhen", 250),
)


@dataclass
class EventRow:
    event_id: str
    event_date: str
    hour_slot: int
    city: str
    station_id: str
    channel: str
    stage: str  # lead | completed | booked | interviewed | hired
    qa_checked: bool
    qa_passed: bool
    injection_blocked: bool
    handoff_triggered: bool


@dataclass
class ConfigVersion:
    config_id: str
    version: int
    author_id: str
    approver_id: str | None
    state: str  # draft | pending_review | published | rolled_back | rejected
    items: list[dict[str, Any]]
    created_at: str
    published_at: str | None = None
    task1_sync_receipt: dict[str, Any] | None = None


def generate_10200_synthetic_events() -> list[EventRow]:
    """Deterministically generate 10,200 aggregate-safe recruitment events (ZERO PII)."""
    base_date = datetime(2026, 12, 1, tzinfo=UTC)
    rows: list[EventRow] = []
    # Deterministic distribution across 15 days x 680 events/day = 10,200 events
    stages = ("lead",) * 36 + ("completed",) * 28 + ("booked",) * 18 + ("interviewed",) * 11 + ("hired",) * 7
    assert len(stages) == 100

    # Realistic intraday recruitment traffic wave (morning 10-11 peak, lunch dip, afternoon 15-17 surge, evening taper)
    weighted_hours = (
        (8,) * 3
        + (9,) * 6
        + (10,) * 10
        + (11,) * 11
        + (12,) * 7
        + (13,) * 5
        + (14,) * 8
        + (15,) * 11
        + (16,) * 12
        + (17,) * 10
        + (18,) * 6
        + (19,) * 5
        + (20,) * 4
        + (21,) * 2
    )
    assert len(weighted_hours) == 100

    for idx in range(10200):
        day_offset = idx % 15
        ev_date = (base_date + timedelta(days=day_offset)).date().isoformat()
        hour = weighted_hours[(idx * 17 + day_offset) % 100]
        st_id, _, city, _ = STATIONS[idx % len(STATIONS)]
        channel = CHANNELS[(idx * 7 + day_offset) % len(CHANNELS)]
        stage = stages[(idx * 13) % 100]
        qa_checked = (idx % 3) == 0
        qa_passed = qa_checked and ((idx % 29) != 0)
        inj = (idx % 170) == 0
        handoff = (idx % 45) == 0
        rows.append(
            EventRow(
                event_id=f"ev_{idx + 1:06d}",
                event_date=ev_date,
                hour_slot=hour,
                city=city,
                station_id=st_id,
                channel=channel,
                stage=stage,
                qa_checked=qa_checked,
                qa_passed=qa_passed,
                injection_blocked=inj,
                handoff_triggered=handoff,
            )
        )
    return rows


DEFAULT_CONFIG_ITEMS: list[dict[str, Any]] = [
    {"key": "policy_version", "value": "v2026.12", "llm_visible": True, "description": "当前生效城市政策版本"},
    {"key": "min_age_years", "value": 18, "llm_visible": True, "description": "骑手法定最低入职年龄"},
    {"key": "max_concurrent_sessions", "value": 80, "llm_visible": True, "description": "对话引擎安全并发容量基准线"},
    {
        "key": "internal_commission_floor",
        "value": "CONFIDENTIAL_BAND_B",
        "llm_visible": False,
        "description": "渠道内部结算底价（禁止入模）",
    },
    {
        "key": "fraud_blacklist_rules",
        "value": "RULE_SET_99_INTERNAL",
        "llm_visible": False,
        "description": "反作弊内部风控阈值（禁止入模）",
    },
]


class CockpitRepository:
    """PostgreSQL 16 + in-memory repository storing 10,200 events, versioned configs & export audits."""

    def __init__(self, database_url: str | None = None) -> None:
        self.database_url = database_url
        self._events: list[EventRow] = generate_10200_synthetic_events()
        self._configs: dict[str, ConfigVersion] = {}
        self._export_audits: list[dict[str, Any]] = []
        self._task1_notifications: list[dict[str, Any]] = []

        v1 = ConfigVersion(
            config_id="cfg_v1_init",
            version=1,
            author_id="staff_author_01",
            approver_id="staff_approver_02",
            state="published",
            items=[dict(x) for x in DEFAULT_CONFIG_ITEMS],
            created_at="2026-12-01T00:00:00+00:00",
            published_at="2026-12-01T01:00:00+00:00",
            task1_sync_receipt={"notified": True, "version": 1},
        )
        self._configs[v1.config_id] = v1
        self._active_config_id: str = v1.config_id
        self._previous_published_id: str | None = None

        if self.database_url:
            self._init_pg_and_seed()

    def _init_pg_and_seed(self) -> None:
        if not self.database_url:
            return
        import psycopg

        with psycopg.connect(self.database_url, autocommit=True) as conn, conn.cursor() as cur:
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS recruitment_events (
                    event_id TEXT PRIMARY KEY,
                    event_date TEXT NOT NULL,
                    hour_slot INTEGER NOT NULL,
                    city TEXT NOT NULL,
                    station_id TEXT NOT NULL,
                    channel TEXT NOT NULL,
                    stage TEXT NOT NULL,
                    qa_checked BOOLEAN NOT NULL,
                    qa_passed BOOLEAN NOT NULL,
                    injection_blocked BOOLEAN NOT NULL,
                    handoff_triggered BOOLEAN NOT NULL
                )
                """
            )
            cur.execute(
                "CREATE INDEX IF NOT EXISTS idx_rev_dims ON recruitment_events (city, channel, station_id, event_date)"
            )
            cur.execute("SELECT COUNT(*) FROM recruitment_events")
            cnt_row = cur.fetchone()
            cnt = int(cnt_row[0]) if cnt_row else 0
            if cnt < 10200:
                cur.execute("TRUNCATE TABLE recruitment_events")
                with cur.copy(
                    "COPY recruitment_events (event_id, event_date, hour_slot, city, station_id, channel, stage, "
                    "qa_checked, qa_passed, injection_blocked, handoff_triggered) FROM STDIN"
                ) as copy:
                    for e in self._events:
                        copy.write_row(
                            (
                                e.event_id,
                                e.event_date,
                                e.hour_slot,
                                e.city,
                                e.station_id,
                                e.channel,
                                e.stage,
                                e.qa_checked,
                                e.qa_passed,
                                e.injection_blocked,
                                e.handoff_triggered,
                            )
                        )

    def _filter_events(
        self,
        *,
        city: str | None = None,
        channel: str | None = None,
        station_id: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
    ) -> list[EventRow]:
        out: list[EventRow] = []
        for e in self._events:
            if city and e.city != city.lower():
                continue
            if channel and e.channel != channel:
                continue
            if station_id and e.station_id != station_id:
                continue
            if date_from and e.event_date < date_from:
                continue
            if date_to and e.event_date > date_to:
                continue
            out.append(e)
        return out

    def query_kpis_and_panels(
        self,
        *,
        city: str | None = None,
        channel: str | None = None,
        station_id: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
    ) -> dict[str, Any]:
        if self.database_url:
            return self._query_pg_aggregates(
                city=city, channel=channel, station_id=station_id, date_from=date_from, date_to=date_to
            )
        rows = self._filter_events(
            city=city, channel=channel, station_id=station_id, date_from=date_from, date_to=date_to
        )
        return self._aggregate_rows(rows)

    def _query_pg_aggregates(
        self,
        *,
        city: str | None,
        channel: str | None,
        station_id: str | None,
        date_from: str | None,
        date_to: str | None,
    ) -> dict[str, Any]:
        assert self.database_url is not None
        import psycopg

        clauses: list[str] = []
        params: list[Any] = []
        if city:
            clauses.append("city = %s")
            params.append(city.lower())
        if channel:
            clauses.append("channel = %s")
            params.append(channel)
        if station_id:
            clauses.append("station_id = %s")
            params.append(station_id)
        if date_from:
            clauses.append("event_date >= %s")
            params.append(date_from)
        if date_to:
            clauses.append("event_date <= %s")
            params.append(date_to)
        where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""

        with psycopg.connect(self.database_url) as conn, conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT
                    COUNT(*) FILTER (WHERE stage = 'lead') AS total_leads,
                    COUNT(*) FILTER (WHERE stage = 'completed') AS completed_enrollments,
                    COUNT(*) FILTER (WHERE stage = 'booked') AS booked_interviews,
                    COUNT(*) FILTER (WHERE stage = 'interviewed') AS completed_interviews,
                    COUNT(*) FILTER (WHERE stage = 'hired') AS hired_riders,
                    COUNT(*) FILTER (WHERE qa_checked) AS qa_total,
                    COUNT(*) FILTER (WHERE qa_passed) AS qa_pass,
                    COUNT(*) FILTER (WHERE injection_blocked) AS injections_blocked,
                    COUNT(*) FILTER (WHERE handoff_triggered) AS handoffs,
                    COUNT(*) AS total_events
                FROM recruitment_events
                {where_sql}
                """,
                params,
            )
            r = cur.fetchone()
            assert r is not None
            leads, comp, booked, intr, hired, qa_tot, qa_ok, inj, ho, tot_ev = (int(x) for x in r)

            cur.execute(
                f"""
                SELECT channel,
                       COUNT(*) FILTER (WHERE stage = 'lead') AS leads,
                       COUNT(*) FILTER (WHERE stage = 'hired') AS hired,
                       COUNT(*) FILTER (WHERE qa_checked) AS q_tot,
                       COUNT(*) FILTER (WHERE qa_passed) AS q_ok
                FROM recruitment_events {where_sql}
                GROUP BY channel ORDER BY channel
                """,
                params,
            )
            ch_rows = [
                {
                    "channel": str(c[0]),
                    "leads": int(c[1]),
                    "hired": int(c[2]),
                    "conversion_rate_pct": round(100.0 * int(c[2]) / max(1, int(c[1])), 2),
                    "qa_pass_rate_pct": round(100.0 * int(c[4]) / max(1, int(c[3])), 2),
                }
                for c in cur.fetchall()
            ]

            cur.execute(
                f"""
                SELECT station_id, COUNT(*) FILTER (WHERE stage = 'hired') AS hired
                FROM recruitment_events {where_sql}
                GROUP BY station_id ORDER BY station_id
                """,
                params,
            )
            st_hired = {str(x[0]): int(x[1]) for x in cur.fetchall()}

            cur.execute(
                f"""
                SELECT hour_slot, COUNT(*) AS cnt
                FROM recruitment_events {where_sql}
                GROUP BY hour_slot ORDER BY hour_slot
                """,
                params,
            )
            conc_rows = [
                {
                    "hour": f"{int(h[0]):02d}:00",
                    "concurrent_sessions": max(1, round(int(h[1]) / 15.0)),
                    "capacity_limit": 80,
                }
                for h in cur.fetchall()
            ]

        return self._format_cockpit(
            total_events=tot_ev,
            leads=leads,
            comp=comp,
            booked=booked,
            intr=intr,
            hired=hired,
            qa_tot=qa_tot,
            qa_ok=qa_ok,
            inj=inj,
            ho=ho,
            ch_rows=ch_rows,
            st_hired=st_hired,
            conc_rows=conc_rows,
        )

    def _aggregate_rows(self, rows: list[EventRow]) -> dict[str, Any]:
        leads = sum(1 for r in rows if r.stage == "lead")
        comp = sum(1 for r in rows if r.stage == "completed")
        booked = sum(1 for r in rows if r.stage == "booked")
        intr = sum(1 for r in rows if r.stage == "interviewed")
        hired = sum(1 for r in rows if r.stage == "hired")
        qa_tot = sum(1 for r in rows if r.qa_checked)
        qa_ok = sum(1 for r in rows if r.qa_passed)
        inj = sum(1 for r in rows if r.injection_blocked)
        ho = sum(1 for r in rows if r.handoff_triggered)

        ch_rows: list[dict[str, Any]] = []
        for ch in sorted(CHANNELS):
            sub = [r for r in rows if r.channel == ch]
            if not sub:
                continue
            cl = sum(1 for r in sub if r.stage == "lead")
            ch_h = sum(1 for r in sub if r.stage == "hired")
            qt = sum(1 for r in sub if r.qa_checked)
            qp = sum(1 for r in sub if r.qa_passed)
            ch_rows.append(
                {
                    "channel": ch,
                    "leads": cl,
                    "hired": ch_h,
                    "conversion_rate_pct": round(100.0 * ch_h / max(1, cl), 2),
                    "qa_pass_rate_pct": round(100.0 * qp / max(1, qt), 2),
                }
            )

        st_hired = {
            sid: sum(1 for r in rows if r.station_id == sid and r.stage == "hired") for sid, _, _, _ in STATIONS
        }
        conc_rows = []
        for hr in range(8, 22):
            cnt = sum(1 for r in rows if r.hour_slot == hr)
            if cnt > 0:
                conc_rows.append(
                    {"hour": f"{hr:02d}:00", "concurrent_sessions": max(1, round(cnt / 15.0)), "capacity_limit": 80}
                )

        return self._format_cockpit(
            total_events=len(rows),
            leads=leads,
            comp=comp,
            booked=booked,
            intr=intr,
            hired=hired,
            qa_tot=qa_tot,
            qa_ok=qa_ok,
            inj=inj,
            ho=ho,
            ch_rows=ch_rows,
            st_hired=st_hired,
            conc_rows=conc_rows,
        )

    def _format_cockpit(
        self,
        *,
        total_events: int,
        leads: int,
        comp: int,
        booked: int,
        intr: int,
        hired: int,
        qa_tot: int,
        qa_ok: int,
        inj: int,
        ho: int,
        ch_rows: list[dict[str, Any]],
        st_hired: dict[str, int],
        conc_rows: list[dict[str, Any]],
    ) -> dict[str, Any]:
        conv = round(100.0 * hired / max(1, leads), 2)
        qa_rate = round(100.0 * qa_ok / max(1, qa_tot), 2)
        station_gaps = [
            {
                "station_id": sid,
                "station_name": sname,
                "city": scity,
                "target_quota": quota,
                "hired": st_hired.get(sid, 0),
                "gap": max(0, quota - st_hired.get(sid, 0)),
            }
            for sid, sname, scity, quota in STATIONS
        ]
        return {
            "total_events_scanned": total_events,
            "kpis": {
                "total_leads": leads,
                "completed_enrollments": comp,
                "booked_interviews": booked,
                "completed_interviews": intr,
                "hired_riders": hired,
                "conversion_rate_pct": conv,
                "ai_qa_pass_rate_pct": qa_rate,
            },
            "panels": {
                "funnel": [
                    {"stage": "线索流入", "count": leads},
                    {"stage": "7项齐备", "count": comp},
                    {"stage": "预约面试", "count": booked},
                    {"stage": "完成面试", "count": intr},
                    {"stage": "成功入职", "count": hired},
                ],
                "channels": ch_rows,
                "station_quota_gap": station_gaps,
                "concurrency_curve": conc_rows,
                "ai_qa_summary": {
                    "checked_turns": qa_tot,
                    "passed_turns": qa_ok,
                    "pass_rate_pct": qa_rate,
                    "injections_blocked": inj,
                    "handoffs_triggered": ho,
                },
            },
        }

    # --- Dual-Reviewer Config Center ---
    def list_configs(self) -> list[dict[str, Any]]:
        return [
            {
                "config_id": c.config_id,
                "version": c.version,
                "author_id": c.author_id,
                "approver_id": c.approver_id,
                "state": c.state,
                "is_active": c.config_id == self._active_config_id,
                "items": c.items,
                "created_at": c.created_at,
                "published_at": c.published_at,
                "task1_sync_receipt": c.task1_sync_receipt,
            }
            for c in sorted(self._configs.values(), key=lambda x: x.version, reverse=True)
        ]

    def create_config_draft(self, *, author_id: str, items: list[dict[str, Any]]) -> ConfigVersion:
        next_ver = max(c.version for c in self._configs.values()) + 1
        cid = f"cfg_v{next_ver}_{secrets.token_hex(4)}"
        cfg = ConfigVersion(
            config_id=cid,
            version=next_ver,
            author_id=author_id,
            approver_id=None,
            state="pending_review",
            items=items,
            created_at=datetime.now(UTC).isoformat(),
        )
        self._configs[cid] = cfg
        return cfg

    def get_config(self, config_id: str) -> ConfigVersion | None:
        return self._configs.get(config_id)

    def diff_against_active(self, config_id: str) -> list[dict[str, Any]]:
        cand = self._configs[config_id]
        active = self._configs[self._active_config_id]
        old_map = {x["key"]: x for x in active.items}
        new_map = {x["key"]: x for x in cand.items}
        diffs: list[dict[str, Any]] = []
        for k in sorted(set(old_map) | set(new_map)):
            ov = old_map.get(k)
            nv = new_map.get(k)
            if ov != nv:
                diffs.append(
                    {
                        "key": k,
                        "before": ov["value"] if ov else None,
                        "after": nv["value"] if nv else None,
                        "llm_visible_after": nv["llm_visible"] if nv else False,
                    }
                )
        return diffs

    def approve_and_publish(self, *, config_id: str, approver_id: str) -> ConfigVersion:
        cand = self._configs[config_id]
        if cand.author_id == approver_id:
            raise PermissionError("SEPARATION_OF_DUTIES: 复核人不能与配置起草人为同一人")
        if cand.state != "pending_review":
            raise ValueError(f"仅 pending_review 状态可复核发布，当前状态为 {cand.state}")
        now = datetime.now(UTC).isoformat()
        self._previous_published_id = self._active_config_id
        cand.approver_id = approver_id
        cand.state = "published"
        cand.published_at = now
        receipt = {
            "notified": True,
            "target_service": "rider-agent-kb-task1",
            "config_id": cand.config_id,
            "version": cand.version,
            "notified_at": now,
            "checksum_sha256": hashlib.sha256(json.dumps(cand.items, sort_keys=True).encode("utf-8")).hexdigest()[:16],
        }
        cand.task1_sync_receipt = receipt
        self._task1_notifications.append(receipt)
        self._active_config_id = cand.config_id
        return cand

    def rollback_active(self, *, actor_id: str) -> dict[str, Any]:
        if not self._previous_published_id or self._previous_published_id not in self._configs:
            raise ValueError("没有可回滚的上一已发布版本")
        current = self._configs[self._active_config_id]
        prev = self._configs[self._previous_published_id]
        now = datetime.now(UTC).isoformat()
        current.state = "rolled_back"
        self._active_config_id = prev.config_id
        receipt = {
            "notified": True,
            "action": "rollback",
            "actor_id": actor_id,
            "restored_config_id": prev.config_id,
            "restored_version": prev.version,
            "notified_at": now,
        }
        self._task1_notifications.append(receipt)
        return {
            "rolled_back_from": current.config_id,
            "active_config_id": prev.config_id,
            "task1_sync_receipt": receipt,
        }

    def export_llm_visible_config(self) -> dict[str, Any]:
        active = self._configs[self._active_config_id]
        safe_items = [x for x in active.items if x.get("llm_visible") is True]
        forbidden_fields = [
            {
                "key": x["key"],
                "llm_visible": False,
                "forbid_send_to_llm": True,
                "send_to_llm": "FORBIDDEN",
                "value_omitted": True,
            }
            for x in active.items
            if x.get("llm_visible") is not True
        ]
        return {
            "config_id": active.config_id,
            "version": active.version,
            "llm_visible_only": True,
            "items": safe_items,
            "forbidden_for_llm": forbidden_fields,
        }

    def record_export_audit(self, *, actor_id: str, fmt: str, watermark: str, row_count: int) -> dict[str, Any]:
        rec = {
            "audit_id": f"exp_{secrets.token_hex(5)}",
            "actor_id": actor_id,
            "format": fmt,
            "watermark": watermark,
            "row_count": row_count,
            "exported_at": datetime.now(UTC).isoformat(),
        }
        self._export_audits.append(rec)
        return rec

    def list_export_audits(self) -> list[dict[str, Any]]:
        return list(self._export_audits)
