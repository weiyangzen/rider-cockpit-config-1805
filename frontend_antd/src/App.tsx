import React, { useCallback, useEffect, useRef, useState } from "react";
import * as echarts from "echarts";
import {
  Button,
  Card,
  ConfigProvider,
  Input,
  Layout,
  Menu,
  Modal,
  Progress,
  Segmented,
  Select,
  Space,
  Statistic,
  Switch,
  Table,
  Tag,
  Typography,
  message,
} from "antd";
import zhCN from "antd/locale/zh_CN";

const { Sider, Content } = Layout;

interface CockpitData {
  total_events_scanned: number;
  kpis: {
    total_leads: number;
    completed_enrollments: number;
    booked_interviews: number;
    completed_interviews: number;
    hired_riders: number;
    conversion_rate_pct: number;
    ai_qa_pass_rate_pct: number;
  };
  panels: {
    funnel: Array<{ stage: string; count: number }>;
    channels: Array<{
      channel: string;
      leads: number;
      hired: number;
      conversion_rate_pct: number;
      qa_pass_rate_pct: number;
    }>;
    station_quota_gap: Array<{
      station_id: string;
      station_name: string;
      city: string;
      target_quota: number;
      hired: number;
      gap: number;
    }>;
    concurrency_curve: Array<{ hour: string; concurrent_sessions: number; capacity_limit: number }>;
    ai_qa_summary: {
      checked_turns: number;
      passed_turns: number;
      pass_rate_pct: number;
      injections_blocked: number;
      handoffs_triggered: number;
    };
  };
}

interface ConfigRecord {
  config_id: string;
  version: number;
  author_id: string;
  approver_id: string | null;
  state: string;
  is_active: boolean;
  items: Array<{ key: string; value: unknown; llm_visible: boolean; description: string }>;
  created_at: string;
  published_at: string | null;
}

const ANTD_THEME = {
  token: {
    colorPrimary: "#0f766e",
    colorInfo: "#0f766e",
    colorBgLayout: "#f8fafc",
    colorBgContainer: "#ffffff",
    colorBorderSecondary: "#e2e8f0",
    borderRadius: 6,
    fontSize: 13,
  },
  components: {
    Table: {
      cellPaddingBlockSM: 8,
      headerBg: "#f8fafc",
      headerColor: "#475569",
    },
  },
};

function EChartBox({ option, height = 230 }: { option: echarts.EChartsOption; height?: number }): React.ReactElement {
  const ref = useRef<HTMLDivElement | null>(null);
  useEffect(() => {
    if (!ref.current) return;
    const inst = echarts.init(ref.current);
    inst.setOption(option);
    const onResize = () => inst.resize();
    window.addEventListener("resize", onResize);
    return () => {
      window.removeEventListener("resize", onResize);
      inst.dispose();
    };
  }, [option]);
  return <div ref={ref} style={{ width: "100%", height }} />;
}

export function App(): React.ReactElement {
  const [persona, setPersona] = useState<"author" | "reviewer">("author");
  const [token, setToken] = useState<string>("");
  const [watermark, setWatermark] = useState<string>("李总监 · EMP008 · 2026-12-15");
  const [navKey, setNavKey] = useState<string>("cockpit");

  const qsInit = new URLSearchParams(window.location.search);
  const [city, setCity] = useState<string>(qsInit.get("city") || "");
  const [channel, setChannel] = useState<string>(qsInit.get("channel") || "");
  const [stationId, setStationId] = useState<string>(qsInit.get("station_id") || "");
  const [dateRange, setDateRange] = useState<string>(qsInit.get("date_from") || "");

  const [summary, setSummary] = useState<CockpitData | null>(null);
  const [configs, setConfigs] = useState<ConfigRecord[]>([]);
  const [audits, setAudits] = useState<Array<Record<string, unknown>>>([]);

  const [draftOpen, setDraftOpen] = useState<boolean>(false);
  const [draftPolicyVer, setDraftPolicyVer] = useState<string>("v2027.01");
  const [draftSecretVisible, setDraftSecretVisible] = useState<boolean>(false);
  const [diffRows, setDiffRows] = useState<Array<{ key: string; before: unknown; after: unknown }> | null>(null);

  const syncUrl = useCallback((c: string, ch: string, st: string, df: string) => {
    const next = new URLSearchParams();
    if (c) next.set("city", c);
    if (ch) next.set("channel", ch);
    if (st) next.set("station_id", st);
    if (df) next.set("date_from", df);
    const s = next.toString();
    window.history.replaceState(null, "", s ? `?${s}` : window.location.pathname);
  }, []);

  useEffect(() => {
    fetch(`/api/v1/auth/demo-token?persona=${persona}`, { method: "POST" })
      .then((r) => r.json())
      .then((d: { access_token: string; staff: { watermark: string } }) => {
        setToken(d.access_token);
        if (d.staff?.watermark) setWatermark(d.staff.watermark);
      })
      .catch(() => message.error("身份令牌获取失败"));
  }, [persona]);

  const apiFetch = useCallback(
    async <T,>(url: string, init?: RequestInit): Promise<T> => {
      const resp = await fetch(url, {
        ...init,
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${token}`,
          ...(init?.headers || {}),
        },
      });
      if (!resp.ok) {
        const err = await resp.json().catch(() => ({}));
        throw new Error(err?.detail?.message || `HTTP ${resp.status}`);
      }
      return (await resp.json()) as T;
    },
    [token]
  );

  const loadData = useCallback(async () => {
    if (!token) return;
    const qs = new URLSearchParams();
    if (city) qs.set("city", city);
    if (channel) qs.set("channel", channel);
    if (stationId) qs.set("station_id", stationId);
    if (dateRange) qs.set("date_from", dateRange);
    const [sumData, cfgData, audData] = await Promise.all([
      apiFetch<CockpitData>(`/api/v1/cockpit/summary?${qs.toString()}`),
      apiFetch<{ configs: ConfigRecord[] }>("/api/v1/configs"),
      apiFetch<{ audits: Array<Record<string, unknown>> }>("/api/v1/cockpit/export-audits"),
    ]);
    setSummary(sumData);
    setConfigs(cfgData.configs);
    setAudits(audData.audits);
  }, [apiFetch, channel, city, dateRange, stationId, token]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  const handleExport = async (fmt: "csv" | "xlsx") => {
    const resp = await fetch(`/api/v1/cockpit/export?fmt=${fmt}`, {
      headers: { Authorization: `Bearer ${token}` },
    });
    if (!resp.ok) {
      message.error("导出失败");
      return;
    }
    const blob = await resp.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `cockpit_report.${fmt}`;
    a.click();
    URL.revokeObjectURL(url);
    message.success(`已导出带水印 ${fmt.toUpperCase()} 报表并记录审计日志`);
    loadData();
  };

  const handleCreateDraft = async () => {
    await apiFetch("/api/v1/configs/drafts", {
      method: "POST",
      body: JSON.stringify({
        items: [
          { key: "policy_version", value: draftPolicyVer, llm_visible: true, description: "生效政策版本" },
          { key: "min_age_years", value: 18, llm_visible: true, description: "法定最低年龄" },
          { key: "max_concurrent_sessions", value: 90, llm_visible: true, description: "并发容量基准线" },
          {
            key: "internal_commission_floor",
            value: "CONFIDENTIAL_BAND_B",
            llm_visible: draftSecretVisible,
            description: "内部结算底价",
          },
        ],
      }),
    });
    message.success("配置草稿已提交待第二人复核");
    setDraftOpen(false);
    loadData();
  };

  const handleViewDiff = async (configId: string) => {
    const d = await apiFetch<{ diffs: Array<{ key: string; before: unknown; after: unknown }> }>(
      `/api/v1/configs/${configId}/diff`
    );
    setDiffRows(d.diffs);
  };

  const handleApprove = async (configId: string) => {
    try {
      await apiFetch(`/api/v1/configs/${configId}/approve`, { method: "POST" });
      message.success("双人复核通过，配置已生效并通知任务 1 对话引擎");
      loadData();
    } catch (err) {
      message.error(String(err));
    }
  };

  const handleRollback = async () => {
    try {
      await apiFetch("/api/v1/configs/rollback", { method: "POST" });
      message.success("已一键回滚至上一发布版本并同步任务 1");
      loadData();
    } catch (err) {
      message.error(String(err));
    }
  };

  const funnelOption: echarts.EChartsOption = {
    tooltip: { trigger: "axis" },
    grid: { left: 72, right: 20, top: 14, bottom: 24 },
    xAxis: { type: "value" },
    yAxis: {
      type: "category",
      inverse: true,
      data: (summary?.panels.funnel || []).map((f) => f.stage),
    },
    series: [
      {
        type: "bar",
        barWidth: 18,
        itemStyle: { color: "#0f766e", borderRadius: [0, 4, 4, 0] },
        data: (summary?.panels.funnel || []).map((f) => f.count),
      },
    ],
  };

  const concurrencyOption: echarts.EChartsOption = {
    tooltip: { trigger: "axis" },
    grid: { left: 42, right: 20, top: 20, bottom: 26 },
    xAxis: { type: "category", data: (summary?.panels.concurrency_curve || []).map((c) => c.hour) },
    yAxis: { type: "value", max: 100 },
    series: [
      {
        name: "并发会话",
        type: "line",
        smooth: true,
        itemStyle: { color: "#0f766e" },
        areaStyle: { color: "rgba(15, 118, 110, 0.12)" },
        data: (summary?.panels.concurrency_curve || []).map((c) => c.concurrent_sessions),
        markLine: {
          silent: true,
          lineStyle: { color: "#b91c1c", type: "dashed" },
          data: [{ yAxis: 80, name: "容量基线 80" }],
        },
      },
    ],
  };

  return (
    <ConfigProvider locale={zhCN} theme={ANTD_THEME}>
      <div className="ck-watermark" aria-hidden="true" data-testid="cockpit-watermark">
        {Array.from({ length: 16 }).map((_, i) => (
          <span key={i}>{watermark}</span>
        ))}
      </div>

      <Layout style={{ minHeight: "100vh" }}>
        <header className="ck-topbar">
          <span className="ck-brand">骑手招聘管理驾驶舱</span>
          <Space size="middle">
            <Segmented
              size="small"
              value={persona}
              onChange={(v) => setPersona(v as "author" | "reviewer")}
              options={[
                { label: "起草人 · 李总监", value: "author" },
                { label: "复核人 · 王复核", value: "reviewer" },
              ]}
            />
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              {watermark}
            </Typography.Text>
          </Space>
        </header>

        <Layout>
          <Sider width={196} theme="light" style={{ borderRight: "1px solid #e2e8f0" }}>
            <Menu
              mode="inline"
              selectedKeys={[navKey]}
              onClick={(e) => setNavKey(e.key)}
              style={{ borderInlineEnd: 0, paddingTop: 8 }}
              items={[
                { key: "cockpit", label: "经营驾驶舱" },
                { key: "configs", label: "双人复核配置台" },
                { key: "audits", label: "导出审计记录" },
              ]}
            />
          </Sider>

          <Content style={{ padding: 20 }}>
            {navKey === "cockpit" && summary && (
              <Space direction="vertical" style={{ width: "100%" }} size={14}>
                {/* 4-Dimension URL-Synced Filter Bar + Watermarked Export */}
                <Card size="small">
                  <Space wrap style={{ width: "100%", justifyContent: "space-between" }}>
                    <Space wrap>
                      <Select
                        size="small"
                        style={{ width: 115 }}
                        placeholder="全部城市"
                        allowClear
                        value={city || undefined}
                        onChange={(v) => {
                          const nv = v || "";
                          setCity(nv);
                          syncUrl(nv, channel, stationId, dateRange);
                        }}
                        options={[
                          { value: "shanghai", label: "上海" },
                          { value: "hangzhou", label: "杭州" },
                          { value: "shenzhen", label: "深圳" },
                        ]}
                      />
                      <Select
                        size="small"
                        style={{ width: 130 }}
                        placeholder="全部渠道"
                        allowClear
                        value={channel || undefined}
                        onChange={(v) => {
                          const nv = v || "";
                          setChannel(nv);
                          syncUrl(city, nv, stationId, dateRange);
                        }}
                        options={[
                          { value: "boss_zhipin", label: "BOSS直聘" },
                          { value: "kuaishou_ad", label: "快手信息流" },
                          { value: "douyin_live", label: "抖音直播" },
                          { value: "station_qr", label: "站点地推码" },
                          { value: "referral", label: "老骑手内推" },
                        ]}
                      />
                      <Select
                        size="small"
                        style={{ width: 165 }}
                        placeholder="全部站点"
                        allowClear
                        value={stationId || undefined}
                        onChange={(v) => {
                          const nv = v || "";
                          setStationId(nv);
                          syncUrl(city, channel, nv, dateRange);
                        }}
                        options={summary.panels.station_quota_gap.map((s) => ({
                          value: s.station_id,
                          label: s.station_name,
                        }))}
                      />
                      <Select
                        size="small"
                        style={{ width: 140 }}
                        placeholder="统计起始日"
                        allowClear
                        value={dateRange || undefined}
                        onChange={(v) => {
                          const nv = v || "";
                          setDateRange(nv);
                          syncUrl(city, channel, stationId, nv);
                        }}
                        options={[
                          { value: "2026-12-01", label: "近 15 日全量" },
                          { value: "2026-12-08", label: "近 7 日" },
                        ]}
                      />
                    </Space>
                    <Space>
                      <Button size="small" onClick={() => handleExport("csv")} data-testid="btn-export-csv">
                        导出水印 CSV
                      </Button>
                      <Button size="small" type="primary" onClick={() => handleExport("xlsx")} data-testid="btn-export-xlsx">
                        导出水印 Excel
                      </Button>
                    </Space>
                  </Space>
                </Card>

                {/* 7 Core KPI Strip */}
                <div style={{ display: "grid", gridTemplateColumns: "repeat(7, minmax(0, 1fr))", gap: 10 }} data-testid="kpi-strip">
                  <Card size="small">
                    <Statistic title="线索总数" value={summary.kpis.total_leads} />
                  </Card>
                  <Card size="small">
                    <Statistic title="7项齐备" value={summary.kpis.completed_enrollments} />
                  </Card>
                  <Card size="small">
                    <Statistic title="预约面试" value={summary.kpis.booked_interviews} />
                  </Card>
                  <Card size="small">
                    <Statistic title="完成面试" value={summary.kpis.completed_interviews} />
                  </Card>
                  <Card size="small">
                    <Statistic title="成功入职" value={summary.kpis.hired_riders} />
                  </Card>
                  <Card size="small">
                    <Statistic title="入职转化率" value={summary.kpis.conversion_rate_pct} suffix="%" />
                  </Card>
                  <Card size="small">
                    <Statistic title="AI质检通过" value={summary.kpis.ai_qa_pass_rate_pct} suffix="%" />
                  </Card>
                </div>

                {/* Panel 1 & Panel 2: Funnel + Concurrency vs Capacity Baseline */}
                <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 14 }}>
                  <Card size="small" title="1. 招聘转化漏斗">
                    <EChartBox option={funnelOption} />
                  </Card>
                  <Card size="small" title="2. 分时并发会话曲线 vs 容量基线 (80)">
                    <EChartBox option={concurrencyOption} />
                  </Card>
                </div>

                {/* Panel 3 & Panel 4: Channel Performance & Station Quota Gap */}
                <div style={{ display: "grid", gridTemplateColumns: "1.2fr 1fr", gap: 14 }}>
                  <Card size="small" title="3. 渠道转化与质检对比（纯聚合无 PII）">
                    <Table
                      rowKey="channel"
                      size="small"
                      pagination={false}
                      dataSource={summary.panels.channels}
                      columns={[
                        { title: "渠道", dataIndex: "channel" },
                        { title: "线索", dataIndex: "leads" },
                        { title: "入职", dataIndex: "hired" },
                        { title: "转化率%", dataIndex: "conversion_rate_pct" },
                        { title: "质检通过%", dataIndex: "qa_pass_rate_pct" },
                      ]}
                    />
                  </Card>
                  <Card size="small" title="4. 站点名额缺口">
                    <Table
                      rowKey="station_id"
                      size="small"
                      pagination={false}
                      dataSource={summary.panels.station_quota_gap}
                      columns={[
                        { title: "站点", dataIndex: "station_name" },
                        { title: "已招/目标", render: (_: unknown, r) => `${r.hired} / ${r.target_quota}` },
                        {
                          title: "达成进度",
                          render: (_: unknown, r) => (
                            <Progress percent={Math.min(100, Math.round((r.hired / r.target_quota) * 100))} size="small" />
                          ),
                        },
                      ]}
                    />
                  </Card>
                </div>

                {/* Panel 5: AI QA Summary */}
                <Card size="small" title="5. AI 质检与安全护栏汇总">
                  <Space size={32} wrap>
                    <Statistic title="已抽检对话轮次" value={summary.panels.ai_qa_summary.checked_turns} />
                    <Statistic title="质检通过率" value={summary.panels.ai_qa_summary.pass_rate_pct} suffix="%" />
                    <Statistic title="提示词注入拦截" value={summary.panels.ai_qa_summary.injections_blocked} />
                    <Statistic title="人工转接次数" value={summary.panels.ai_qa_summary.handoffs_triggered} />
                    <Statistic title="底层聚合事件数" value={summary.total_events_scanned} />
                  </Space>
                </Card>
              </Space>
            )}

            {navKey === "configs" && (
              <Card
                size="small"
                title="配置版本与双人复核发布"
                extra={
                  <Space>
                    <Button size="small" onClick={handleRollback} data-testid="btn-rollback">
                      一键回滚上一版
                    </Button>
                    <Button size="small" type="primary" onClick={() => setDraftOpen(true)} data-testid="btn-new-draft">
                      新建配置草稿
                    </Button>
                  </Space>
                }
              >
                <Table
                  rowKey="config_id"
                  size="small"
                  dataSource={configs}
                  columns={[
                    { title: "版本号", dataIndex: "version", render: (v: number) => `v${v}` },
                    { title: "配置 ID", dataIndex: "config_id" },
                    { title: "起草人", dataIndex: "author_id" },
                    { title: "复核人", dataIndex: "approver_id", render: (v: string | null) => v || "-" },
                    {
                      title: "状态",
                      dataIndex: "state",
                      render: (s: string, r: ConfigRecord) => (
                        <Space>
                          <Tag color={s === "published" ? "green" : s === "pending_review" ? "orange" : "default"}>{s}</Tag>
                          {r.is_active && <Tag color="teal">当前生效</Tag>}
                        </Space>
                      ),
                    },
                    {
                      title: "操作",
                      render: (_: unknown, r: ConfigRecord) => (
                        <Space>
                          <Button size="small" onClick={() => handleViewDiff(r.config_id)}>
                            版本 Diff
                          </Button>
                          {r.state === "pending_review" && (
                            <Button
                              size="small"
                              type="primary"
                              onClick={() => handleApprove(r.config_id)}
                              data-testid={`btn-approve-${r.config_id}`}
                            >
                              复核发布
                            </Button>
                          )}
                        </Space>
                      ),
                    },
                  ]}
                />
              </Card>
            )}

            {navKey === "audits" && (
              <Card size="small" title="带水印导出审计日志">
                <Table
                  rowKey="audit_id"
                  size="small"
                  dataSource={audits}
                  columns={[
                    { title: "审计流水号", dataIndex: "audit_id" },
                    { title: "操作人", dataIndex: "actor_id" },
                    { title: "格式", dataIndex: "format" },
                    { title: "水印内容", dataIndex: "watermark" },
                    { title: "行数", dataIndex: "row_count" },
                    { title: "时间", dataIndex: "exported_at" },
                  ]}
                />
              </Card>
            )}
          </Content>
        </Layout>

        <Modal
          title="新建配置变更草稿"
          open={draftOpen}
          onCancel={() => setDraftOpen(false)}
          onOk={handleCreateDraft}
          okText="提交待复核"
        >
          <Space direction="vertical" style={{ width: "100%" }}>
            <Typography.Text>目标政策版本号（llm_visible = true）</Typography.Text>
            <Input value={draftPolicyVer} onChange={(e) => setDraftPolicyVer(e.target.value)} />
            <Space>
              <Switch checked={draftSecretVisible} onChange={setDraftSecretVisible} />
              <Typography.Text type="secondary">内部结算底价对大模型可见（默认关闭）</Typography.Text>
            </Space>
          </Space>
        </Modal>

        <Modal title="配置版本字段差异对比" open={Boolean(diffRows)} onCancel={() => setDiffRows(null)} footer={null}>
          <Table
            rowKey="key"
            size="small"
            pagination={false}
            dataSource={diffRows || []}
            columns={[
              { title: "配置项", dataIndex: "key" },
              { title: "当前值", dataIndex: "before", render: (v: unknown) => String(v ?? "-") },
              { title: "变更后", dataIndex: "after", render: (v: unknown) => String(v ?? "-") },
            ]}
          />
        </Modal>
      </Layout>
    </ConfigProvider>
  );
}
