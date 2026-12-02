import type { JSX } from "react";
import { useMemo, useState } from "react";
import { StatusBar } from "./components/StatusBar";
import { BoardStatsBar } from "./components/BoardStatsBar";
import { BoardTabs, type Tab } from "./components/BoardTabs";
import { RankTable } from "./components/RankTable";
import { useLiveData } from "./hooks/useLiveData";
import type { ScoredRow } from "./types";

function filterRows(rows: ScoredRow[], tab: Tab): ScoredRow[] {
  if (tab === "all") return rows;
  if (tab === "pool") return rows.filter((r) => r.pool);
  return rows.filter((r) => r.board === tab);
}

export default function App(): JSX.Element {
  const { data, error } = useLiveData();
  const [tab, setTab] = useState<Tab>("all");

  const rows = data?.rows ?? [];
  const counts = useMemo(() => {
    const c: Record<string, number> = { all: rows.length, pool: 0 };
    for (const r of rows) {
      if (r.pool) c.pool += 1;
      c[r.board] = (c[r.board] ?? 0) + 1;
    }
    return c;
  }, [rows]);

  return (
    <main className="mx-auto max-w-6xl px-4 py-5">
      <StatusBar data={data} error={error} />
      <BoardStatsBar stats={data?.board_stats ?? {}} />
      <BoardTabs tab={tab} onChange={setTab} counts={counts as Record<Tab, number>} />
      <RankTable rows={filterRows(rows, tab)} />
      <footer className="mt-6 pb-4 text-center text-xs" style={{ color: "var(--muted)" }}>
        数据来自公开行情接口，仅供个人研究参考，不构成投资建议
      </footer>
    </main>
  );
}
