import { useCallback } from "react";
import { api } from "../api/client";
import { load, useLoad, type Loaded } from "../load";
import { Async } from "./Async";

type Health = { service: string; ms: number };

export function ApiStatus() {
  const check = useCallback(async (): Promise<Loaded<Health>> => {
    const started = performance.now();
    const result = await load(api.GET("/health"));
    if (result.state !== "ready") return result;
    return {
      state: "ready",
      data: { service: result.data.service, ms: Math.round(performance.now() - started) },
    };
  }, []);
  const [status, reload] = useLoad(check);

  return (
    <section className="card">
      <h2>API</h2>
      <Async result={status}>
        {(s) => (
          <p>
            <span className="dot up" /> {s.service} is up <span className="muted">({s.ms} ms)</span>
          </p>
        )}
      </Async>
      <button onClick={reload}>Check again</button>
    </section>
  );
}
