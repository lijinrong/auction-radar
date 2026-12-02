import { useEffect, useState } from "react";
import { getLive } from "../api/client";
import type { LiveResponse } from "../types";

/**
 * 5s 轮询 /api/live；页面不可见时降频到 30s。
 * 用 epoch 守卫保证任意时刻只有一条轮询链：visibilitychange/清理都会使旧 epoch
 * 失效，在途请求完成后不再排程（修复切换可见性时的双链泄漏与后台高频轮询）。
 */
export function useLiveData(intervalMs = 5000): { data: LiveResponse | null; error: string | null } {
  const [data, setData] = useState<LiveResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let epoch = 0;
    let timer = 0;

    const tick = async (myEpoch: number): Promise<void> => {
      if (epoch !== myEpoch) return;                 // 旧链：到此为止，不再排程
      const period = document.visibilityState === "hidden" ? 30000 : intervalMs;
      try {
        const d = await getLive();
        if (epoch !== myEpoch) return;
        setData(d);
        setError(null);
      } catch {
        if (epoch !== myEpoch) return;
        setError("网络错误");
      }
      if (epoch === myEpoch) {
        timer = window.setTimeout(() => void tick(myEpoch), period);
      }
    };

    const start = (): void => {
      const e = ++epoch;                             // 使旧链失效并开新链
      clearTimeout(timer);
      void tick(e);
    };

    start();
    document.addEventListener("visibilitychange", start);
    return () => {
      epoch++;                                       // 卸载：所有链失效
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", start);
    };
  }, [intervalMs]);

  return { data, error };
}
