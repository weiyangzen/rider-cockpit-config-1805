"""FastAPI ASGI Application for Task 4 (#1805): Management Cockpit & Dual-Review Config Center."""

from __future__ import annotations

import csv
import io
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Response
from fastapi.middleware.cors import CORSMiddleware
from openpyxl import Workbook  # type: ignore[import-untyped]
from pydantic import BaseModel, ConfigDict, Field

TASK_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = TASK_ROOT.parents[1] if len(TASK_ROOT.parents) >= 2 else TASK_ROOT
for _p in (str(TASK_ROOT), str(REPO_ROOT / "platform")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from rider_contract_v1 import (  # noqa: E402
    StaffActor,
    StaffRole,
    create_ops_router,
    create_staff_jwt,
    require_staff_actor,
)

from backend_fastapi.repository import CockpitRepository  # noqa: E402


class StrictAggregateKPI(BaseModel):
    model_config = ConfigDict(extra="forbid")
    total_leads: int
    completed_enrollments: int
    booked_interviews: int
    completed_interviews: int
    hired_riders: int
    conversion_rate_pct: float
    ai_qa_pass_rate_pct: float


class CockpitSummaryResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    total_events_scanned: int
    kpis: StrictAggregateKPI
    panels: dict[str, Any]


class ConfigItemInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str = Field(..., min_length=2, max_length=64)
    value: Any
    llm_visible: bool = True
    description: str = Field(default="", max_length=200)


class ConfigDraftBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[ConfigItemInput] = Field(..., min_length=1, max_length=50)


def create_app(repo: CockpitRepository | None = None) -> FastAPI:
    db_url = os.getenv("DATABASE_URL") or None
    store = repo if repo is not None else CockpitRepository(database_url=db_url)

    app = FastAPI(
        title="骑手招聘管理驾驶舱与配置后台（任务 4 / #1805）",
        version="1.0.0",
        description="10,200 事件 7 大 KPI 零偏差聚合、零 PII 严格响应白名单、双人复核配置发布/Diff/回滚与水印导出。",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.state.repo = store
    app.include_router(create_ops_router("rider-cockpit-config"))

    @app.post("/api/v1/auth/demo-token", tags=["auth"])
    def issue_demo_token(persona: str = "author") -> dict[str, Any]:
        if persona == "reviewer":
            actor_id, name, emp, role = "staff_reviewer_02", "王复核", "EMP009", StaffRole.ADMIN
        else:
            actor_id, name, emp, role = "staff_author_01", "李总监", "EMP008", StaffRole.OPERATOR
        tok = create_staff_jwt(
            actor_id=actor_id,
            display_name=name,
            employee_no=emp,
            role=role,
            city_scope=("*",),
            station_scope=("*",),
        )
        return {
            "access_token": tok,
            "staff": {
                "actor_id": actor_id,
                "display_name": name,
                "employee_no": emp,
                "role": role.value,
                "watermark": f"{name} · {emp} · {datetime.now(UTC).date().isoformat()}",
            },
        }

    @app.get("/api/v1/cockpit/summary", response_model=CockpitSummaryResponse, tags=["cockpit"])
    def get_cockpit_summary(
        city: str | None = None,
        channel: str | None = None,
        station_id: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
        _actor: StaffActor = Depends(require_staff_actor),
    ) -> CockpitSummaryResponse:
        raw = store.query_kpis_and_panels(
            city=city, channel=channel, station_id=station_id, date_from=date_from, date_to=date_to
        )
        return CockpitSummaryResponse(**raw)

    @app.get("/api/v1/cockpit/export", tags=["cockpit"])
    def export_cockpit_report(
        fmt: str = "csv",
        city: str | None = None,
        channel: str | None = None,
        station_id: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
        actor: StaffActor = Depends(require_staff_actor),
    ) -> Response:
        data = store.query_kpis_and_panels(
            city=city, channel=channel, station_id=station_id, date_from=date_from, date_to=date_to
        )
        wm = f"{actor.display_name} · {actor.employee_no} · {datetime.now(UTC).date().isoformat()}"
        wm_header = f"{actor.employee_no} | {datetime.now(UTC).date().isoformat()}"
        channels = data["panels"]["channels"]
        store.record_export_audit(actor_id=actor.actor_id, fmt=fmt, watermark=wm, row_count=len(channels))

        if fmt == "xlsx":
            wb = Workbook()
            ws = wb.active
            assert ws is not None
            ws.title = "渠道聚合报表"
            ws.append([f"WATERMARK: {wm}"])
            ws.append(["渠道", "线索数", "入职数", "转化率(%)", "质检通过率(%)"])
            for c in channels:
                ws.append([c["channel"], c["leads"], c["hired"], c["conversion_rate_pct"], c["qa_pass_rate_pct"]])
            buf = io.BytesIO()
            wb.save(buf)
            return Response(
                content=buf.getvalue(),
                media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                headers={
                    "Content-Disposition": 'attachment; filename="cockpit_report.xlsx"',
                    "X-Export-Watermark": wm_header,
                },
            )

        sio = io.StringIO()
        writer = csv.writer(sio)
        writer.writerow([f"# WATERMARK: {wm}"])
        writer.writerow(["channel", "leads", "hired", "conversion_rate_pct", "qa_pass_rate_pct"])
        for c in channels:
            writer.writerow([c["channel"], c["leads"], c["hired"], c["conversion_rate_pct"], c["qa_pass_rate_pct"]])
        return Response(
            content=sio.getvalue().encode("utf-8-sig"),
            media_type="text/csv; charset=utf-8",
            headers={
                "Content-Disposition": 'attachment; filename="cockpit_report.csv"',
                "X-Export-Watermark": wm_header,
            },
        )

    @app.get("/api/v1/cockpit/export-audits", tags=["cockpit"])
    def list_export_audits(_actor: StaffActor = Depends(require_staff_actor)) -> dict[str, Any]:
        audits = store.list_export_audits()
        return {"count": len(audits), "audits": audits}

    @app.get("/api/v1/configs", tags=["config"])
    def list_configs(_actor: StaffActor = Depends(require_staff_actor)) -> dict[str, Any]:
        return {"configs": store.list_configs()}

    @app.get("/api/v1/configs/llm-export", tags=["config"])
    def get_llm_export() -> dict[str, Any]:
        return store.export_llm_visible_config()

    @app.post("/api/v1/configs/drafts", tags=["config"])
    def create_draft(body: ConfigDraftBody, actor: StaffActor = Depends(require_staff_actor)) -> dict[str, Any]:
        cfg = store.create_config_draft(author_id=actor.actor_id, items=[x.model_dump() for x in body.items])
        return {"config_id": cfg.config_id, "version": cfg.version, "state": cfg.state, "author_id": cfg.author_id}

    @app.get("/api/v1/configs/{config_id}/diff", tags=["config"])
    def get_diff(config_id: str, _actor: StaffActor = Depends(require_staff_actor)) -> dict[str, Any]:
        if store.get_config(config_id) is None:
            raise HTTPException(status_code=404, detail={"code": "CONFIG_NOT_FOUND", "message": "配置版本不存在"})
        return {"config_id": config_id, "diffs": store.diff_against_active(config_id)}

    @app.post("/api/v1/configs/{config_id}/approve", tags=["config"])
    def approve_config(config_id: str, actor: StaffActor = Depends(require_staff_actor)) -> dict[str, Any]:
        if store.get_config(config_id) is None:
            raise HTTPException(status_code=404, detail={"code": "CONFIG_NOT_FOUND", "message": "配置版本不存在"})
        try:
            pub = store.approve_and_publish(config_id=config_id, approver_id=actor.actor_id)
            return {
                "config_id": pub.config_id,
                "version": pub.version,
                "state": pub.state,
                "approver_id": pub.approver_id,
                "task1_sync_receipt": pub.task1_sync_receipt,
            }
        except PermissionError as exc:
            raise HTTPException(
                status_code=403, detail={"code": "SEPARATION_OF_DUTIES_VIOLATION", "message": str(exc)}
            ) from exc
        except ValueError as exc:
            raise HTTPException(status_code=409, detail={"code": "INVALID_CONFIG_STATE", "message": str(exc)}) from exc

    @app.post("/api/v1/configs/rollback", tags=["config"])
    def rollback_config(actor: StaffActor = Depends(require_staff_actor)) -> dict[str, Any]:
        try:
            return store.rollback_active(actor_id=actor.actor_id)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail={"code": "NO_ROLLBACK_TARGET", "message": str(exc)}) from exc

    return app


app = create_app()
