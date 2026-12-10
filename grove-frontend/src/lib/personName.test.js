import { personName, greeting } from './personName';

test('a name the person gave is used as it is; a username standing in for one is not a name', () => {
  expect(personName({ display_name: ' Mary Ann ', username: 'mary' })).toBe('Mary Ann');
  expect(personName({ display_name: 'maya.r88', username: 'maya.r88' })).toBe('');
  expect(personName({ display_name: '', username: 'maya' })).toBe('');
  expect(personName(null)).toBe('');
});

test('an old account\'s name guessed from its email is not a name the person gave', () => {
  const old = { email: 'espositohillary@gmail.com', display_name: 'Espositohillary', username: 'espositohillary-2965', created_at: '2026-11-02T10:00:00+00:00' };
  expect(personName(old)).toBe('');
  expect(personName({ ...old, email: 'maya.r88@x.com', display_name: 'Maya' })).toBe('');
  // The same name on an old account is kept once it no longer matches the guess (edited in Profile).
  expect(personName({ ...old, display_name: 'Hillary' })).toBe('Hillary');
  // From the deploy that stopped guessing, a name that matches the email is one the person typed.
  expect(personName({ ...old, email: 'hillary@x.com', display_name: 'Hillary', created_at: '2026-12-09T20:00:00+00:00' })).toBe('Hillary');
  expect(personName({ ...old, created_at: '2026-12-09T20:00:00Z' })).toBe('Espositohillary');
  // No creation date to go on: keep the name.
  expect(personName({ ...old, created_at: undefined })).toBe('Espositohillary');
});

test('the greeting follows the clock and leaves out a missing name', () => {
  const at = (h) => new Date(2026, 11, 9, h);
  expect(greeting('Hillary', at(0))).toBe('Good morning, Hillary');
  expect(greeting('Hillary', at(11))).toBe('Good morning, Hillary');
  expect(greeting('Hillary', at(12))).toBe('Good afternoon, Hillary');
  expect(greeting('Hillary', at(17))).toBe('Good afternoon, Hillary');
  expect(greeting('Hillary', at(18))).toBe('Good evening, Hillary');
  expect(greeting('', at(9))).toBe('Good morning');
});
