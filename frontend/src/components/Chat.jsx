import { useEffect, useRef, useState } from 'react';
import { streamChat } from '../api.js';
import { useAuth } from '../AuthContext.jsx';
import { DEPARTMENTS, EXAMPLES, ROLE_LABEL, TENANT_LABEL } from '../constants.js';
import Answer from './Answer.jsx';
import Trace from './Trace.jsx';

function Clearance({ user }) {
  return (
    <aside className="clearance" aria-label="Your clearance">
      <h2 className="rail-title">Your clearance</h2>
      <p className="who">{TENANT_LABEL[user.tenant] ?? user.tenant} · {ROLE_LABEL[user.role] ?? user.role}</p>
      <ul className="depts">
        {DEPARTMENTS.map((d) => {
          const ok = user.departments.includes(d.key);
          return (
            <li key={d.key} className={ok ? 'ok' : 'no'}>
              <span>{d.label}</span>
              <span>{ok ? 'Allowed' : 'No access'}</span>
            </li>
          );
        })}
      </ul>
      <p className="rail-note">
        Searches only cover your company’s documents in the departments marked Allowed. Everything else is excluded
        before the AI sees anything.
      </p>
    </aside>
  );
}

export default function Chat() {
  const { user } = useAuth();
  const [question, setQuestion] = useState('');
  const [turns, setTurns] = useState([]);
  const [error, setError] = useState('');
  const inputRef = useRef(null);
  const abortRef = useRef(null);
  const endRef = useRef(null);
  const busy = turns.at(-1)?.status === 'running';

  useEffect(() => () => abortRef.current?.abort(), []);

  useEffect(() => {
    const onKey = (e) => {
      const t = e.target;
      const typing = t.isContentEditable || ['INPUT', 'TEXTAREA', 'SELECT'].includes(t.tagName);
      if (e.key === '/' && !typing && !e.metaKey && !e.ctrlKey && !e.altKey) {
        e.preventDefault();
        inputRef.current?.focus();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  const patch = (id, fn) => setTurns((all) => all.map((t) => (t.id === id ? fn(t) : t)));

  const ask = async (text) => {
    const q = text.trim();
    if (q.length < 3 || busy) return;
    setError('');
    setQuestion('');
    const id = crypto.randomUUID();
    setTurns((all) => [...all, { id, question: q, steps: [], final: null, error: '', status: 'running' }]);
    setTimeout(() => endRef.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' }), 50);

    abortRef.current = new AbortController();
    try {
      await streamChat(q, (ev) => {
        if (ev.type === 'step') patch(id, (t) => ({ ...t, steps: [...t.steps, ev] }));
        else if (ev.type === 'final') patch(id, (t) => ({ ...t, final: ev, status: 'done' }));
        else if (ev.type === 'error') patch(id, (t) => ({ ...t, error: ev.message, status: 'done' }));
      }, abortRef.current.signal);
      patch(id, (t) => (t.status === 'running' ? { ...t, status: 'done', error: t.final ? '' : 'The answer did not finish.' } : t));
    } catch (err) {
      patch(id, (t) => ({ ...t, status: 'done', error: err.message }));
      if (err.status === 429) setError(err.message);
    }
  };

  const examples = EXAMPLES[user.role] ?? [];

  return (
    <div className="page chat-page">
      <div className="chat-main">
        <form className="ask" onSubmit={(e) => { e.preventDefault(); ask(question); }}>
          <label htmlFor="q" className="sr-only">Your question</label>
          <input
            id="q"
            ref={inputRef}
            className="ask-input"
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            placeholder="Ask about a policy, a process, a number…"
            maxLength={500}
            autoComplete="off"
            disabled={busy}
          />
          <button className="btn" disabled={busy || question.trim().length < 3}>{busy ? 'Working…' : 'Ask'}</button>
        </form>

        {error && <p className="notice" role="alert">{error}</p>}

        {turns.length === 0 && (
          <div className="examples-block">
            <p className="examples-title">Try asking</p>
            <ul className="examples">
              {examples.filter(([, restricted]) => !restricted).map(([q]) => (
                <li key={q}><button className="textlink" onClick={() => ask(q)}>{q}</button></li>
              ))}
            </ul>
            {examples.some(([, r]) => r) && (
              <>
                <p className="examples-title">Outside your role (it should refuse)</p>
                <ul className="examples">
                  {examples.filter(([, restricted]) => restricted).map(([q]) => (
                    <li key={q}><button className="textlink" onClick={() => ask(q)}>{q}</button></li>
                  ))}
                </ul>
              </>
            )}
            <p className="hint-keys">Press <kbd>/</kbd> to jump to the question box</p>
          </div>
        )}

        <div className="turns">
          {turns.map((t) => (
            <section key={t.id} className="turn" aria-label={t.question}>
              <h2 className="turn-q">{t.question}</h2>
              <Trace steps={t.steps} running={t.status === 'running'} />
              {t.final && <Answer final={t.final} />}
              {t.error && <p className="notice" role="alert">{t.error}</p>}
            </section>
          ))}
          <div ref={endRef} />
        </div>
      </div>
      <Clearance user={user} />
    </div>
  );
}
