import { useState } from 'react';
import { DEPARTMENTS } from '../constants.js';

const deptLabel = (key) => DEPARTMENTS.find((d) => d.key === key)?.label ?? key;

function withCitations(text, onPick, active) {
  return text.split(/(\[\d+\])/g).map((part, i) => {
    const m = part.match(/^\[(\d+)\]$/);
    if (!m) return part;
    const n = Number(m[1]);
    return (
      <button key={i} className={`cite${active === n ? ' on' : ''}`} onClick={() => onPick(active === n ? null : n)} aria-label={`Source ${n}`}>
        {n}
      </button>
    );
  });
}

export default function Answer({ final }) {
  const [active, setActive] = useState(null);
  const answered = final.outcome === 'answered';

  return (
    <div className={`answer ${final.outcome}`}>
      <p className="answer-text">
        {answered ? withCitations(final.answer, setActive, active) : final.answer}
      </p>
      {final.rewrites > 0 && (
        <p className="answer-note">The first search found nothing useful, so the agent rewrote it {final.rewrites} {final.rewrites === 1 ? 'time' : 'times'}.</p>
      )}
      {answered && final.citations.length > 0 && (
        <ul className="sources" aria-label="Sources">
          {final.citations.map((c) => (
            <li key={c.n} className={active === c.n ? 'on' : ''}>
              <span className="source-n">{c.n}</span>
              <div>
                <p className="source-title">{c.title} <span className="chip">{deptLabel(c.department)}</span></p>
                <p className="source-snippet">{c.snippet}</p>
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
