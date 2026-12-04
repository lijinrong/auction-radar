import type { JSX } from "react";
import { useEffect, useMemo, useState } from "react";
import { StatusBar } from "./components/StatusBar";
import { BoardStatsBar } from "./components/BoardStatsBar";
import { BoardTabs, type Tab } from "./components/BoardTabs";
import { RankTable } from "./components/RankTable";
import { SettingsDrawer } from "./components/SettingsDrawer";
import { FinalBanner } from "./components/FinalBanner";
import { HistoryPicker } from "./components/HistoryPicker";
import { SentimentBar } from "./components/SentimentBar";
import { ReviewPanel } from "./components/ReviewPanel";
import { useLiveData } from "./hooks/useLiveData";
import { getFinal } from "./api/client";
import type { FinalResponse, LiveResponse, ScoredRow } from "./types";

function filterRows(rows: ScoredRow[], tab: Tab): ScoredRow[] {
  if (tab === "all") return rows;
  if (tab === "pool") return rows.filter((r) => r.pool);
  return rows.filter((r) => r.board === tab);
}

export default function App(): JSX.Element {
  const { data, error } = useLiveData();
  const [tab, setTab] = useState<Tab>("all");
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [mode, setMode] = useState<"live" | "review">("live");
  const [historyDate, setHistoryDate] = useState<string | null>(null);
  const [finalData, setFinalData] = useState<FinalResponse | null>(null);
  const [finalError, setFinalError] = useState<string | null>(null);

  useEffect(() => {
    if (!historyDate) {
      setFinalData(null);
      setFinalError(null);
      return;
    }
    getFinal(historyDate)
      .then((d) => {
        setFinalData(d);
        setFinalError(null);
      })
      .catch(() => {
        setFinalData(null);
        setFinalError("该日无定版结果");
      });
  }, [historyDate]);

  const live = historyDate === null;
  const rows: ScoredRow[] = live ? (data?.rows ?? []) : (finalData?.rows ?? []);
  const showFinal = live && (data?.phase === "done" || data?.phase === "finalize") && rows.length > 0;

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
      <div className="mb-3 flex items-center justify-between">
        <h1 className="text-lg font-bold">竞价雷达</h1>
        <div className="flex items-center gap-2">
          {(["live", "review"] as const).map((m) => (
            <button
              key={m}
              onClick={() => setMode(m)}
              className="rounded-md px-3 py-1.5 text-sm"
              style={{
                background: mode === m ? "var(--panel-2)" : "transparent",
                color: mode === m ? "var(--text)" : "var(--muted)",
                borderBottom: mode === m ? "2px solid var(--accent)" : "2px solid transparent",
              }}
            >
              {m === "live" ? "实时" : "复盘"}
            </button>
          ))}
          {mode === "live" && <HistoryPicker date={historyDate} onChange={setHistoryDate} />}
          <button
            onClick={() => setDrawerOpen(true)}
            className="rounded-md px-3 py-1.5 text-sm"
            style={{ background: "var(--panel-2)", border: "1px solid var(--line)" }}
          >
            参数
          </button>
        </div>
      </div>

      {mode === "review" ? (
        <ReviewPanel onBack={() => setMode("live")} />
      ) : (
        <>
          {/* 回看时用定版当时的大盘基准；昨日情绪只对实时有意义 */}
          <SentimentBar
            data={live ? data : finalData ? ({ market: finalData.params.market ?? null } as LiveResponse) : null}
          />
          {live && <StatusBar data={data} error={error} />}
      {!live && (
        <div className="panel mb-3 flex items-center justify-between rounded-lg px-4 py-3 text-sm">
          <span>
            回看 <b className="tabular">{historyDate}</b>
            <span className="ml-2 text-xs" style={{ color: "var(--muted)" }}>
              定版于 {finalData?.ts ?? "—"}
            </span>
          </span>
          {finalError && <span className="text-xs" style={{ color: "var(--up)" }}>{finalError}</span>}
        </div>
      )}
      {showFinal && data && <FinalBanner ts={data.ts} count={data.rows.length} />}

      <BoardStatsBar
        stats={live ? (data?.board_stats ?? {}) : counts}
      />
      <BoardTabs tab={tab} onChange={setTab} counts={counts as Record<Tab, number>} />
          <RankTable rows={filterRows(rows, tab)} />
        </>
      )}

      <footer className="mt-6 pb-4 text-center text-xs" style={{ color: "var(--muted)" }}>
        量比带 <span className="tabular">*</span> 为估算值（竞价额/昨日额×240） · 数据来自公开行情接口，仅供个人研究参考，不构成投资建议
      </footer>

      <SettingsDrawer
        open={drawerOpen}
        onClose={() => setDrawerOpen(false)}
        onSaved={() => void 0}
      />
    </main>
  );
}
