import { useEffect, useState } from 'react';
import { getAudit } from '../api.js';
import { DEPARTMENTS } from '../constants.js';

const OUTCOME = { answered: 'Answered', no_answer: 'Nothing found', direct: 'Reply', error: 'Error' };
const deptLabel = (key) => DEPARTMENTS.find((d) => d.key === key)?.label ?? key;
const when = (ts) => new Date(ts * 1000).toLocaleString('en-IN', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });

export default function Audit() {
  const [entries, setEntries] = useState(null);
  const [error, setError] = useState('');

  useEffect(() => {
    getAudit().then((d) => setEntries(d.entries)).catch((e) => setError(e.message));
  }, []);

  if (error) return <div className="page"><p className="notice" role="alert">{error}</p></div>;
  if (!entries) return <div className="page"><p className="muted">Loading…</p></div>;

  return (
    <div className="page audit">
      <h1 className="page-title">Audit log</h1>
      <p className="muted lede">Every question asked in your company, which documents were retrieved for it, and what was cited. Retrieval is recorded after permission filtering, so nothing here was shown to someone who could not read it.</p>
      {entries.length === 0 ? (
        <p className="muted">No questions have been asked yet.</p>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr><th>When</th><th>Who</th><th>Question</th><th>Outcome</th><th className="num">Time</th></tr>
            </thead>
            <tbody>
              {entries.map((e) => (
                <tr key={e.id}>
                  <td className="nowrap">{when(e.ts)}</td>
                  <td><span className="strong">{e.email}</span><span className="sub">{e.role}</span></td>
                  <td>
                    <details>
                      <summary>{e.question}</summary>
                      <div className="detail">
                        <p><span className="strong">Cleared for:</span> {e.allowed_departments.map(deptLabel).join(', ') || 'nothing'}</p>
                        {e.retrieved.map((r, i) => (
                          <p key={i}><span className="strong">Search {i + 1}:</span> “{r.query}” → {r.chunks.length ? r.chunks.map((c) => `${c.title} (${deptLabel(c.department)})`).join('; ') : 'nothing matched'}</p>
                        ))}
                        <p><span className="strong">Cited:</span> {e.cited.length ? e.cited.join('; ') : 'none'}</p>
                        <p><span className="strong">Answer:</span> {e.answer}</p>
                      </div>
                    </details>
                  </td>
                  <td><span className={`outcome ${e.outcome}`}>{OUTCOME[e.outcome] ?? e.outcome}</span></td>
                  <td className="num nowrap">{(e.latency_ms / 1000).toFixed(1)} s</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
