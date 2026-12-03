import type { JSX } from "react";
import type { LiveResponse } from "../types";

interface SentimentBarProps {
  data: LiveResponse | null;
}

/** 昨日打板情绪条：炸板率>40% 红 / >25% 琥珀 / 其余绿。无数据不渲染。 */
export function SentimentBar({ data }: SentimentBarProps): JSX.Element | null {
  const s = data?.sentiment;
  const m = data?.market;
  if (!s && !m) return null;
  return (
    <>
      {m && <MarketBar gap={m.gap} rally={m.rally} threshold={m.threshold} />}
      {s && <SentimentLine s={s} />}
    </>
  );
}

/** 大盘竞价基准：样本股高开中位；普涨日只保留昨涨停/主线/上升趋势。 */
function MarketBar({ gap, rally, threshold }: { gap: number; rally: boolean; threshold: number }): JSX.Element {
  const color = rally ? "var(--accent)" : "var(--muted)";
  return (
    <div
      className="mb-2 flex flex-wrap items-center justify-between rounded-lg px-4 py-2 text-sm"
      style={{ background: "var(--panel)", border: `1px solid ${rally ? "var(--accent)" : "var(--line)"}` }}
    >
      <span>
        大盘竞价
        <span className="tabular ml-2 font-medium" style={{ color: gap > 0 ? "var(--up)" : gap < 0 ? "var(--down)" : "var(--muted)" }}>
          {gap > 0 ? "+" : ""}{gap.toFixed(2)}%
        </span>
        <span className="ml-3 text-xs" style={{ color: "var(--muted)" }}>高开按"超出大盘"计分</span>
      </span>
      {rally && (
        <span className="text-xs" style={{ color }}>
          普涨日（≥{threshold}%）：只保留昨涨停 / 主线 / 上升趋势
        </span>
      )}
    </div>
  );
}

function SentimentLine({ s }: { s: NonNullable<LiveResponse["sentiment"]> }): JSX.Element {
  const danger = s.break_rate > 40;
  const warn = s.break_rate > 25;
  const color = danger ? "var(--up)" : warn ? "var(--accent)" : "var(--down)";
  return (
    <div
      className="mb-3 flex flex-wrap items-center justify-between rounded-lg px-4 py-2 text-sm"
      style={{ background: "var(--panel)", border: `1px solid ${color}33` }}
    >
      <span>
        昨日打板情绪
        <span className="ml-2 font-medium" style={{ color }}>
          炸板率 {s.break_rate.toFixed(1)}%
        </span>
        <span className="tabular ml-3" style={{ color: "var(--muted)" }}>
          最高 {s.max_height} 板 · 涨停 {s.zt_count} / 炸板 {s.zb_count}
        </span>
      </span>
      {danger && <span className="text-xs" style={{ color }}>环境恶劣，谨慎追高</span>}
    </div>
  );
}
