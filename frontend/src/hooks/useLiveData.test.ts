import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useLiveData } from "./useLiveData";
import type { LiveResponse } from "../types";

const mockLive: LiveResponse = {
  phase: "auction",
  trading_day: "2026-12-02",
  round_no: 1,
  ts: "09:21:00",
  stale: false,
  health: {},
  board_stats: {},
  rows: [],
};

function mockFetchJson() {
  return { ok: true, json: () => Promise.resolve(mockLive) };
}

/** 深度冲刷微任务链（fetch → .then(json) → .then(setState/schedule) 需要多轮）。 */
async function flush(times = 8): Promise<void> {
  for (let i = 0; i < times; i++) {
    await Promise.resolve();
  }
}

describe("useLiveData", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it("visibilitychange 期间的在途请求完成后不得再排程（单轮询链）", async () => {
    let releaseFirst: (v: unknown) => void = () => {};
    const first = new Promise((r) => {
      releaseFirst = r;
    });
    const fetchMock = vi
      .fn()
      .mockImplementationOnce(() => first)          // 首次请求挂起
      .mockImplementation(() => Promise.resolve(mockFetchJson()));
    vi.stubGlobal("fetch", fetchMock);

    renderHook(() => useLiveData(5000));
    expect(fetchMock.mock.calls.length).toBe(1);    // 链 A 在途

    act(() => {
      document.dispatchEvent(new Event("visibilitychange"));
    });                                             // 链 B 启动
    await act(async () => {
      await flush();
    });
    expect(fetchMock.mock.calls.length).toBe(2);    // 只有链 B 完成并排程

    await act(async () => {                         // 链 A 现在才完成
      releaseFirst(mockFetchJson());
      await flush();
    });

    // 第一个 5s 窗口：单链 → 恰好 1 次新调用；旧链泄漏 → 2 次
    const before = fetchMock.mock.calls.length;
    await act(async () => {
      vi.advanceTimersByTime(5000);
      await flush();
    });
    expect(fetchMock.mock.calls.length - before).toBe(1);

    // 下一个窗口继续单链
    await act(async () => {
      vi.advanceTimersByTime(5000);
      await flush();
    });
    expect(fetchMock.mock.calls.length - before).toBe(2);
  });
});
