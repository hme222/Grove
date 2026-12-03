import { keepFreshSession } from './session';

beforeEach(() => localStorage.clear());

test('stores the new tokens when the server hands back a fresh session', () => {
  localStorage.setItem('grove_access_token', 'old-a');
  localStorage.setItem('grove_refresh_token', 'old-r');
  keepFreshSession({ sent: true, access_token: 'new-a', refresh_token: 'new-r' });
  expect(localStorage.getItem('grove_access_token')).toBe('new-a');
  expect(localStorage.getItem('grove_refresh_token')).toBe('new-r');
});

test('leaves the tokens alone when the reply has none', () => {
  localStorage.setItem('grove_access_token', 'old-a');
  localStorage.setItem('grove_refresh_token', 'old-r');
  keepFreshSession({ sent: true });
  keepFreshSession(undefined);
  expect(localStorage.getItem('grove_access_token')).toBe('old-a');
  expect(localStorage.getItem('grove_refresh_token')).toBe('old-r');
});

test('needs both tokens before it replaces either', () => {
  localStorage.setItem('grove_access_token', 'old-a');
  keepFreshSession({ access_token: 'only-a' });
  expect(localStorage.getItem('grove_access_token')).toBe('old-a');
});
