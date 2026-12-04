const nodeClass = (node) =>
  node === 'rewrite_query' ? 'loop' : node === 'no_answer' ? 'stop' : node === 'verify_answer' ? 'check' : '';

export default function Trace({ steps, running }) {
  return (
    <ol className="trace" aria-label="What the agent did" aria-live="polite">
      {steps.map((s, i) => (
        <li key={i} className={`trace-step ${nodeClass(s.node)}`}>
          <span className="trace-label">{s.label}</span>
          <span className="trace-detail">{s.detail}</span>
          <span className="trace-ms">{s.ms} ms</span>
        </li>
      ))}
      {running && (
        <li className="trace-step working">
          <span className="trace-label"><span className="mark">Working</span></span>
        </li>
      )}
    </ol>
  );
}
