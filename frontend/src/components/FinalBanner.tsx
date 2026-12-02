import type { JSX } from "react";

interface FinalBannerProps {
  ts: string | null;
  count: number;
}

export function FinalBanner({ ts, count }: FinalBannerProps): JSX.Element {
  return (
    <div
      className="mb-3 flex items-center justify-between rounded-lg px-4 py-3"
      style={{ background: "rgba(8,153,129,.12)", border: "1px solid rgba(8,153,129,.35)" }}
    >
      <span className="font-medium" style={{ color: "var(--down)" }}>
        ✓ 竞价定版 <span className="tabular text-xs" style={{ color: "var(--muted)" }}>{ts ?? ""}</span>
      </span>
      <span className="tabular text-sm">
        共 <b style={{ color: "var(--down)" }}>{count}</b> 只强势
      </span>
    </div>
  );
}
