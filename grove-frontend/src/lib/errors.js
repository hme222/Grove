// What to tell someone when a save fails. A dropped connection and a server fault are not the person's mistake,
// and the message should say nothing was lost. A plain string from the server is passed on only when it is a rule the
// person can act on ("Free tier limited to 15 plants."). A missing route (404), a wrong method, a sign-in failure or a
// server fault never shows its own words ("Not Found").
const NEVER_SHOWN = new Set([401, 404, 405]);

// A refusal the server worded for the person: 402 (the plan doesn't include it, or the free photo IDs are used up) or
// 429 (a cost cap). It carries a `code` and a `message` that already says what they can still do, so it is shown as is.
export function refusalFrom(err) {
  const response = err && err.response;
  const detail = response && response.data && response.data.detail;
  if (response && [402, 403, 409, 429].includes(response.status) && detail && typeof detail === 'object'
    && typeof detail.code === 'string' && typeof detail.message === 'string') {
    return { code: detail.code, message: detail.message };
  }
  return null;
}

// A password rule the server worded for the person ("That password is too common. ..."). FastAPI sends a 422 as a list
// of problems; only a `password` problem our own validator raised ("Value error, <our words>") is passed on. Anything
// else in a 422 (a type or length message from the framework) is not shown as is.
export function passwordRuleFrom(err) {
  const response = err && err.response;
  const detail = response && response.data && response.data.detail;
  if (!response || response.status !== 422 || !Array.isArray(detail)) return null;
  const item = detail.find((d) => d && Array.isArray(d.loc) && d.loc[d.loc.length - 1] === 'password'
    && typeof d.msg === 'string' && d.msg.startsWith('Value error, '));
  return item ? item.msg.slice('Value error, '.length) : null;
}

export function saveErrorMessage(err, { fallback } = {}) {
  const refusal = refusalFrom(err);
  if (refusal) return refusal.message;
  const response = err && err.response;
  if (!response) return 'Couldn’t save that. Nothing was lost. Check your connection and try again.';
  const detail = response.data && response.data.detail;
  if (typeof detail === 'string' && response.status < 500 && !NEVER_SHOWN.has(response.status)) return detail;
  if (response.status >= 500 || response.status === 404 || response.status === 405) {
    return fallback || 'Something went wrong on our side. Nothing was lost. Try again in a moment.';
  }
  return 'Couldn’t save that. Check what you entered and try again.';
}

// The same rule for an action that is not a form save: "Couldn’t post that. Nothing was lost. Check your connection and try again."
export function actionErrorMessage(err, what) {
  const refusal = refusalFrom(err);
  if (refusal) return refusal.message;
  const response = err && err.response;
  if (!response) return `Couldn’t ${what}. Nothing was lost. Check your connection and try again.`;
  const detail = response.data && response.data.detail;
  if (typeof detail === 'string' && response.status < 500 && !NEVER_SHOWN.has(response.status)) return detail;
  if (response.status >= 500 || NEVER_SHOWN.has(response.status)) return `Couldn’t ${what}. That’s on our side, and nothing was saved. Try again in a moment.`;
  return `Couldn’t ${what}. Check what you entered and try again.`;
}
