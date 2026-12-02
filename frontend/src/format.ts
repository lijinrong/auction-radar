/** 展示层格式化：金额元 → 亿/万；涨跌幅上色由组件处理。 */

export function formatAmount(yuan: number): string {
  if (yuan >= 1e8) return `${(yuan / 1e8).toFixed(2)}亿`;
  if (yuan >= 1e4) return `${(yuan / 1e4).toFixed(0)}万`;
  return String(yuan);
}

export function formatMcap(yi: number | null): string {
  if (yi == null) return "—";
  return yi >= 1e4 ? `${(yi / 1e4).toFixed(1)}万亿` : `${yi.toFixed(0)}亿`;
}

export const BOARD_LABEL: Record<string, string> = {
  sh_main: "沪主板",
  sz_main: "深主板",
  chinext: "创业板",
  star: "科创板",
  bse: "北交所",
};

export function poolLabel(pool: string | null): string {
  if (!pool) return "";
  if (pool === "first_board") return "首板";
  if (pool.startsWith("lianban-")) return `${pool.split("-")[1]}连板`;
  return pool;
}
