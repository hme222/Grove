import { personName, greeting } from './personName';

test('a name the person gave is used as it is; a username standing in for one is not a name', () => {
  expect(personName({ display_name: ' Mary Ann ', username: 'mary' })).toBe('Mary Ann');
  expect(personName({ display_name: 'maya.r88', username: 'maya.r88' })).toBe('');
  expect(personName({ display_name: '', username: 'maya' })).toBe('');
  expect(personName(null)).toBe('');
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
