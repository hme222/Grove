import { hadFirstCareThisSession } from '../lib/firstRunGate';

export function hasFinishedALesson(user) {
  return (user?.tutorials_seen || []).some((entry) => typeof entry === 'string' && entry.startsWith('lesson:'));
}

// A lesson page (/lessons/:id), not the lessons list. Finishing a lesson opens its own "Lesson done" dialog there.
export function isOnLessonPage(pathname) {
  return typeof pathname === 'string' && /^\/lessons\/[^/]+/.test(pathname);
}

// The nook is offered once, after a new user's first real action: a first care log
// (the first-care celebration) or a first finished lesson, whichever comes first.
// `pathname` is optional. Inside a lesson the offer waits, so it never stacks on the "Lesson done" dialog; it
// is asked when the person leaves the lesson (to the list, Today, or anywhere else).
export function shouldShowNookOffer(user, pathname) {
  if (!user) return false;
  if (isOnLessonPage(pathname)) return false;
  if (user.onboarding_complete !== true) return false;
  if (!user.primary_track) return false;
  if (user.nook_offered_at) return false;
  // Not on top of the first-care celebration: ask on the next visit.
  if (hadFirstCareThisSession()) return false;
  return user.first_care_celebrated === true || hasFinishedALesson(user);
}
