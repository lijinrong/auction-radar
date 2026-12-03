import type { JSX } from "react";
import type { LiveResponse } from "../types";

interface StatusBarProps {
  data: LiveResponse | null;
  error: string | null;
}

const PHASE_LABEL: Record<string, string> = {
  idle: "待机",
  preload: "预载数据",
  wait: "等待竞价",
  auction: "竞价进行中",
  finalize: "定版中",
  done: "已定版",
  off: "非交易日",
};

function HealthDot({ status, label }: { status: string | undefined; label: string }): JSX.Element {
  const color =
    status === "ok" ? "var(--down)" : status === "degraded" ? "var(--accent)" : "var(--up)";
  return (
    <span className="flex items-center gap-1 text-xs" style={{ color: "var(--muted)" }}>
      <span
        className={status === "ok" ? "live-dot inline-block h-2 w-2 rounded-full" : "inline-block h-2 w-2 rounded-full"}
        style={{ background: color }}
      />
      {label}
    </span>
  );
}

const HEALTH_LABELS: Array<[string, string]> = [
  ["tencent", "腾讯"],
  ["eastmoney", "东财"],
  ["discovery", "发现源"],
  ["preload", "预载"],
  ["auction_fields", "竞价字段"],
];

export function StatusBar({ data, error }: StatusBarProps): JSX.Element {
  const phase = data?.phase ?? "—";
  const isAuction = data?.phase === "auction";
  return (
    <header className="panel mb-3 flex flex-wrap items-center justify-between gap-3 rounded-lg px-4 py-3">
      <div className="flex items-center gap-3">
        <span className="text-lg font-bold tracking-wide">竞价雷达</span>
        <span
          className={`rounded px-2 py-0.5 text-xs font-medium ${isAuction ? "live-dot" : ""}`}
          style={{
            background: isAuction ? "rgba(242,54,69,.15)" : "var(--panel-2)",
            color: isAuction ? "var(--up)" : "var(--muted)",
          }}
        >
          {PHASE_LABEL[phase] ?? phase}
        </span>
        {data && (
          <span className="tabular text-xs" style={{ color: "var(--muted)" }}>
            {data.round_no > 0 ? `第 ${data.round_no} 轮 · ` : ""}{data.ts ?? "--:--:--"}
          </span>
        )}
      </div>
      <div className="flex items-center gap-4">
        {error && <span className="text-xs" style={{ color: "var(--up)" }}>{error}</span>}
        {data?.stale && (
          <span
            className="rounded px-2 py-0.5 text-xs"
            style={{ background: "rgba(245,181,68,.15)", color: "var(--accent)" }}
          >
            数据滞后
          </span>
        )}
        {HEALTH_LABELS.map(([key, label]) =>
          data?.health?.[key] ? (
            <HealthDot key={key} status={data.health[key]} label={label} />
          ) : null,
        )}
        {data && (
          <span className="tabular text-xs" style={{ color: "var(--muted)" }}>
            {data.trading_day}
          </span>
        )}
      </div>
    </header>
  );
}
