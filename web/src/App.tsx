import { useEffect, useState } from "react";
import { signOut } from "./api/auth";
import type { Me } from "./api/client";
import { setOnExpired } from "./api/session";
import { ApiStatus } from "./components/ApiStatus";
import { LoginForm } from "./components/LoginForm";
import { OrderDetail } from "./components/OrderDetail";
import { OrderList } from "./components/OrderList";

export default function App() {
  const [me, setMe] = useState<Me | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [listVersion, setListVersion] = useState(0); // bump = the orders list reloads

  // When the API says "your token is no longer valid", go back to the sign-in screen.
  useEffect(() => {
    setOnExpired(() => {
      setMe(null);
      setSelectedId(null);
      setNotice("Your session expired. Please sign in again.");
    });
    return () => setOnExpired(null);
  }, []);

  const leave = () => {
    signOut();
    setMe(null);
    setSelectedId(null);
    setNotice(null);
  };

  return (
    <main>
      <header>
        <div>
          <h1>PartFlow</h1>
          <p className="muted">Purchase orders, shipment notices and documents.</p>
        </div>
        {me && (
          <div className="who">
            <span>{me.email}</span> <span className="badge role">{me.role}</span>{" "}
            <button onClick={leave}>Sign out</button>
          </div>
        )}
      </header>

      {me === null ? (
        <>
          <LoginForm notice={notice} onSignedIn={(user) => { setNotice(null); setMe(user); }} />
          <ApiStatus />
        </>
      ) : (
        <>
          <OrderList selectedId={selectedId} onSelect={setSelectedId} version={listVersion} />
          {selectedId && (
            <OrderDetail
              key={selectedId}
              id={selectedId}
              canSeeAudit={me.role !== "supplier"}
              canSendNotice={me.role === "supplier"}
              canManage={me.role !== "supplier"}
              onOrderChanged={() => setListVersion((v) => v + 1)}
            />
          )}
        </>
      )}
    </main>
  );
}
