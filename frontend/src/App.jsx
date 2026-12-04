import { useEffect, useState } from 'react';
import { useAuth } from './AuthContext.jsx';
import Audit from './components/Audit.jsx';
import Chat from './components/Chat.jsx';
import ChangePassword from './components/ChangePassword.jsx';
import Documents from './components/Documents.jsx';
import Login from './components/Login.jsx';
import Team from './components/Team.jsx';
import ThemeToggle from './components/ThemeToggle.jsx';

function Splash() {
  const [slow, setSlow] = useState(false);
  useEffect(() => {
    const t = setTimeout(() => setSlow(true), 3000);
    return () => clearTimeout(t);
  }, []);
  return (
    <div className="splash" role="status">
      <p>Loading…</p>
      {slow && <p className="splash-note">Waking up the server. The free hosting plan puts it to sleep when it is idle, so the first visit can take up to a minute.</p>}
    </div>
  );
}

const routeFromHash = () => {
  if (window.location.hash === '#/audit') return 'audit';
  if (window.location.hash === '#/documents') return 'documents';
  if (window.location.hash === '#/team') return 'team';
  if (window.location.hash === '#/password') return 'password';
  return 'chat';
};

export default function App() {
  const { user, loading, logout } = useAuth();
  const [route, setRoute] = useState(routeFromHash());

  useEffect(() => {
    const onHash = () => setRoute(routeFromHash());
    window.addEventListener('hashchange', onHash);
    return () => window.removeEventListener('hashchange', onHash);
  }, []);

  useEffect(() => {
    document.title = route === 'audit' ? 'Audit log · Clearance'
      : route === 'documents' ? 'Documents · Clearance'
        : route === 'team' ? 'Team · Clearance'
          : route === 'password' ? 'Change password · Clearance' : 'Clearance';
  }, [route]);

  if (loading) return <Splash />;
  if (!user) return <Login />;

  const page = user.mustChangePassword ? 'password'
    : user.canAudit && ['audit', 'documents', 'team'].includes(route) ? route
      : route === 'password' ? 'password' : 'chat';

  return (
    <div className="shell">
      <header className="topbar">
        <p className="wordmark">Clearance</p>
        <nav aria-label="Main">
          {!user.mustChangePassword && <a href="#/" aria-current={page === 'chat' ? 'page' : undefined}>Ask</a>}
          {!user.mustChangePassword && user.canAudit && <a href="#/audit" aria-current={page === 'audit' ? 'page' : undefined}>Audit log</a>}
          {!user.mustChangePassword && user.canAudit && <a href="#/documents" aria-current={page === 'documents' ? 'page' : undefined}>Documents</a>}
          {!user.mustChangePassword && user.canAudit && <a href="#/team" aria-current={page === 'team' ? 'page' : undefined}>Team</a>}
          <a href="#/password" aria-current={page === 'password' ? 'page' : undefined}>Change password</a>
        </nav>
        <div className="topbar-user">
          <span className="user-name">{user.name}</span>
          <ThemeToggle />
          <button className="textlink" onClick={logout}>Sign out</button>
        </div>
      </header>
      <main>
        {page === 'audit' ? <Audit />
          : page === 'documents' ? <Documents />
            : page === 'team' ? <Team />
              : page === 'password' ? <ChangePassword />
                : <Chat key={user.email} />}
      </main>
    </div>
  );
}
