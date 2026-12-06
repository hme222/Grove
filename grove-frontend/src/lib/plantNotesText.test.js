import { formatPlantNotes } from './plantNotesText';

const DATA = {
  exported_at: '2026-12-06T10:00:00+00:00',
  account: { username: 'maya', display_name: 'Maya', email: 'maya@x.com', joined: '2026-01-05T00:00:00+00:00' },
  plants: [
    { name: 'Big Leafy', species: 'Monstera', latin_name: 'Monstera deliciosa', room: 'Living room', notes: 'Likes the east window',
      added: '2026-02-01T00:00:00+00:00', archived: false,
      care: [{ action: 'mist', date: '2026-02-03T09:00:00+00:00', notes: '' }, { action: 'water', date: '2026-02-10T09:00:00+00:00', notes: 'Soil was dry' }] },
    { name: 'Pothos', species: 'Pothos', latin_name: '', room: '', notes: '', added: '2026-03-01T00:00:00+00:00', archived: true, archive_reason: 'died', care: [] },
  ],
};

test('starts with a plain heading that says whose notes and when', () => {
  const text = formatPlantNotes(DATA);
  expect(text.split('\n')[0]).toBe('FloraGrove plant notes for Maya');
  expect(text).toContain('Saved December 6, 2026');
});

test('lists each plant with its species, room, notes and the day it was added', () => {
  const text = formatPlantNotes(DATA);
  expect(text).toContain('Big Leafy (Monstera, Monstera deliciosa)');
  expect(text).toContain('Room: Living room');
  expect(text).toContain('Notes: Likes the east window');
  expect(text).toContain('Added: 2026-02-01');
});

test('care history is one dated line each, with the note when there is one', () => {
  const text = formatPlantNotes(DATA);
  expect(text).toContain('2026-02-03  mist');
  expect(text).toContain('2026-02-10  water: Soil was dry');
  expect(text.indexOf('2026-02-03')).toBeLessThan(text.indexOf('2026-02-10'));
});

test('an archived plant says so and, if known, why, in words', () => {
  const text = formatPlantNotes(DATA);
  expect(text).toContain('Pothos');
  expect(text).toContain('Archived (it died)');
});

test('empty fields are left out rather than printed as blanks', () => {
  const text = formatPlantNotes(DATA);
  const pothos = text.slice(text.indexOf('Pothos'));
  expect(pothos).not.toMatch(/Room:|Notes:|Care history/);
});

test('is readable text, not JSON or ids', () => {
  const text = formatPlantNotes(DATA);
  expect(text).not.toMatch(/[{}]|"plants"|_id/);
});

test('with no plants it says so', () => {
  expect(formatPlantNotes({ ...DATA, plants: [] })).toContain('No plants yet.');
});

test('a missing display name falls back to the username', () => {
  const text = formatPlantNotes({ ...DATA, account: { ...DATA.account, display_name: '' } });
  expect(text.split('\n')[0]).toBe('FloraGrove plant notes for maya');
});

test('a plant without a nickname is not printed as "Pothos (Pothos)"', () => {
  const text = formatPlantNotes(DATA);
  expect(text).toContain('Pothos\n');
  expect(text).not.toContain('Pothos (Pothos)');
});
