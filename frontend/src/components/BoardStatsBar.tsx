import type { JSX } from "react";
import { BOARD_LABEL } from "../format";

interface BoardStatsBarProps {
  stats: Record<string, number>;
}

const ORDER = ["sh_main", "sz_main", "chinext", "star"];

export function BoardStatsBar({ stats }: BoardStatsBarProps): JSX.Element {
  const total = ORDER.reduce((s, k) => s + (stats[k] ?? 0), 0);
  return (
    <div className="mb-3 flex flex-wrap gap-2">
      <div className="panel rounded-md px-3 py-2">
        <div className="text-xs" style={{ color: "var(--muted)" }}>强势总数</div>
        <div className="tabular text-xl font-bold" style={{ color: "var(--accent)" }}>{total}</div>
      </div>
      {ORDER.map((b) => (
        <div key={b} className="panel rounded-md px-3 py-2">
          <div className="text-xs" style={{ color: "var(--muted)" }}>{BOARD_LABEL[b]}</div>
          <div className="tabular text-xl font-semibold">{stats[b] ?? 0}</div>
        </div>
      ))}
    </div>
  );
}
