import { useCallback } from "react";
import { api } from "../api/client";
import { shortId } from "../format";
import { load, useLoad } from "../load";
import { Async } from "./Async";
import { DocumentsPanel } from "./DocumentsPanel";
import { NoticeForm } from "./NoticeForm";
import { OrderActions } from "./OrderActions";
import { StatusBadge } from "./StatusBadge";

// Rendered with key={id} by the parent, so picking another order starts it fresh.
export function OrderDetail(props: {
  id: string;
  canSeeAudit: boolean;
  isSupplier: boolean; // suppliers send notices and upload documents
  canManage: boolean;
  onOrderChanged: () => void; // tells the list to reload too: its counts may have changed
}) {
  const { id } = props;
  const fetchOrder = useCallback(
    () => load(api.GET("/orders/{order_id}", { params: { path: { order_id: id } } })),
    [id],
  );
  const fetchShipments = useCallback(
    () => load(api.GET("/orders/{order_id}/shipments", { params: { path: { order_id: id } } })),
    [id],
  );
  const fetchAudit = useCallback(
    () => load(api.GET("/orders/{order_id}/audit", { params: { path: { order_id: id } } })),
    [id],
  );
  const [order, reloadOrder] = useLoad(fetchOrder);
  const [shipments, reloadShipments] = useLoad(fetchShipments);
  const [audit, reloadAudit] = useLoad(fetchAudit);

  const refresh = () => {
    reloadOrder();
    reloadShipments();
    if (props.canSeeAudit) reloadAudit();
  };

  const changed = () => {
    refresh();
    props.onOrderChanged();
  };

  return (
    <section className="card">
      <h2>Order {shortId(id)}</h2>
      <Async result={order}>
        {(o) => (
          <>
            <p>
              <StatusBadge status={o.status} /> <span className="muted">supplier {o.supplier_id}</span>
            </p>
            {props.canManage && <OrderActions orderId={id} status={o.status} onDone={changed} />}
            <table>
              <thead><tr><th>Part</th><th>Quantity</th></tr></thead>
              <tbody>
                {o.lines.map((line) => (
                  <tr key={line.part_number}><td>{line.part_number}</td><td>{line.quantity}</td></tr>
                ))}
              </tbody>
            </table>
          </>
        )}
      </Async>

      <h3>Shipments</h3>
      <Async result={shipments}>
        {(list) =>
          list.length === 0 ? (
            <p className="muted">No shipment notices yet.</p>
          ) : (
            <ul>
              {list.map((s) => (
                <li key={s.tracking_no}>
                  {s.tracking_no} <StatusBadge status={s.status} />{" "}
                  <span className="muted">{new Date(s.created_at).toLocaleString()}</span>
                </li>
              ))}
            </ul>
          )
        }
      </Async>
      {/* Only a supplier, and only for a CONFIRMED order: the API enforces the same rules. */}
      {props.isSupplier && order.state === "ready" && order.data.status === "CONFIRMED" && (
        <NoticeForm orderId={id} onSent={reloadShipments} />
      )}

      <DocumentsPanel orderId={id} canUpload={props.isSupplier} />

      <h3>History</h3>
      {props.canSeeAudit ? (
        <Async result={audit}>
          {(events) =>
            events.length === 0 ? (
              <p className="muted">No events recorded.</p>
            ) : (
              <ol className="timeline">
                {events.map((e) => (
                  <li key={`${e.at}-${e.action}`}>
                    <strong>{e.action}</strong> <span className="muted">by {e.actor_role}</span>
                    <br />
                    <span className="muted">
                      {new Date(e.at).toLocaleString()}
                      {Object.entries(e.details).map(([k, v]) => ` · ${k}: ${String(v)}`)}
                    </span>
                  </li>
                ))}
              </ol>
            )
          }
        </Async>
      ) : (
        <p className="muted">The history is visible to buyers and admins.</p>
      )}
      <button onClick={refresh}>Refresh</button>
    </section>
  );
}
