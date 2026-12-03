import type { JSX } from "react";
import { useState } from "react";
import type { ScoredRow } from "../types";
import { BOARD_LABEL, formatAmount, poolLabel } from "../format";

interface RankTableProps {
  rows: ScoredRow[];
}

function GapCell({ pct }: { pct: number }): JSX.Element {
  const color = pct > 0 ? "var(--up)" : pct < 0 ? "var(--down)" : "var(--muted)";
  return (
    <span className="tabular font-medium" style={{ color }}>
      {pct > 0 ? "+" : ""}
      {pct.toFixed(2)}%
    </span>
  );
}

function ScoreCell({ score }: { score: number }): JSX.Element {
  return (
    <div className="flex items-center gap-2">
      <span className="tabular font-bold" style={{ color: "var(--accent)", minWidth: "3rem" }}>
        {score.toFixed(1)}
      </span>
      <span className="h-1.5 rounded-full" style={{ width: `${score}%`, background: "var(--accent)", opacity: 0.55 }} />
    </div>
  );
}

function Breakdown({ row }: { row: ScoredRow }): JSX.Element {
  const items: Array<[string, number]> = [
    ["高开", row.breakdown.gap],
    ["金额", row.breakdown.amount],
    ["量比", row.breakdown.vol_ratio],
    ["池", row.breakdown.pool],
  ];
  return (
    <div className="flex gap-6 px-4 py-2 text-xs" style={{ background: "var(--panel-2)", color: "var(--muted)" }}>
      {items.map(([label, v]) => (
        <span key={label} className="tabular">
          {label}强度 <b style={{ color: "var(--text)" }}>{v.toFixed(0)}</b>
        </span>
      ))}
      <span className="tabular">现价 {row.price.toFixed(2)} · 昨收 {row.prev_close.toFixed(2)}</span>
    </div>
  );
}

export function RankTable({ rows }: RankTableProps): JSX.Element {
  const [expanded, setExpanded] = useState<string | null>(null);
  if (rows.length === 0) {
    return (
      <div className="panel rounded-lg px-4 py-10 text-center text-sm" style={{ color: "var(--muted)" }}>
        当前分组暂无通过筛选的股票
      </div>
    );
  }
  return (
    <div className="panel overflow-hidden rounded-lg">
      <table className="w-full text-sm">
        <thead>
          <tr className="text-left text-xs" style={{ color: "var(--muted)", borderBottom: "1px solid var(--line)" }}>
            <th className="px-4 py-2.5 font-normal">评分</th>
            <th className="px-2 py-2.5 font-normal">代码 / 名称</th>
            <th className="px-2 py-2.5 font-normal">板块</th>
            <th className="px-2 py-2.5 text-right font-normal">高开</th>
            <th className="px-2 py-2.5 text-right font-normal">竞价金额</th>
            <th className="px-2 py-2.5 text-right font-normal">量比</th>
            <th className="px-4 py-2.5 font-normal">池</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <>
              <tr
                key={r.code}
                className="cursor-pointer transition-colors hover:bg-[var(--panel-2)]"
                style={{ borderBottom: "1px solid var(--line)" }}
                onClick={() => setExpanded(expanded === r.code ? null : r.code)}
              >
                <td className="px-4 py-2"><ScoreCell score={r.score} /></td>
                <td className="px-2 py-2">
                  <div>
                    <span className="tabular mr-2" style={{ color: "var(--muted)" }}>{r.code}</span>
                    <span>{r.name}</span>
                  </div>
                  {r.reason && (
                    <div className="text-xs" style={{ color: "var(--muted)" }}>{r.reason}</div>
                  )}
                </td>
                <td className="px-2 py-2">
                  <span
                    className="rounded px-1.5 py-0.5 text-xs"
                    style={{ background: "var(--panel-2)", color: "var(--muted)" }}
                  >
                    {BOARD_LABEL[r.board] ?? r.board}
                  </span>
                </td>
                <td className="px-2 py-2 text-right"><GapCell pct={r.gap_pct} /></td>
                <td className="tabular px-2 py-2 text-right">{formatAmount(r.amount)}</td>
                <td className="tabular px-2 py-2 text-right">
                  {r.vol_ratio?.toFixed(1) ?? "—"}
                  {r.vol_ratio_est ? <span style={{ color: "var(--muted)" }}>*</span> : ""}
                </td>
                <td className="px-4 py-2">
                  {r.pool && (
                    <span
                      className="rounded px-1.5 py-0.5 text-xs"
                      style={{
                        background: r.pool.startsWith("lianban-") ? "rgba(242,54,69,.12)" : "var(--panel-2)",
                        color: r.pool.startsWith("lianban-") ? "var(--up)" : "var(--muted)",
                      }}
                    >
                      {poolLabel(r.pool)}
                    </span>
                  )}
                </td>
              </tr>
              {expanded === r.code && (
                <tr key={`${r.code}-bd`}>
                  <td colSpan={7} style={{ padding: 0 }}>
                    <Breakdown row={r} />
                  </td>
                </tr>
              )}
            </>
          ))}
        </tbody>
      </table>
    </div>
  );
}
