// The shell's two decisions, kept apart from React Native so they can be tested with `npm test`.

// "https://host:port" for a web address, or '' for anything else (a bad address, or mailto:, tel:, data:, javascript: and
// the like, whose origin the browser reports as "null").
function originOf(url) {
  try {
    const origin = new URL(url).origin;
    return origin === 'null' ? '' : origin;
  } catch {
    return '';
  }
}

// Does this address load inside the app? Only the app's own pages (same scheme, host and port) and a blank page. With no
// known app address, only the blank page, so an unset address can never make "everything" match "nothing".
function staysInApp(url, appOrigin) {
  if (url === 'about:blank') return true;
  return !!appOrigin && originOf(url) === appOrigin;
}

// What the Android Back button does: step back through the app's own pages, and leave only from the first one.
function backAction(state) {
  return state && state.canGoBack ? 'goBack' : 'exit';
}

module.exports = { originOf, staysInApp, backAction };
