import type { JSX } from "react";
import { useEffect, useState } from "react";
import { getSettle, getStats } from "../api/client";
import { poolLabel } from "../format";
import type { SettleResponse, StatsResponse } from "../types";

interface ReviewPanelProps {
  onBack: () => void;
}

function StatCard({ label, value, accent }: { label: string; value: string; accent?: boolean }): JSX.Element {
  return (
    <div className="panel rounded-md px-3 py-2">
      <div className="text-xs" style={{ color: "var(--muted)" }}>{label}</div>
      <div className="tabular text-xl font-semibold" style={accent ? { color: "var(--accent)" } : undefined}>
        {value}
      </div>
    </div>
  );
}

export function ReviewPanel({ onBack }: ReviewPanelProps): JSX.Element {
  const [stats, setStats] = useState<StatsResponse | null>(null);
  const [date, setDate] = useState<string>("");
  const [settle, setSettle] = useState<SettleResponse | null>(null);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    getStats()
      .then((s) => {
        setStats(s);
        if (s.dates.length > 0) setDate(s.dates[0]);
      })
      .catch(() => setErr("统计加载失败"));
  }, []);

  useEffect(() => {
    if (!date) return;
    setErr(null);
    getSettle(date)
      .then(setSettle)
      .catch(() => {
        setSettle(null);
        setErr("该日无结算");
      });
  }, [date]);

  const fmt = (v: number | null, suffix = "%", digits = 1): string =>
    v == null ? "—" : `${v > 0 ? "+" : ""}${v.toFixed(digits)}${suffix}`;

  return (
    <section>
      <div className="mb-3 flex items-center justify-between">
        <div className="flex items-center gap-3">
          <button
            onClick={onBack}
            className="rounded-md px-3 py-1.5 text-sm"
            style={{ background: "var(--panel-2)", border: "1px solid var(--line)" }}
          >
            ← 返回实时
          </button>
          <select
            value={date}
            onChange={(e) => setDate(e.target.value)}
            className="tabular rounded px-2 py-1.5 text-sm"
            style={{ background: "var(--panel-2)", border: "1px solid var(--line)" }}
          >
            {(stats?.dates ?? []).map((d) => (
              <option key={d} value={d}>{d}</option>
            ))}
          </select>
          {settle && (
            <span className="text-xs" style={{ color: "var(--muted)" }}>
              结算于 {settle.ts}
            </span>
          )}
        </div>
        {err && <span className="text-xs" style={{ color: "var(--up)" }}>{err}</span>}
      </div>

      <div className="mb-3 flex flex-wrap gap-2">
        <StatCard label="样本天数" value={String(stats?.days ?? 0)} />
        <StatCard label="累计胜率" value={stats?.win_rate != null ? `${stats.win_rate}%` : "—"} accent />
        <StatCard label="平均收益" value={fmt(stats?.avg_ret ?? null)} />
        <StatCard label="累计收益" value={fmt(stats?.cum_ret ?? null)} />
        <StatCard label="触板率" value={stats?.limit_touch_rate != null ? `${stats.limit_touch_rate}%` : "—"} />
        <StatCard label="一字板(未计)" value={String(stats?.unbuyable_count ?? 0)} />
      </div>

      <div className="panel overflow-hidden rounded-lg">
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-xs" style={{ color: "var(--muted)", borderBottom: "1px solid var(--line)" }}>
              <th className="px-4 py-2.5 font-normal">股票</th>
              <th className="px-2 py-2.5 font-normal">池</th>
              <th className="px-2 py-2.5 text-right font-normal">买入(开盘)</th>
              <th className="px-2 py-2.5 text-right font-normal">卖出(收盘)</th>
              <th className="px-2 py-2.5 text-right font-normal">收益</th>
              <th className="px-2 py-2.5 font-normal">触板</th>
              <th className="px-4 py-2.5 font-normal">标记</th>
            </tr>
          </thead>
          <tbody>
            {(settle?.rows ?? []).map((r) => (
              <tr
                key={r.code}
                style={{
                  borderBottom: "1px solid var(--line)",
                  opacity: r.unbuyable ? 0.5 : 1,
                }}
              >
                <td className="px-4 py-2">
                  <span className="tabular mr-2" style={{ color: "var(--muted)" }}>{r.code}</span>
                  {r.name}
                </td>
                <td className="px-2 py-2 text-xs" style={{ color: "var(--muted)" }}>{poolLabel(r.pool)}</td>
                <td className="tabular px-2 py-2 text-right">{r.open.toFixed(2)}</td>
                <td className="tabular px-2 py-2 text-right">{r.close.toFixed(2)}</td>
                <td className="tabular px-2 py-2 text-right font-medium"
                    style={{ color: r.ret_pct > 0 ? "var(--up)" : r.ret_pct < 0 ? "var(--down)" : "var(--muted)" }}>
                  {fmt(r.ret_pct, "%", 2)}
                </td>
                <td className="px-2 py-2">{r.limit_touch ? "✓" : ""}</td>
                <td className="px-4 py-2 text-xs" style={{ color: "var(--muted)" }}>
                  {r.unbuyable ? "一字板 · 不计胜率" : ""}
                </td>
              </tr>
            ))}
            {(settle?.rows.length ?? 0) === 0 && (
              <tr>
                <td colSpan={7} className="px-4 py-10 text-center" style={{ color: "var(--muted)" }}>
                  {settle ? "当日无结算明细" : "暂无数据（15:05 后自动结算）"}
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </section>
  );
}
