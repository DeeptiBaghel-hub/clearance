import { useEffect, useRef, useState } from 'react';
import { deleteDocument, getDocuments, uploadDocument } from '../api.js';
import { DEPARTMENTS } from '../constants.js';

const MAX_FILE_BYTES = 200_000;

export default function Documents() {
  const [documents, setDocuments] = useState(null);
  const [title, setTitle] = useState('');
  const [department, setDepartment] = useState('general');
  const [content, setContent] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const formRef = useRef(null);

  const refresh = async () => {
    const result = await getDocuments();
    setDocuments(result.documents);
  };

  useEffect(() => {
    refresh().catch((err) => setError(err.message));
  }, []);

  const chooseFile = async (event) => {
    const file = event.target.files?.[0];
    if (!file) return;
    setError('');
    setNotice('');
    if (!/\.(md|txt)$/i.test(file.name)) {
      setError('Choose a Markdown (.md) or plain text (.txt) file.');
      event.target.value = '';
      return;
    }
    if (file.size > MAX_FILE_BYTES) {
      setError('Files must be 200 KB or smaller.');
      event.target.value = '';
      return;
    }
    try {
      setContent(await file.text());
      setTitle(file.name.replace(/\.(md|txt)$/i, '').replace(/[-_]+/g, ' '));
    } catch {
      setError('Could not read that file. Try a UTF-8 text file.');
    }
  };

  const submit = async (event) => {
    event.preventDefault();
    setBusy(true);
    setError('');
    setNotice('');
    try {
      const document = await uploadDocument({ title, department, content });
      setDocuments((current) => [...(current ?? []), document]);
      setTitle('');
      setContent('');
      formRef.current?.reset();
      setNotice('Document added. Access is limited to employees cleared for its department.');
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  };

  const revoke = async (document) => {
    if (!window.confirm(`Remove "${document.title}" from search?`)) return;
    setError('');
    setNotice('');
    try {
      await deleteDocument(document.id);
      setDocuments((current) => current.filter((entry) => entry.id !== document.id));
      setNotice(`"${document.title}" was removed from search.`);
    } catch (err) {
      setError(err.message);
    }
  };

  return (
    <div className="page documents">
      <h1 className="page-title">Company documents</h1>
      <p className="muted lede">
        Upload a UTF-8 Markdown or text file, then choose its department. The company is taken from your signed-in
        account; employees only retrieve documents allowed by their role.
      </p>

      <form ref={formRef} className="document-form" onSubmit={submit}>
        <h2>Upload a document</h2>
        <p className="muted">Maximum 200 KB. Do not upload confidential or regulated data to this demo.</p>
        <div className="field">
          <label htmlFor="document-file">Text file</label>
          <input id="document-file" type="file" accept=".md,.txt,text/plain,text/markdown" onChange={chooseFile} />
        </div>
        <div className="field">
          <label htmlFor="document-title">Document title</label>
          <input id="document-title" value={title} onChange={(event) => setTitle(event.target.value)} maxLength={120} required />
        </div>
        <div className="field">
          <label htmlFor="document-department">Who can read it?</label>
          <select id="document-department" value={department} onChange={(event) => setDepartment(event.target.value)}>
            {DEPARTMENTS.map((item) => <option key={item.key} value={item.key}>{item.label}</option>)}
          </select>
        </div>
        <button className="btn" disabled={busy || !title.trim() || !content.trim()}>
          {busy ? 'Uploading…' : 'Add to company knowledge'}
        </button>
      </form>

      {error && <p className="notice" role="alert">{error}</p>}
      {notice && <p className="success-notice" role="status">{notice}</p>}

      <section className="document-list" aria-labelledby="uploaded-heading">
        <h2 id="uploaded-heading">Uploaded documents</h2>
        {documents === null ? <p className="muted">Loading…</p> : documents.length === 0 ? (
          <p className="muted">No company documents uploaded yet.</p>
        ) : (
          <ul>
            {documents.map((document) => (
              <li key={document.id}>
                <span><strong>{document.title}</strong><span className="sub">
                  {DEPARTMENTS.find((item) => item.key === document.department)?.label ?? document.department}
                </span></span>
                <button className="textlink" onClick={() => revoke(document)}>Remove access</button>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
