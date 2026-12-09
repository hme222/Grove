// Small helpers for the sign-up form.

const COMMON = /^([^@\s]+)@(gmail|yahoo|outlook|icloud|hotmail)$/i;
const SHAPE = /^[^@\s]+@[^@\s]+\.[^@\s.]{2,}$/;

// "maya@gmail" -> "maya@gmail.com". Only for the few big providers, and only ever offered, never applied.
export function suggestEmail(value) {
  const m = COMMON.exec((value || '').trim());
  return m ? `${m[1]}@${m[2].toLowerCase()}.com` : null;
}

export function looksLikeEmail(value) {
  return SHAPE.test((value || '').trim());
}
