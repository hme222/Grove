// Saying goodbye to a plant. The reasons match what the server accepts (ARCHIVE_REASON_PATTERN), and each has a short,
// kind line for the moment after. A plant dying is the most common reason a new owner leaves, so that line never blames.
export const ARCHIVE_REASONS = [
  { value: 'died', label: 'It died' },
  { value: 'gave_away', label: 'I gave it away' },
  { value: 'moved', label: 'I moved' },
  { value: 'not_for_me', label: 'It wasn’t for me' },
  { value: 'other', label: 'Something else' },
];

export const KIND_NOTE_DIED = 'I’m sorry. Plants die, and it’s how most of us learn.';

export function farewellFor(name, reason) {
  const who = (name || '').trim();
  const start = who || 'Your plant';
  const lower = who || 'your plant';
  switch (reason) {
    case 'died': return `Goodbye, ${lower}. Plants die, and it’s how most of us learn.`;
    case 'gave_away': return `${start} is off to a new home.`;
    case 'moved': return `Safe travels, ${lower}.`;
    case 'not_for_me': return `${start} is archived. Not every plant is the right fit.`;
    default: return `${start} is archived.`;
  }
}
