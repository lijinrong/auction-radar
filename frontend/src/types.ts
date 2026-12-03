export interface ScoredRow {
  code: string;
  name: string;
  board: string;
  price: number;
  prev_close: number;
  gap_pct: number;
  amount: number;
  vol_ratio: number | null;
  vol_ratio_est: boolean;
  float_mcap: number | null;
  pool: string | null;
  reason?: string | null;
  board_quality?: number;
  score: number;
  breakdown: { gap: number; amount: number; vol_ratio: number; pool: number };
  reject_reason: string | null;
}

export interface LiveResponse {
  phase: string;
  trading_day: string;
  round_no: number;
  ts: string | null;
  stale: boolean;
  health: Record<string, string>;
  board_stats: Record<string, number>;
  rows: ScoredRow[];
  sentiment?: Sentiment | null;
}

export interface Params {
  weights: { gap: number; amount: number; vol_ratio: number; pool: number };
  gap_ranges: Record<string, [number, number]>;
  min_amount: number;
  min_vol_ratio: number;
  exclude_st: boolean;
  exclude_bse: boolean;
  watchlist: string[];
}

export interface FinalResponse {
  date: string;
  ts: string;
  rows: ScoredRow[];
  params: Params;
}

export interface Sentiment {
  break_rate: number;
  max_height: number;
  zt_count: number;
  zb_count: number;
  ladder: Record<string, number>;
}

export interface SettleRow {
  code: string;
  name: string;
  pool: string | null;
  open: number;
  close: number;
  high: number | null;
  ret_pct: number;
  limit_touch: boolean;
  unbuyable: boolean;
}

export interface SettleSummary {
  n: number;
  n_buyable: number;
  win: number;
  win_rate: number | null;
  avg_ret: number | null;
  limit_touch_count: number;
  unbuyable_count: number;
  skipped: Array<{ code: string; name: string; reason: string }>;
}

export interface SettleResponse {
  date: string;
  ts: string;
  rows: SettleRow[];
  summary: SettleSummary;
}

export interface StatsResponse {
  days: number;
  total: number;
  win_rate: number | null;
  avg_ret: number | null;
  cum_ret: number | null;
  limit_touch_rate: number | null;
  unbuyable_count: number;
  best: { date: string; avg_ret: number } | null;
  worst: { date: string; avg_ret: number } | null;
  dates: string[];
}
