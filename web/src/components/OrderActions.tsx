import { useState } from "react";
import { api } from "../api/client";

function explain(status: number): string {
  switch (status) {
    case 403:
      return "Only buyers and admins can change an order.";
    case 404:
      return "Order not found.";
    case 409:
      return "The order changed in the meantime. It has been reloaded.";
    default:
      return `The API answered ${status}.`;
  }
}

// Buttons for the moves the API allows: DRAFT -> confirm or cancel, CONFIRMED -> cancel.
// The API checks the same rules, so a stale screen gets a 409, never a wrong change.
export function OrderActions(props: { orderId: string; status: string; onDone: () => void }) {
  const [asking, setAsking] = useState(false); // cancelling needs a second click
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const run = async (action: "confirm" | "cancel") => {
    setBusy(true);
    setError(null);
    const options = { params: { path: { order_id: props.orderId } } };
    try {
      const { response } =
        action === "confirm"
          ? await api.POST("/orders/{order_id}/confirm", options)
          : await api.POST("/orders/{order_id}/cancel", options);
      if (response.status !== 200) setError(explain(response.status));
      setAsking(false);
      // Reload on success AND on 409: either way the screen should show the real state.
      if (response.status === 200 || response.status === 409) props.onDone();
    } catch {
      setError("No answer: is the API running on port 8000?");
    } finally {
      setBusy(false);
    }
  };

  if (props.status === "CANCELLED") return null; // nothing more can happen to it

  return (
    <div className="actions">
      {asking ? (
        <>
          <span>Cancel this order? Shipment notices still waiting will be rejected.</span>
          <button className="danger" disabled={busy} onClick={() => void run("cancel")}>
            Yes, cancel it
          </button>
          <button disabled={busy} onClick={() => setAsking(false)}>Keep it</button>
        </>
      ) : (
        <>
          {props.status === "DRAFT" && (
            <button disabled={busy} onClick={() => void run("confirm")}>Confirm order</button>
          )}
          <button className="danger" disabled={busy} onClick={() => setAsking(true)}>
            Cancel order
          </button>
        </>
      )}
      {error && <p className="error">{error}</p>}
    </div>
  );
}
