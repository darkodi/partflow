import type { ReactNode } from "react";
import type { Loaded } from "../load";

// Shows "loading…", the error, or the children (given the data). Saves every screen a switch.
export function Async<T>(props: { result: Loaded<T>; children: (data: T) => ReactNode }) {
  const { result, children } = props;
  if (result.state === "loading") return <p className="muted">loading…</p>;
  if (result.state === "error") return <p className="error">{result.message}</p>;
  return <>{children(result.data)}</>;
}
