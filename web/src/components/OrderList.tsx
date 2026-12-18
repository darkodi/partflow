import { useCallback } from "react";
import { api, type Order } from "../api/client";
import { shortId } from "../format";
import { load, useLoad } from "../load";
import { Async } from "./Async";
import { StatusBadge } from "./StatusBadge";

function Counts(props: { orders: Order[] }) {
  const count = (status: string) => props.orders.filter((o) => o.status === status).length;
  return (
    <p className="muted">
      {props.orders.length} orders: {count("DRAFT")} draft, {count("CONFIRMED")} confirmed,{" "}
      {count("CANCELLED")} cancelled
    </p>
  );
}

export function OrderList(props: {
  selectedId: string | null;
  onSelect: (id: string) => void;
  version: number; // bump it to make the list reload (after an order changed)
}) {
  // The API returns only what this user may see (a supplier gets just their own orders).
  const fetchOrders = useCallback(() => load(api.GET("/orders")), []);
  const [orders, reload] = useLoad(fetchOrders, props.version);

  return (
    <section className="card">
      <h2>Orders</h2>
      <Async result={orders}>
        {(list) =>
          list.length === 0 ? (
            <p className="muted">No orders yet.</p>
          ) : (
            <>
              <Counts orders={list} />
              <table>
                <thead>
                  <tr><th>Order</th><th>Supplier</th><th>Quantity</th><th>Status</th></tr>
                </thead>
                <tbody>
                  {list.map((o) => (
                    <tr key={o.id} className={o.id === props.selectedId ? "selected" : ""}>
                      <td>
                        <button className="link" onClick={() => props.onSelect(o.id)} title={o.id}>
                          {shortId(o.id)}
                        </button>
                      </td>
                      <td>{o.supplier_id}</td>
                      <td>{o.total_quantity}</td>
                      <td><StatusBadge status={o.status} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </>
          )
        }
      </Async>
      <button onClick={reload}>Refresh</button>
    </section>
  );
}
