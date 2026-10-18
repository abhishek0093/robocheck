import { useState, type FormEvent } from "react";
import { ApiError, api } from "./api";

export function SignIn({ onSignedIn }: { onSignedIn: (username: string) => void }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const me = await api.login(username, password);
      onSignedIn(me.username);
    } catch (err) {
      setPassword("");
      setError(err instanceof ApiError && err.status === 401 ? "Username or password is wrong" : (err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="signin-page">
      <form className="signin" onSubmit={submit} aria-labelledby="signin-title">
        <h1 id="signin-title" className="wordmark">roboreview</h1>
        <label>
          Username
          <input autoComplete="username" value={username} onChange={(e) => setUsername(e.target.value)} required autoFocus />
        </label>
        <label>
          Password
          <input type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required />
        </label>
        {error && <div className="signin-error" role="alert">{error}</div>}
        <button className="btn primary wide" type="submit" disabled={busy}>Sign in</button>
      </form>
    </main>
  );
}
