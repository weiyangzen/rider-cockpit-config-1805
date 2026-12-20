# 骑手招聘管理驾驶舱与配置后台（任务 4 / `#1805`）

严格遵循《共用接口契约 v1》的聚合分析管理驾驶舱与双人复核配置中心（FastAPI + PostgreSQL 16 + React 18 + TypeScript + Ant Design 5 + ECharts）。

## 核心验收能力（AC 0..7 全覆盖）

- **AC 0 一键启动**：`docker compose up --build` 拉起 PostgreSQL 16 + 非 root FastAPI + Nginx Ant Design 5 + ECharts 驾驶舱（端口 `28050`）。
- **AC 1 10,200 事件独立 SQL 100% 精确对账**：自动灌入 `10,200` 条无 PII 合成招聘事件；独立脚本 `e2e_and_parity/verify_10k_sql_parity.py` 直查 PG16 核验 7 大核心 KPI（含全量与 4 维组合筛选），达成 `100.0%` 精确一致。
- **AC 2 零 PII 聚合接口白名单**：Pydantic `extra="forbid"` 纯聚合模型 + 自动化递归 Fuzzer 扫描全参数组合，零手机号、零姓名、零证件字段泄露。
- **AC 3 5 块可视化面板 × 4 维 URL 同步筛选**：漏斗图、并发容量曲线（含 `80` 容量基准线）、渠道转化表、站点缺口进度与 AI 质检汇总，全部联动城市/渠道/站点/日期 4 维筛选。
- **AC 4 双人复核配置发布、版本 Diff 与一键回滚**：服务端强制 `approver_id != author_id`（自批返回 `403`），支持字段级 Diff、发布通知任务 1 回执与一键回滚。
- **AC 5 `大模型可见 = 否` 导出给任务 1 契约**：`GET /api/v1/configs/llm-export` 将 `llm_visible=false` 字段值严格剥离出 `items`，同时在 `forbidden_for_llm` 清单中显式标记 `llm_visible: false` 与 `forbid_send_to_llm: true`（`send_to_llm: "FORBIDDEN"`、`value_omitted: true`），并由契约测试断言覆盖。
- **AC 6 带水印 CSV/Excel 导出与审计落库**：支持带 `姓名 · 工号 · 日期` 水印头的 CSV 与 `.xlsx` 导出并记录导出审计台账。
- **AC 7 OpenAPI 3.1、单测全绿与 VERIFICATION_RECORD**：随仓提供全套实测证据与 1440px 驾驶舱截图。

## 许可证

**All Rights Reserved + No Claude Exclusion**（`LicenseRef-All-Rights-Reserved-No-Claude`）— 详见 [`LICENSE`](LICENSE)。保留所有权利，且排除 Anthropic, PBC、Claude、Claude Code 及相关爬虫与代理（第三方/上游文件仍受原协议约束）。
