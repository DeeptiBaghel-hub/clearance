import assert from 'node:assert/strict';
import { test } from 'node:test';
import { parseSSE } from './sse.js';

test('parses complete events', () => {
  const { events, rest } = parseSSE('data: {"a":1}\n\ndata: {"b":2}\n\n');
  assert.deepEqual(events, [{ a: 1 }, { b: 2 }]);
  assert.equal(rest, '');
});

test('keeps an incomplete event for the next chunk', () => {
  const first = parseSSE('data: {"a":1}\n\ndata: {"b"');
  assert.deepEqual(first.events, [{ a: 1 }]);
  const second = parseSSE(first.rest + ':2}\n\n');
  assert.deepEqual(second.events, [{ b: 2 }]);
});

test('survives a chunk boundary in the middle of the blank line', () => {
  const first = parseSSE('data: {"a":1}\n');
  assert.deepEqual(first.events, []);
  assert.deepEqual(parseSSE(first.rest + '\n').events, [{ a: 1 }]);
});

test('ignores malformed and comment-only events', () => {
  const { events } = parseSSE(': ping\n\ndata: not json\n\ndata: {"ok":true}\n\n');
  assert.deepEqual(events, [{ ok: true }]);
});

test('handles text with escaped newlines and unicode inside json', () => {
  const { events } = parseSSE('data: {"answer":"line1\\nline2 \u20b9"}\n\n');
  assert.equal(events[0].answer, 'line1\nline2 \u20b9');
});
