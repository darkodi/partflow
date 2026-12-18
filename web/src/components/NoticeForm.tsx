import { useState, type FormEvent } from "react";
import { api } from "../api/client";

type Message = { kind: "ok" | "error"; text: string };

// The API answers with a status code; we show a fixed, friendly sentence for each one.
function explain(status: number): string {
  switch (status) {
    case 403:
      return "Only suppliers can send shipment notices.";
    case 404:
      return "Order not found.";
    case 409:
      return "This order cannot ship, or that tracking number is already used.";
    case 422:
      return "A tracking number uses letters, digits and dashes (up to 64).";
    case 503:
      return "The shipment queue is unavailable. Try again in a moment.";
    default:
      return `The API answered ${status}.`;
  }
}

export function NoticeForm(props: { orderId: string; onSent: () => void }) {
  const [tracking, setTracking] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<Message | null>(null);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setMessage(null);
    try {
      const { response } = await api.POST("/orders/{order_id}/shipments", {
        params: { path: { order_id: props.orderId } },
        body: { tracking_no: tracking.trim() },
      });
      if (response.status === 202) {
        // 202 = "accepted", not "done": the worker still has to confirm or reject it.
        setTracking("");
        setMessage({ kind: "ok", text: "Notice accepted. The worker settles it in a moment: press Refresh." });
        props.onSent();
      } else {
        setMessage({ kind: "error", text: explain(response.status) });
      }
    } catch {
      setMessage({ kind: "error", text: "No answer: is the API running on port 8000?" });
    } finally {
      setBusy(false);
    }
  };

  return (
    <form onSubmit={(e) => void submit(e)}>
      <label>
        Send a shipment notice (tracking number)
        <input
          required
          maxLength={64}
          pattern="[A-Za-z0-9\-]+"
          title="Letters, digits and dashes only"
          value={tracking}
          onChange={(e) => setTracking(e.target.value)}
        />
      </label>
      {message && <p className={message.kind === "ok" ? "ok" : "error"}>{message.text}</p>}
      <button type="submit" disabled={busy}>{busy ? "Sending…" : "Send notice"}</button>
    </form>
  );
}
