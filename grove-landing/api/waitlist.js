// POST /api/waitlist { email }  -> relays the signup to the FloraGrove API (which stores it and rate limits it).
// GET  /api/waitlist            -> wakes the API (a free-plan server sleeps when idle), so it is awake by the time
//                                  the visitor has typed their email.
//
// This function holds no database login. It needs two Vercel environment variables:
//   API_URL                the API's public address, no trailing slash, e.g. https://grove-api.onrender.com
//   LANDING_SHARED_SECRET  the same value as on the API; it lets the API count signups per visitor instead of
//                          counting every visitor as this function's address
const EMAIL = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;
const RELAY_TIMEOUT_MS = 9000; // Vercel's free plan stops a function at 10 seconds
const WAKE_WAIT_MS = 1000;

function apiUrl() {
  const raw = String(process.env.API_URL || '').trim().replace(/\/+$/, '');
  return /^https?:\/\//.test(raw) ? raw : '';
}

function visitorIp(req) {
  const h = (req && req.headers) || {};
  const real = String(h['x-real-ip'] || '').trim();
  const first = String(h['x-forwarded-for'] || '').split(',')[0].trim();
  return (real || first).slice(0, 64);
}

module.exports = async (req, res) => {
  if (req.method !== 'POST' && req.method !== 'GET') {
    res.setHeader('Allow', 'GET, POST');
    return res.status(405).json({ error: 'method_not_allowed' });
  }
  const base = apiUrl();

  if (req.method === 'GET') {
    if (base) {
      // Start the request, then answer; the API keeps waking up even though we stop listening.
      const wake = fetch(`${base}/healthz`).catch(() => {});
      await Promise.race([wake, new Promise((r) => setTimeout(r, WAKE_WAIT_MS))]);
    }
    return res.status(204).end();
  }

  const email = String((req.body && req.body.email) || '').trim().toLowerCase();
  if (!EMAIL.test(email) || email.length > 254) {
    return res.status(400).json({ error: 'invalid_email' });
  }
  if (!base) {
    console.error('waitlist relay: API_URL is not set');
    return res.status(502).json({ error: 'save_failed' });
  }

  const headers = { 'Content-Type': 'application/json' };
  if (process.env.LANDING_SHARED_SECRET) headers['X-Landing-Key'] = process.env.LANDING_SHARED_SECRET;
  const ip = visitorIp(req);
  if (ip) headers['X-Visitor-IP'] = ip;

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), RELAY_TIMEOUT_MS);
  try {
    const r = await fetch(`${base}/api/waitlist`, {
      method: 'POST',
      headers,
      body: JSON.stringify({ email, source: 'landing' }),
      signal: controller.signal,
    });
    if (r.ok) return res.status(200).json({ ok: true });
    if (r.status === 429) {
      const wait = r.headers && r.headers.get && r.headers.get('retry-after');
      if (wait) res.setHeader('Retry-After', wait);
      return res.status(429).json({ error: 'rate_limited' });
    }
    console.error('waitlist relay: the API answered', r.status);
  } catch (e) {
    // The name only (AbortError, TypeError...): nothing from the message, which can name internal hosts.
    console.error('waitlist relay failed:', e && e.name);
  } finally {
    clearTimeout(timer);
  }
  return res.status(502).json({ error: 'save_failed' });
};
