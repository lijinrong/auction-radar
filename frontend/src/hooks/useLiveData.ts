import { useEffect, useState } from "react";
import { getLive } from "../api/client";
import type { LiveResponse } from "../types";

/** 5s 轮询 /api/live；页面不可见时降频到 30s。 */
export function useLiveData(intervalMs = 5000): { data: LiveResponse | null; error: string | null } {
  const [data, setData] = useState<LiveResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    let timer = 0;

    const tick = async (): Promise<void> => {
      const period = document.visibilityState === "hidden" ? 30000 : intervalMs;
      try {
        const d = await getLive();
        if (alive) {
          setData(d);
          setError(null);
        }
      } catch {
        if (alive) setError("网络错误");
      }
      if (alive) timer = window.setTimeout(tick, period);
    };

    void tick();
    const onVis = (): void => {
      clearTimeout(timer);
      void tick();
    };
    document.addEventListener("visibilitychange", onVis);
    return () => {
      alive = false;
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVis);
    };
  }, [intervalMs]);

  return { data, error };
}
