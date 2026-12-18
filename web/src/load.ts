import { useEffect, useState } from "react";

// What a piece of the screen knows about its data: exactly one of these at a time.
export type Loaded<T> =
  | { state: "loading" }
  | { state: "ready"; data: T }
  | { state: "error"; message: string };

type Answer<T> = { data?: T; response: Response };

// Turns a typed API call into a Loaded value. Never throws: failures become messages.
export async function load<T>(request: Promise<Answer<T>>): Promise<Loaded<T>> {
  try {
    const { data, response } = await request;
    if (data !== undefined) return { state: "ready", data };
    if (response.status === 401) return { state: "error", message: "Please sign in again." };
    if (response.status === 403) return { state: "error", message: "You may not see this." };
    if (response.status === 404) return { state: "error", message: "Not found." };
    return { state: "error", message: `The API answered ${response.status}.` };
  } catch {
    // fetch throws when nothing answers at all (API not running, network down).
    return { state: "error", message: "No answer: is the API running on port 8000?" };
  }
}

// Runs `fetcher` when the component appears (and again when `fetcher` changes or you call reload).
// Callers wrap `fetcher` in useCallback so it only changes when its inputs do.
// `refreshKey`: change it to fetch again quietly (the old data stays on screen until the new
// arrives). `reload()` is the louder version: it shows "loading…" first.
export function useLoad<T>(
  fetcher: () => Promise<Loaded<T>>,
  refreshKey = 0,
): [Loaded<T>, () => void] {
  const [result, setResult] = useState<Loaded<T>>({ state: "loading" });
  const [attempt, setAttempt] = useState(0); // bump it to ask again

  useEffect(() => {
    let cancelled = false; // ignore a late answer if the screen is gone or a newer call started
    void fetcher().then((loaded) => {
      if (!cancelled) setResult(loaded);
    });
    return () => {
      cancelled = true;
    };
  }, [fetcher, attempt, refreshKey]);

  const reload = () => {
    setResult({ state: "loading" });
    setAttempt((n) => n + 1);
  };
  return [result, reload];
}
