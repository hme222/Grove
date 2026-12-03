import { CARDS } from './cards/habitStacking';
import { LESSON_QUIZZES as QUIZZES, LESSON_ACTIONS } from './lessonQuizzes';

const text = (c) => `${c.headline} ${c.body} ${c.cta}`.replace(/<[^>]+>/g, '').replace(/&[a-z]+;/g, "'").toLowerCase();
const all = CARDS.map(text).join(' ');

test('the lesson is still five cards, numbered, and ends on the reminder step', () => {
  expect(CARDS).toHaveLength(5);
  CARDS.forEach((c, i) => expect(c.header).toBe(`Card ${i + 1} of 5`));
  expect(CARDS[4].interactive).toBe(true);
});

test('it teaches picking a day with free time, with Sunday as the example', () => {
  expect(all).toMatch(/sunday/);
  expect(all).toMatch(/free time/);
});

test('it does not say a habit has to be daily or unbreakable', () => {
  expect(all).not.toMatch(/unbreakable|every single day|never skip/);
});

test('it says what to do after a missed day: check when you remember and carry on', () => {
  expect(text(CARDS[4])).toMatch(/miss/);
  expect(text(CARDS[4])).toMatch(/carry on/);
});

test('it suggests starting small', () => {
  expect(all).toMatch(/one plant|start small|quick look/);
});

test('a habit is a time to check; watering still follows the soil', () => {
  expect(all).toMatch(/water only if it.s dry|if the soil is dry/);
  expect(all).not.toMatch(/water every|water on sunday|every sunday, water/);
});

test('the first quiz question uses the Sunday cue instead of the coffee grinder', () => {
  const q = QUIZZES['habit-stacking'][0];
  expect(q.prompt.toLowerCase()).toMatch(/sunday/);
  expect(q.prompt.toLowerCase()).not.toMatch(/grind/);
});

test('the try-it step does not insist on a daily moment', () => {
  expect(LESSON_ACTIONS['habit-stacking'].text.toLowerCase()).not.toMatch(/daily/);
  expect(LESSON_ACTIONS['habit-stacking'].text.toLowerCase()).toMatch(/sunday|week/);
});
