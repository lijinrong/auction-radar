import type { JSX } from "react";
export type Tab = "all" | "pool" | "sh_main" | "sz_main" | "chinext" | "star";

interface BoardTabsProps {
  tab: Tab;
  onChange: (t: Tab) => void;
  counts: Record<Tab, number>;
}

const TABS: Array<[Tab, string]> = [
  ["all", "全部强势"],
  ["pool", "涨停池"],
  ["sh_main", "沪主板"],
  ["sz_main", "深主板"],
  ["chinext", "创业板"],
  ["star", "科创板"],
];

export function BoardTabs({ tab, onChange, counts }: BoardTabsProps): JSX.Element {
  return (
    <nav className="mb-3 flex flex-wrap gap-1">
      {TABS.map(([key, label]) => {
        const active = tab === key;
        return (
          <button
            key={key}
            onClick={() => onChange(key)}
            className="rounded-md px-3 py-1.5 text-sm transition-colors"
            style={{
              background: active ? "var(--panel-2)" : "transparent",
              color: active ? "var(--text)" : "var(--muted)",
              borderBottom: active ? "2px solid var(--accent)" : "2px solid transparent",
            }}
          >
            {label}
            <span className="tabular ml-1.5 text-xs" style={{ color: "var(--muted)" }}>
              {counts[key] ?? 0}
            </span>
          </button>
        );
      })}
    </nav>
  );
}
