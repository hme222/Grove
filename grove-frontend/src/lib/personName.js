// The name a person gave us, or '' when there isn't one. Older accounts may hold the username where a name
// would go; that is not something they chose to be called.
export const MAX_NAME = 60; // matches `display_name` in grove-backend/server.py

export function personName(user) {
  const name = ((user && user.display_name) || '').trim();
  return user && name === user.username ? '' : name;
}

// "Good morning, Hillary", by the clock on the person's own device.
export function greeting(name, now = new Date()) {
  const hour = now.getHours();
  const hello = hour < 12 ? 'Good morning' : hour < 18 ? 'Good afternoon' : 'Good evening';
  return name ? `${hello}, ${name}` : hello;
}
