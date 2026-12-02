import type { JSX } from "react";
import { useEffect, useState } from "react";
import { getSettings, putSettings } from "../api/client";
import type { Params } from "../types";

interface SettingsDrawerProps {
  open: boolean;
  onClose: () => void;
  onSaved: () => void;
}

const BOARDS: Array<[string, string]> = [
  ["sh_main", "沪主板"],
  ["sz_main", "深主板"],
  ["chinext", "创业板"],
  ["star", "科创板"],
];

export function SettingsDrawer({ open, onClose, onSaved }: SettingsDrawerProps): JSX.Element | null {
  const [params, setParams] = useState<Params | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (open) {
      setErr(null);
      getSettings().then(setParams).catch(() => setErr("读取参数失败"));
    }
  }, [open]);

  if (!open) return null;

  const set = (patch: Partial<Params>): void => {
    if (params) setParams({ ...params, ...patch });
  };
  const setGap = (board: string, idx: 0 | 1, v: number): void => {
    if (!params) return;
    const range = [...params.gap_ranges[board]] as [number, number];
    range[idx] = v;
    set({ gap_ranges: { ...params.gap_ranges, [board]: range } });
  };

  const save = async (): Promise<void> => {
    if (!params) return;
    setSaving(true);
    setErr(null);
    try {
      await putSettings(params);
      onSaved();
      onClose();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "保存失败");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex justify-end" style={{ background: "rgba(0,0,0,.45)" }} onClick={onClose}>
      <aside
        className="h-full w-[22rem] overflow-y-auto p-5"
        style={{ background: "var(--panel)" }}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="mb-4 flex items-center justify-between">
          <h2 className="text-base font-semibold">筛选参数</h2>
          <button onClick={onClose} className="text-sm" style={{ color: "var(--muted)" }}>关闭</button>
        </div>

        {err && <div className="mb-3 rounded p-2 text-xs" style={{ background: "rgba(242,54,69,.12)", color: "var(--up)" }}>{err}</div>}
        {!params ? (
          <div className="text-sm" style={{ color: "var(--muted)" }}>加载中…</div>
        ) : (
          <div className="space-y-5 text-sm">
            <label className="block">
              <div className="mb-1 flex justify-between">
                <span>竞价金额下限</span>
                <span className="tabular">{(params.min_amount / 1e4).toFixed(0)}万</span>
              </div>
              <input
                type="range" min={500} max={20000} step={100}
                value={params.min_amount / 1e4}
                onChange={(e) => set({ min_amount: Number(e.target.value) * 1e4 })}
                className="w-full" style={{ accentColor: "var(--accent)" }}
              />
            </label>

            <label className="block">
              <div className="mb-1 flex justify-between">
                <span>量比下限</span>
                <span className="tabular">{params.min_vol_ratio}</span>
              </div>
              <input
                type="range" min={1} max={20} step={0.5}
                value={params.min_vol_ratio}
                onChange={(e) => set({ min_vol_ratio: Number(e.target.value) })}
                className="w-full" style={{ accentColor: "var(--accent)" }}
              />
            </label>

            <fieldset>
              <legend className="mb-2">高开区间（%）</legend>
              {BOARDS.map(([b, label]) => (
                <div key={b} className="mb-2 flex items-center gap-2">
                  <span className="w-14 text-xs" style={{ color: "var(--muted)" }}>{label}</span>
                  <input
                    type="number" min={0} max={20} step={0.5}
                    value={params.gap_ranges[b][0]}
                    onChange={(e) => setGap(b, 0, Number(e.target.value))}
                    className="tabular w-20 rounded px-2 py-1"
                    style={{ background: "var(--panel-2)", border: "1px solid var(--line)" }}
                  />
                  <span style={{ color: "var(--muted)" }}>~</span>
                  <input
                    type="number" min={0} max={20} step={0.5}
                    value={params.gap_ranges[b][1]}
                    onChange={(e) => setGap(b, 1, Number(e.target.value))}
                    className="tabular w-20 rounded px-2 py-1"
                    style={{ background: "var(--panel-2)", border: "1px solid var(--line)" }}
                  />
                </div>
              ))}
            </fieldset>

            <fieldset>
              <legend className="mb-2">权重（合计不必为 100，按比例归一）</legend>
              {(["gap", "amount", "vol_ratio", "pool"] as const).map((k) => (
                <label key={k} className="mb-2 block">
                  <div className="mb-1 flex justify-between text-xs">
                    <span style={{ color: "var(--muted)" }}>
                      {{ gap: "高开", amount: "金额", vol_ratio: "量比", pool: "池加成" }[k]}
                    </span>
                    <span className="tabular">{params.weights[k]}</span>
                  </div>
                  <input
                    type="range" min={0} max={50} step={5}
                    value={params.weights[k]}
                    onChange={(e) => set({ weights: { ...params.weights, [k]: Number(e.target.value) } })}
                    className="w-full" style={{ accentColor: "var(--accent)" }}
                  />
                </label>
              ))}
            </fieldset>

            <div className="flex items-center gap-4">
              <label className="flex items-center gap-2 text-xs">
                <input
                  type="checkbox" checked={params.exclude_st}
                  onChange={(e) => set({ exclude_st: e.target.checked })}
                  style={{ accentColor: "var(--accent)" }}
                />
                排除 ST
              </label>
              <label className="flex items-center gap-2 text-xs">
                <input
                  type="checkbox" checked={params.exclude_bse}
                  onChange={(e) => set({ exclude_bse: e.target.checked })}
                  style={{ accentColor: "var(--accent)" }}
                />
                排除北交所
              </label>
            </div>

            <label className="block">
              <div className="mb-1 text-xs" style={{ color: "var(--muted)" }}>自选股（逗号分隔 6 位代码）</div>
              <input
                type="text" value={params.watchlist.join(",")}
                onChange={(e) =>
                  set({ watchlist: e.target.value.split(/[，,]/).map((s) => s.trim()).filter(Boolean) })
                }
                className="tabular w-full rounded px-2 py-1.5"
                style={{ background: "var(--panel-2)", border: "1px solid var(--line)" }}
              />
            </label>

            <button
              onClick={() => void save()}
              disabled={saving}
              className="w-full rounded-md py-2 font-medium"
              style={{ background: "var(--accent)", color: "#111" }}
            >
              {saving ? "保存中…" : "保存并生效"}
            </button>
          </div>
        )}
      </aside>
    </div>
  );
}
