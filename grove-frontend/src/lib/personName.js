// The name a person gave us, or '' when there isn't one. Older accounts may hold the username where a name
// would go; that is not something they chose to be called.
export const MAX_NAME = 60; // matches `display_name` in grove-backend/server.py

// Until this moment sign-up filled the name in from the email ("maya.r88@x.com" -> "Maya"). Accounts made before it
// can hold such a guess, and it is not a name they chose. From here on a name is one the person typed.
const GUESSING_STOPPED_AT = Date.parse('2026-12-09T19:44:25Z');

// The leading letters of the address, capitalised, as sign-up used to guess them. Empty under two letters.
function guessedFromEmail(email) {
  let letters = '';
  for (const ch of (email || '').split('@')[0]) {
    if (/\p{L}/u.test(ch)) letters += ch;
    else if (letters) break;
  }
  return letters.length >= 2 ? letters.charAt(0).toUpperCase() + letters.slice(1).toLowerCase() : '';
}

function wasGuessed(user, name) {
  const made = Date.parse(user.created_at || '');
  return Number.isFinite(made) && made < GUESSING_STOPPED_AT && name === guessedFromEmail(user.email);
}

export function personName(user) {
  const name = ((user && user.display_name) || '').trim();
  if (!user || name === user.username || wasGuessed(user, name)) return '';
  return name;
}

// "Good morning, Hillary", by the clock on the person's own device.
export function greeting(name, now = new Date()) {
  const hour = now.getHours();
  const hello = hour < 12 ? 'Good morning' : hour < 18 ? 'Good afternoon' : 'Good evening';
  return name ? `${hello}, ${name}` : hello;
}
