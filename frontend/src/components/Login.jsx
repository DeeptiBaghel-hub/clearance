import { useState } from 'react';
import { useAuth } from '../AuthContext.jsx';
import { DEMO_ACCOUNTS, DEMO_PASSWORD } from '../constants.js';
import ThemeToggle from './ThemeToggle.jsx';

const SHOW_DEMO = import.meta.env.VITE_SHOW_DEMO_ACCOUNTS !== '0';

export default function Login() {
  const { login } = useAuth();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  const submit = async (e) => {
    e.preventDefault();
    setError('');
    setBusy(true);
    try {
      await login(email, password);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="auth">
      <section className="auth-intro">
        <p className="wordmark">Clearance</p>
        <div>
          <h1>Ask your company’s documents. Everyone only ever sees what their role allows.</h1>
          <p className="auth-lede">
            Access rules are applied inside the search itself, so a document you are not cleared for never reaches the
            AI at all.
          </p>
        </div>
        {SHOW_DEMO && (
          <div className="demo">
            <p className="demo-title">Demo accounts</p>
            <ul>
              {DEMO_ACCOUNTS.map(([addr, name, desc]) => (
                <li key={addr}>
                  <button type="button" className="textlink" onClick={() => { setEmail(addr); setPassword(DEMO_PASSWORD); }}>
                    {name}
                  </button>
                  <span>{desc}</span>
                </li>
              ))}
            </ul>
            <p className="demo-note">Pick one to fill the form, then compare what each person can see.</p>
          </div>
        )}
      </section>

      <section className="auth-panel">
        <ThemeToggle className="auth-theme" />
        <form className="auth-form" onSubmit={submit}>
          <h2>Sign in</h2>
          <div className="field">
            <label htmlFor="email">Email</label>
            <input id="email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="username" required />
          </div>
          <div className="field">
            <label htmlFor="password">Password</label>
            <input id="password" type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" required />
          </div>
          {error && <p className="form-error" role="alert">{error}</p>}
          <button className="btn wide" disabled={busy}>{busy ? 'Signing in…' : 'Sign in'}</button>
        </form>
      </section>
    </div>
  );
}
