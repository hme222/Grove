import { ARCHIVE_REASONS, farewellFor } from './plantGoodbye';

test('offers the five reasons the server accepts, in plain words, and "something else" last', () => {
  expect(ARCHIVE_REASONS.map((r) => r.value)).toEqual(['died', 'gave_away', 'moved', 'not_for_me', 'other']);
  expect(ARCHIVE_REASONS.map((r) => r.label)).toEqual(['It died', 'I gave it away', 'I moved', 'It wasn’t for me', 'Something else']);
});

test('a plant that died is met with kindness and no blame', () => {
  const line = farewellFor('Monstera', 'died');
  expect(line).toBe('Goodbye, Monstera. Plants die, and it’s how most of us learn.');
  expect(line).not.toMatch(/fail|should have|your fault|mistake/i);
});

test('each other reason has its own short line, and no reason is just a plain confirmation', () => {
  expect(farewellFor('Pothos', 'gave_away')).toBe('Pothos is off to a new home.');
  expect(farewellFor('Pothos', 'moved')).toBe('Safe travels, Pothos.');
  expect(farewellFor('Pothos', 'not_for_me')).toBe('Pothos is archived. Not every plant is the right fit.');
  expect(farewellFor('Pothos', 'other')).toBe('Pothos is archived.');
  expect(farewellFor('Pothos', null)).toBe('Pothos is archived.');
  expect(farewellFor('Pothos', 'nonsense')).toBe('Pothos is archived.');
});

test('a missing name falls back to "Your plant"', () => {
  expect(farewellFor('', 'moved')).toBe('Safe travels, your plant.');
  expect(farewellFor(undefined, null)).toBe('Your plant is archived.');
});
