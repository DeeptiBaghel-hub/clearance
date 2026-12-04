import { useEffect, useState } from 'react';
import { useAuth } from './AuthContext.jsx';
import Audit from './components/Audit.jsx';
import Chat from './components/Chat.jsx';
import Login from './components/Login.jsx';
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

const routeFromHash = () => (window.location.hash === '#/audit' ? 'audit' : 'chat');

export default function App() {
  const { user, loading, logout } = useAuth();
  const [route, setRoute] = useState(routeFromHash());

  useEffect(() => {
    const onHash = () => setRoute(routeFromHash());
    window.addEventListener('hashchange', onHash);
    return () => window.removeEventListener('hashchange', onHash);
  }, []);

  useEffect(() => {
    document.title = route === 'audit' ? 'Audit log · Clearance' : 'Clearance';
  }, [route]);

  if (loading) return <Splash />;
  if (!user) return <Login />;

  const page = route === 'audit' && user.canAudit ? 'audit' : 'chat'; // non-admins can't open the audit page

  return (
    <div className="shell">
      <header className="topbar">
        <p className="wordmark">Clearance</p>
        <nav aria-label="Main">
          <a href="#/" aria-current={page === 'chat' ? 'page' : undefined}>Ask</a>
          {user.canAudit && <a href="#/audit" aria-current={page === 'audit' ? 'page' : undefined}>Audit log</a>}
        </nav>
        <div className="topbar-user">
          <span className="user-name">{user.name}</span>
          <ThemeToggle />
          <button className="textlink" onClick={logout}>Sign out</button>
        </div>
      </header>
      <main>{page === 'audit' ? <Audit /> : <Chat key={user.email} />}</main>
    </div>
  );
}
