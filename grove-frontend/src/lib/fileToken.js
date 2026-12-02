// Photo links carry a short-lived file token (?ft=) instead of the sign-in token. A link can end up in a log, a
// referrer or browser history; this token can only read files and it runs out. See GET /api/auth/file-token.

// Treat a token as spent a little early, so a link is never built from one that dies on the way.
const SPARE_MS = 30 * 1000;

let current = null; // { token, expiresAt }

export function setFileToken(token, expiresInSeconds, now = Date.now()) {
  current = token ? { token, expiresAt: now + expiresInSeconds * 1000 } : null;
}

export function clearFileToken() {
  current = null;
}

export function currentFileToken(now = Date.now()) {
  return current && current.expiresAt - SPARE_MS > now ? current.token : null;
}

export function fileUrl(base, path, now = Date.now()) {
  if (!path) return null;
  if (path.startsWith('http')) return path;
  const token = currentFileToken(now);
  return `${base}/files/${path}${token ? `?ft=${encodeURIComponent(token)}` : ''}`;
}
