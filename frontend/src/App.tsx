import type { JSX } from "react";
import { StatusBar } from "./components/StatusBar";
import { useLiveData } from "./hooks/useLiveData";

export default function App(): JSX.Element {
  const { data, error } = useLiveData();
  return (
    <main className="mx-auto max-w-6xl px-4 py-5">
      <StatusBar data={data} error={error} />
      <section className="panel rounded-lg px-4 py-6 text-sm" style={{ color: "var(--muted)" }}>
        {data
          ? `当前 ${data.rows.length} 只通过筛选（排行表在下一任务接入）`
          : "连接后端中…"}
      </section>
    </main>
  );
}
