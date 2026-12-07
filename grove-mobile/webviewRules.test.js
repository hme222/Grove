// Run with: npm test (Node's built-in runner, no extra packages).
const test = require('node:test');
const assert = require('node:assert/strict');
const { originOf, staysInApp, backAction } = require('./webviewRules');

const APP = 'https://app.floragrove.example';

test('originOf gives scheme, host and port, and nothing for a bad address', () => {
  assert.equal(originOf('https://app.floragrove.example/plants?x=1#y'), APP);
  assert.equal(originOf('https://app.floragrove.example:8443/a'), 'https://app.floragrove.example:8443');
  assert.equal(originOf('not a url'), '');
  assert.equal(originOf(''), '');
  assert.equal(originOf(undefined), '');
});

test('pages of the app itself stay in the app', () => {
  assert.equal(staysInApp(`${APP}/plants`, APP), true);
  assert.equal(staysInApp(`${APP}/care/today?x=1`, APP), true);
  assert.equal(staysInApp('about:blank', APP), true);
});

test('another site, a lookalike or a different scheme or port is sent out of the app', () => {
  assert.equal(staysInApp('https://example.com', APP), false);
  assert.equal(staysInApp('https://app.floragrove.example.evil.test/', APP), false);
  assert.equal(staysInApp('https://evil.test/app.floragrove.example', APP), false);
  assert.equal(staysInApp('http://app.floragrove.example/', APP), false);
  assert.equal(staysInApp('https://app.floragrove.example:8443/', APP), false);
  assert.equal(staysInApp('https://sub.app.floragrove.example/', APP), false);
});

test('mail, phone and app links are never loaded inside the app', () => {
  for (const url of ['mailto:support@floragrove.app', 'tel:5184004590', 'sms:5184004590', 'intent://x#Intent;end', 'javascript:alert(1)', 'file:///etc/passwd', 'data:text/html,hi']) {
    assert.equal(staysInApp(url, APP), false, url);
  }
});

test('with no known app address nothing but a blank page is allowed (never "everything matches nothing")', () => {
  assert.equal(staysInApp('garbage', ''), false);
  assert.equal(staysInApp('', ''), false);
  assert.equal(staysInApp('https://example.com', ''), false);
  assert.equal(staysInApp('about:blank', ''), true);
});

test('Back goes back a page inside the app, and leaves the app only from the first page', () => {
  assert.equal(backAction({ canGoBack: true }), 'goBack');
  assert.equal(backAction({ canGoBack: false }), 'exit');
  assert.equal(backAction({}), 'exit');
  assert.equal(backAction(undefined), 'exit');
});
