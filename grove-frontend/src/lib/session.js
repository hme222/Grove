// Some changes (a new email address) end every other session on the server. Its reply then carries a fresh pair of
// tokens for this one; keep them, or the next request would sign the person out.
export function keepFreshSession(data) {
  if (!data || !data.access_token || !data.refresh_token) return;
  try {
    localStorage.setItem('grove_access_token', data.access_token);
    localStorage.setItem('grove_refresh_token', data.refresh_token);
  } catch { /* storage can be blocked; the next sign-in sets them again */ }
}
