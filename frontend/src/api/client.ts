import type { FinalResponse, LiveResponse, Params } from "../types";

const json = async (r: Response): Promise<unknown> => {
  if (!r.ok) {
    const detail = await r.text().catch(() => "");
    throw new Error(detail || String(r.status));
  }
  return r.json();
};

export const getLive = (): Promise<LiveResponse> =>
  fetch("/api/live").then((r) => json(r)) as Promise<LiveResponse>;

export const getFinal = (date?: string): Promise<FinalResponse> =>
  fetch(`/api/final${date ? `?date=${date}` : ""}`).then((r) => {
    if (r.status === 404) return Promise.reject(new Error("404"));
    return json(r);
  }) as Promise<FinalResponse>;

export const getHistoryDates = (): Promise<{ dates: string[] }> =>
  fetch("/api/history/dates").then((r) => json(r)) as Promise<{ dates: string[] }>;

export const getSettings = (): Promise<Params> =>
  fetch("/api/settings").then((r) => json(r)) as Promise<Params>;

export const putSettings = (p: Params): Promise<Params> =>
  fetch("/api/settings", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(p),
  }).then((r) => json(r)) as Promise<Params>;

import type { SettleResponse, StatsResponse } from "../types";

export const getSettle = (date?: string): Promise<SettleResponse> =>
  fetch(`/api/settle${date ? `?date=${date}` : ""}`).then((r) => {
    if (r.status === 404) return Promise.reject(new Error("404"));
    return json(r);
  }) as Promise<SettleResponse>;

export const getStats = (): Promise<StatsResponse> =>
  fetch("/api/stats").then((r) => json(r)) as Promise<StatsResponse>;
