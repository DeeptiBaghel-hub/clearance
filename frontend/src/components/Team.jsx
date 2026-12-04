import { useEffect, useState } from 'react';
import { createUser, getUsers } from '../api.js';
import { ROLE_LABEL } from '../constants.js';

const ROLES = ['employee', 'hr', 'finance', 'admin'];

export default function Team() {
  const [users, setUsers] = useState(null);
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [role, setRole] = useState('employee');
  const [temporaryPassword, setTemporaryPassword] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const refresh = async () => setUsers((await getUsers()).users);
  useEffect(() => {
    refresh().catch((err) => setError(err.message));
  }, []);

  const submit = async (event) => {
    event.preventDefault();
    setBusy(true);
    setError('');
    setTemporaryPassword('');
    try {
      const result = await createUser({ name, email, role });
      setTemporaryPassword(result.temporaryPassword);
      setName('');
      setEmail('');
      setRole('employee');
      await refresh();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="page team">
      <h1 className="page-title">Company team</h1>
      <p className="muted lede">
        Add accounts to your company. New employees must change their temporary password before they can use the app.
        Their role controls which departments they can search.
      </p>

      <form className="document-form" onSubmit={submit}>
        <h2>Add a team member</h2>
        <div className="field">
          <label htmlFor="member-name">Name</label>
          <input id="member-name" value={name} onChange={(event) => setName(event.target.value)} maxLength={120} required />
        </div>
        <div className="field">
          <label htmlFor="member-email">Work email</label>
          <input id="member-email" type="email" value={email} onChange={(event) => setEmail(event.target.value)} maxLength={254} required />
        </div>
        <div className="field">
          <label htmlFor="member-role">Role</label>
          <select id="member-role" value={role} onChange={(event) => setRole(event.target.value)}>
            {ROLES.map((item) => <option key={item} value={item}>{ROLE_LABEL[item]}</option>)}
          </select>
        </div>
        {error && <p className="form-error" role="alert">{error}</p>}
        <button className="btn" disabled={busy}>{busy ? 'Creating account…' : 'Create account'}</button>
      </form>

      {temporaryPassword && (
        <section className="temporary-password" aria-live="polite">
          <h2>Share this temporary password securely</h2>
          <p>It is shown only once. The employee must change it at first sign-in.</p>
          <code>{temporaryPassword}</code>
        </section>
      )}

      <section className="document-list" aria-labelledby="team-heading">
        <h2 id="team-heading">Company accounts</h2>
        {users === null ? <p className="muted">Loading…</p> : (
          <ul>
            {users.map((user) => (
              <li key={user.email}>
                <span><strong>{user.name}</strong><span className="sub">{user.email}</span></span>
                <span className="team-role">{ROLE_LABEL[user.role] ?? user.role}</span>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
