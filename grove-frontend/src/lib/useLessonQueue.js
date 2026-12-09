import { useEffect, useState } from 'react';
import { useAuth } from '../contexts/AuthContext';
import { lessonAPI } from './api';
import { LESSON_META } from '../lessons/lessonMeta';

const NOTHING = { lessonId: null, firstLesson: null, reason: null };

// The person's place in the lessons, for Today. `firstLesson` is the one the quiz picked, until it is done.
// A lesson id this app does not know counts as none, and a failed request leaves the quiet link to the list.
export function useLessonQueue() {
  const { user } = useAuth();
  const hasTrack = !!user?.primary_track;
  const [state, setState] = useState({ loaded: false, ...NOTHING });

  useEffect(() => {
    if (!hasTrack) return undefined;
    let alive = true;
    const known = (id) => (id && LESSON_META[id] ? id : null);
    lessonAPI
      .queue()
      .then(({ data }) => {
        if (!alive) return;
        setState({
          loaded: true,
          lessonId: known(data?.queue?.[0] || data?.up_next),
          firstLesson: known(data?.first_lesson),
          reason: data?.first_lesson_reason || null,
        });
      })
      .catch(() => {
        if (alive) setState({ loaded: true, ...NOTHING });
      });
    return () => {
      alive = false;
    };
  }, [hasTrack]);

  return hasTrack ? state : { loaded: true, ...NOTHING };
}
