import { useState, type FormEvent } from "react";
import { signIn } from "../api/auth";
import type { Me } from "../api/client";

export function LoginForm(props: { notice: string | null; onSignedIn: (me: Me) => void }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async (event: FormEvent) => {
    event.preventDefault(); // stay on the page: we call the API ourselves
    setBusy(true);
    setError(null);
    const result = await signIn(email, password);
    setBusy(false);
    setPassword(""); // do not keep the password in memory longer than needed
    if (result.ok) props.onSignedIn(result.me);
    else setError(result.message);
  };

  return (
    <section className="card">
      <h2>Sign in</h2>
      {props.notice && <p className="muted">{props.notice}</p>}
      <form onSubmit={(e) => void submit(e)}>
        <label>
          Email
          <input type="email" autoComplete="username" required value={email}
            onChange={(e) => setEmail(e.target.value)} />
        </label>
        <label>
          Password
          <input type="password" autoComplete="current-password" required maxLength={128}
            value={password} onChange={(e) => setPassword(e.target.value)} />
        </label>
        {error && <p className="error">{error}</p>}
        <button type="submit" disabled={busy}>{busy ? "Signing in…" : "Sign in"}</button>
      </form>
    </section>
  );
}
