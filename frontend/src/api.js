import { parseSSE } from './sse.js';

const BASE = import.meta.env.VITE_API_URL || '/api';
const STARTING = 'The server is starting up. Please try again in a moment.';

let onUnauthorized = () => {};
export const setUnauthorizedHandler = (fn) => {
  onUnauthorized = fn;
};

const fail = (message, status) => Object.assign(new Error(message), { status });

// FastAPI sends {"detail": "..."} (or a list for validation errors).
function messageFrom(body, status) {
  if (typeof body?.detail === 'string') return body.detail;
  if (Array.isArray(body?.detail)) return 'Please enter a question between 3 and 500 characters.';
  return status >= 502 && status <= 504 ? STARTING : `Request failed (${status})`;
}

async function request(path, options = {}) {
  let res;
  try {
    res = await fetch(`${BASE}${path}`, {
      credentials: 'include',
      headers: { 'Content-Type': 'application/json' },
      ...options,
    });
  } catch {
    throw fail('Could not reach the server. Check your connection and try again.', 0);
  }
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    if (res.status === 401 && !path.startsWith('/auth/')) onUnauthorized();
    throw fail(messageFrom(body, res.status), res.status);
  }
  if (res.status === 204) return null;
  return res.json().catch(() => {
    throw fail(STARTING, 503);
  });
}

export const login = (email, password) =>
  request('/auth/login', { method: 'POST', body: JSON.stringify({ email, password }) });
export const logout = () => request('/auth/logout', { method: 'POST' });
export const getMe = () => request('/auth/me');
export const getAudit = () => request('/audit?limit=100');
export const getUsers = () => request('/users');
export const createUser = (user) =>
  request('/users', { method: 'POST', body: JSON.stringify(user) });
export const changePassword = (currentPassword, newPassword) =>
  request('/auth/change-password', {
    method: 'POST',
    body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }),
  });
export const getDocuments = () => request('/documents');
export const uploadDocument = (document) =>
  request('/documents', { method: 'POST', body: JSON.stringify(document) });
export const deleteDocument = (id) =>
  request(`/documents/${encodeURIComponent(id)}`, { method: 'DELETE' });

/** Streams the agent's progress for one question. Calls onEvent for every event; resolves when the stream ends. */
export async function streamChat(question, onEvent, signal) {
  let res;
  try {
    res = await fetch(`${BASE}/chat`, {
      method: 'POST',
      credentials: 'include',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ question }),
      signal,
    });
  } catch (err) {
    if (err.name === 'AbortError') return;
    throw fail('Could not reach the server. Check your connection and try again.', 0);
  }
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    if (res.status === 401) onUnauthorized();
    throw fail(messageFrom(body, res.status), res.status);
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const parsed = parseSSE(buffer);
      buffer = parsed.rest;
      parsed.events.forEach(onEvent);
    }
  } catch (err) {
    if (err.name !== 'AbortError') throw fail('The connection was interrupted. Please ask again.', 0);
  }
}
