import { setFileToken, clearFileToken, currentFileToken, fileUrl, fileTokenNeedsRefresh } from './fileToken';

const BASE = 'https://api.example.test/api';
const PATH = 'grove-app/uploads/u1/own.png';

afterEach(() => clearFileToken());

test('a photo link carries the file token, not the sign-in token', () => {
  localStorage.setItem('grove_access_token', 'SIGN-IN-TOKEN');
  setFileToken('FILE-TOKEN', 1800, 0);
  const url = fileUrl(BASE, PATH, 0);
  expect(url).toBe(`${BASE}/files/${PATH}?ft=FILE-TOKEN`);
  expect(url).not.toContain('SIGN-IN-TOKEN');
  expect(url).not.toContain('auth=');
  localStorage.removeItem('grove_access_token');
});

test('with no file token yet the link is the bare file address', () => {
  expect(fileUrl(BASE, PATH, 0)).toBe(`${BASE}/files/${PATH}`);
});

test('a token that is about to run out is not put in a link', () => {
  setFileToken('FILE-TOKEN', 1800, 0);
  expect(currentFileToken(1800 * 1000 - 10 * 1000)).toBeNull(); // inside the last 30 seconds
  expect(currentFileToken(1800 * 1000 - 60 * 1000)).toBe('FILE-TOKEN');
  expect(fileUrl(BASE, PATH, 1800 * 1000)).toBe(`${BASE}/files/${PATH}`);
});

test('signing out forgets the token', () => {
  setFileToken('FILE-TOKEN', 1800, 0);
  clearFileToken();
  expect(currentFileToken(0)).toBeNull();
});

test('a token with odd characters is encoded so it cannot change the link', () => {
  setFileToken('a&b=c d', 1800, 0);
  expect(fileUrl(BASE, PATH, 0)).toBe(`${BASE}/files/${PATH}?ft=a%26b%3Dc%20d`);
});

test('an empty path gives no link and a full web address is passed through untouched', () => {
  setFileToken('FILE-TOKEN', 1800, 0);
  expect(fileUrl(BASE, '', 0)).toBeNull();
  expect(fileUrl(BASE, null, 0)).toBeNull();
  expect(fileUrl(BASE, 'https://photos.example.test/a.jpg', 0)).toBe('https://photos.example.test/a.jpg');
});

// ---- when to ask for a fresh one (a tab that sat in the background may have missed its timer) ----

test('with no token a fresh one is needed', () => {
  expect(fileTokenNeedsRefresh(0)).toBe(true);
});

test('a token with plenty of time left is not refreshed', () => {
  setFileToken('FILE-TOKEN', 1800, 0);
  expect(fileTokenNeedsRefresh(5 * 60 * 1000)).toBe(false);   // 25 minutes left
  expect(fileTokenNeedsRefresh(10 * 60 * 1000)).toBe(false);  // exactly 20 minutes left
});

test('a token with under 20 minutes left, or already spent, is refreshed', () => {
  setFileToken('FILE-TOKEN', 1800, 0);
  expect(fileTokenNeedsRefresh(11 * 60 * 1000)).toBe(true);
  expect(fileTokenNeedsRefresh(31 * 60 * 1000)).toBe(true);
});
