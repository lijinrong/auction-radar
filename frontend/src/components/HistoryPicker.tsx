import type { JSX } from "react";
import { useEffect, useState } from "react";
import { getHistoryDates } from "../api/client";

interface HistoryPickerProps {
  date: string | null;              // null = 实时模式
  onChange: (d: string | null) => void;
}

export function HistoryPicker({ date, onChange }: HistoryPickerProps): JSX.Element {
  const [dates, setDates] = useState<string[]>([]);

  useEffect(() => {
    getHistoryDates().then((d) => setDates(d.dates)).catch(() => setDates([]));
  }, []);

  return (
    <label className="flex items-center gap-2 text-xs" style={{ color: "var(--muted)" }}>
      {date && <span style={{ color: "var(--accent)" }}>回看模式</span>}
      <select
        value={date ?? ""}
        onChange={(e) => onChange(e.target.value || null)}
        className="tabular rounded px-2 py-1"
        style={{ background: "var(--panel-2)", border: "1px solid var(--line)", color: "var(--text)" }}
      >
        <option value="">实时</option>
        {dates.map((d) => (
          <option key={d} value={d}>{d}</option>
        ))}
      </select>
    </label>
  );
}
