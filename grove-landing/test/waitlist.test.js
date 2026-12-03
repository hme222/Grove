// The landing page's waitlist function relays signups to the FloraGrove API. It holds no database login.
// Run with: node --test test/
const test = require('node:test');
const assert = require('node:assert');

const handler = require('../api/waitlist.js');

function res() {
  const r = { statusCode: 200, headers: {}, body: undefined, ended: false };
  r.status = (c) => { r.statusCode = c; return r; };
  r.setHeader = (k, v) => { r.headers[k.toLowerCase()] = v; return r; };
  r.json = (b) => { r.body = b; r.ended = true; return r; };
  r.end = () => { r.ended = true; return r; };
  return r;
}

function req(method, body, headers = {}) {
  return { method, body, headers };
}

function withEnv(env, fn) {
  return async () => {
    const saved = { ...process.env };
    const realFetch = globalThis.fetch;
    Object.assign(process.env, { API_URL: 'https://api.example.com', LANDING_SHARED_SECRET: 'shh-secret' }, env);
    for (const k of Object.keys(env)) if (env[k] === undefined) delete process.env[k];
    try { await fn(); } finally {
      process.env = saved;
      globalThis.fetch = realFetch;
    }
  };
}

function fakeFetch(impl) {
  const calls = [];
  globalThis.fetch = async (url, opts) => { calls.push({ url, opts }); return impl(url, opts); };
  return calls;
}

test('a valid email is relayed to the API with the shared secret and the visitor address', withEnv({}, async () => {
  const calls = fakeFetch(() => ({ ok: true, status: 200, json: async () => ({ status: 'ok' }) }));
  const r = res();
  await handler(req('POST', { email: ' Maya@Example.com ' }, { 'x-forwarded-for': '203.0.113.7, 10.0.0.1' }), r);
  assert.strictEqual(r.statusCode, 200);
  assert.deepStrictEqual(r.body, { ok: true });
  assert.strictEqual(calls.length, 1);
  assert.strictEqual(calls[0].url, 'https://api.example.com/api/waitlist');
  assert.deepStrictEqual(JSON.parse(calls[0].opts.body), { email: 'maya@example.com', source: 'landing' });
  assert.strictEqual(calls[0].opts.headers['X-Landing-Key'], 'shh-secret');
  assert.strictEqual(calls[0].opts.headers['X-Visitor-IP'], '203.0.113.7');
}));

test('the visitor address prefers the platform header over a forwarded list', withEnv({}, async () => {
  const calls = fakeFetch(() => ({ ok: true, status: 200, json: async () => ({}) }));
  await handler(req('POST', { email: 'a@b.co' }, { 'x-real-ip': '198.51.100.9', 'x-forwarded-for': '1.1.1.1' }), res());
  assert.strictEqual(calls[0].opts.headers['X-Visitor-IP'], '198.51.100.9');
}));

test('a bad email is refused without calling the API', withEnv({}, async () => {
  const calls = fakeFetch(() => { throw new Error('should not be called'); });
  for (const email of ['', 'nope', 'a@b', 'x'.repeat(250) + '@b.co', undefined, { $ne: '' }]) {
    const r = res();
    await handler(req('POST', { email }), r);
    assert.strictEqual(r.statusCode, 400);
    assert.deepStrictEqual(r.body, { error: 'invalid_email' });
  }
  assert.strictEqual(calls.length, 0);
}));

test('only POST and GET are accepted', withEnv({}, async () => {
  const r = res();
  await handler(req('DELETE'), r);
  assert.strictEqual(r.statusCode, 405);
  assert.strictEqual(r.headers.allow, 'GET, POST');
}));

test('a rate limit from the API is passed on with its wait time', withEnv({}, async () => {
  fakeFetch(() => ({ ok: false, status: 429, headers: { get: (h) => (h.toLowerCase() === 'retry-after' ? '120' : null) }, json: async () => ({}) }));
  const r = res();
  await handler(req('POST', { email: 'a@b.co' }), r);
  assert.strictEqual(r.statusCode, 429);
  assert.strictEqual(r.headers['retry-after'], '120');
  assert.deepStrictEqual(r.body, { error: 'rate_limited' });
}));

test('an API failure, a network error and a timeout all give the same plain answer', withEnv({}, async () => {
  const failures = [
    () => ({ ok: false, status: 500, json: async () => ({ detail: 'secret internals' }) }),
    () => { throw new Error('ECONNREFUSED internal-host:1234'); },
    () => { const e = new Error('aborted'); e.name = 'AbortError'; throw e; },
  ];
  for (const f of failures) {
    fakeFetch(f);
    const r = res();
    await handler(req('POST', { email: 'a@b.co' }), r);
    assert.strictEqual(r.statusCode, 502);
    assert.deepStrictEqual(r.body, { error: 'save_failed' });
  }
}));

test('with no API address configured the answer is the same plain one, and nothing is fetched', withEnv({ API_URL: undefined }, async () => {
  const calls = fakeFetch(() => { throw new Error('should not be called'); });
  const r = res();
  await handler(req('POST', { email: 'a@b.co' }), r);
  assert.strictEqual(r.statusCode, 502);
  assert.deepStrictEqual(r.body, { error: 'save_failed' });
  assert.strictEqual(calls.length, 0);
}));

test('a trailing slash on the API address is tolerated', withEnv({ API_URL: 'https://api.example.com/' }, async () => {
  const calls = fakeFetch(() => ({ ok: true, status: 200, json: async () => ({}) }));
  await handler(req('POST', { email: 'a@b.co' }), res());
  assert.strictEqual(calls[0].url, 'https://api.example.com/api/waitlist');
}));

test('a GET wakes the API and answers 204 without waiting for it', withEnv({}, async () => {
  const calls = fakeFetch(() => new Promise(() => {})); // never answers: a sleeping server
  const r = res();
  await handler(req('GET'), r);
  assert.strictEqual(r.statusCode, 204);
  assert.strictEqual(calls[0].url, 'https://api.example.com/healthz');
}));

test('the function no longer touches a database', () => {
  const src = require('node:fs').readFileSync(require.resolve('../api/waitlist.js'), 'utf8');
  assert.ok(!/mongodb|MONGO_URL|MongoClient/i.test(src));
});
