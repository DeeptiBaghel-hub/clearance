import { useState } from 'react';
import { useAuth } from '../AuthContext.jsx';

export default function ChangePassword() {
  const { changePassword, user } = useAuth();
  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmation, setConfirmation] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  const submit = async (event) => {
    event.preventDefault();
    setError('');
    if (newPassword !== confirmation) {
      setError('The new passwords do not match.');
      return;
    }
    setBusy(true);
    try {
      await changePassword(currentPassword, newPassword);
      setCurrentPassword('');
      setNewPassword('');
      setConfirmation('');
      window.location.hash = '#/';
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="page password-page">
      <form className="document-form" onSubmit={submit}>
        <h1 className="page-title">{user.mustChangePassword ? 'Set your password' : 'Change password'}</h1>
        {user.mustChangePassword && <p className="muted lede">Change your temporary password to continue.</p>}
        <div className="field">
          <label htmlFor="current-password">Current password</label>
          <input id="current-password" type="password" autoComplete="current-password" value={currentPassword}
            onChange={(event) => setCurrentPassword(event.target.value)} required />
        </div>
        <div className="field">
          <label htmlFor="new-password">New password (at least 12 characters)</label>
          <input id="new-password" type="password" autoComplete="new-password" minLength={12} maxLength={200}
            value={newPassword} onChange={(event) => setNewPassword(event.target.value)} required />
        </div>
        <div className="field">
          <label htmlFor="confirm-password">Confirm new password</label>
          <input id="confirm-password" type="password" autoComplete="new-password" minLength={12} maxLength={200}
            value={confirmation} onChange={(event) => setConfirmation(event.target.value)} required />
        </div>
        {error && <p className="form-error" role="alert">{error}</p>}
        <button className="btn" disabled={busy}>{busy ? 'Saving…' : 'Change password'}</button>
      </form>
    </div>
  );
}
