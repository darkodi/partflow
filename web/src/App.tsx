import { useEffect, useState } from "react";
import { api } from "./api/client";

// What the screen knows about the API. A union type: exactly one of these at a time.
type Status =
  | { state: "loading" }
  | { state: "up"; service: string; ms: number }
  | { state: "down"; reason: string };

// Asks the API and returns what it found. A plain function: it changes no screen state itself.
async function fetchStatus(): Promise<Status> {
  const started = performance.now();
  try {
    // Typed: "/health" must exist in the API, and `data` is { status, service }.
    const { data, error } = await api.GET("/health");
    if (data) {
      return { state: "up", service: data.service, ms: Math.round(performance.now() - started) };
    }
    return { state: "down", reason: `unexpected answer (${JSON.stringify(error)})` };
  } catch {
    // fetch throws when nothing answers at all (API not running, network down).
    return { state: "down", reason: "no answer: is the API running on port 8000?" };
  }
}

function ApiStatus() {
  const [status, setStatus] = useState<Status>({ state: "loading" });
  const [attempt, setAttempt] = useState(0); // bump it to ask again

  useEffect(() => {
    let cancelled = false; // ignore a late answer if the screen is gone or a newer check started
    void fetchStatus().then((result) => {
      if (!cancelled) setStatus(result);
    });
    return () => {
      cancelled = true;
    };
  }, [attempt]);

  const checkAgain = () => {
    setStatus({ state: "loading" });
    setAttempt((n) => n + 1);
  };

  return (
    <section className="card">
      <h2>API</h2>
      {status.state === "loading" && <p className="muted">checking…</p>}
      {status.state === "up" && (
        <p>
          <span className="dot up" /> {status.service} is up <span className="muted">({status.ms} ms)</span>
        </p>
      )}
      {status.state === "down" && (
        <p>
          <span className="dot down" /> down <span className="muted">{status.reason}</span>
        </p>
      )}
      <button onClick={checkAgain}>Check again</button>
    </section>
  );
}

export default function App() {
  return (
    <main>
      <h1>PartFlow</h1>
      <p className="muted">Purchase orders, shipment notices and documents.</p>
      <ApiStatus />
    </main>
  );
}
