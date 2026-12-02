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
