/**
 * Splits a growing text buffer into complete Server-Sent Events ("data: {json}\n\n").
 * Returns the parsed events plus whatever is left over (an incomplete event waiting for more bytes).
 */
export function parseSSE(buffer) {
  const parts = buffer.split('\n\n');
  const rest = parts.pop();
  const events = [];
  for (const part of parts) {
    const data = part
      .split('\n')
      .filter((line) => line.startsWith('data: '))
      .map((line) => line.slice(6))
      .join('\n');
    if (!data) continue;
    try {
      events.push(JSON.parse(data));
    } catch {
      /* ignore a malformed event rather than breaking the whole stream */
    }
  }
  return { events, rest };
}
