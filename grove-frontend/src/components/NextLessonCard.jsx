import React from 'react';
import { useNavigate } from 'react-router-dom';
import { ChevronRight } from 'lucide-react';
import { useAuth } from '../contexts/AuthContext';
import { LESSON_META, lessonPath } from '../lessons/lessonMeta';
import { cn } from '../lib/utils';
import { buttonVariants } from './ui/button';

// Care Today's way into the lessons. With a saved track it shows the next
// unfinished lesson. Everyone else, and anyone whose lesson cannot be shown,
// gets a quiet link to the lessons list, so the lessons are always reachable.
// Pass Today's `queue` (from useLessonQueue). While the first lesson is at the top of Today, this is the quiet link.
export default function NextLessonCard({ embedded = false, queue }) {
  const navigate = useNavigate();
  const { user } = useAuth();

  if (!user) return null;
  if (!queue.loaded) return null;

  const lesson = queue.lessonId && !queue.firstLesson ? LESSON_META[queue.lessonId] : null;

  if (!lesson) {
    if (embedded) {
      return (
        <button
          type="button"
          onClick={() => navigate('/lessons')}
          className="flex min-h-touch w-full items-center justify-between gap-3 py-4 text-left"
          data-testid="lessons-link"
        >
          <span>
            <span className="block font-plant text-base text-grove-cream">Short lessons</span>
            <span className="block font-ui text-sm text-grove-sage">Watering, light and soil in a few minutes.</span>
          </span>
          <ChevronRight className="h-4 w-4 flex-shrink-0 text-grove-sage" aria-hidden="true" />
        </button>
      );
    }
    return (
      <div className="text-right">
        <button
          type="button"
          onClick={() => navigate('/lessons')}
          className="text-xs font-ui text-grove-sprout underline underline-offset-2"
          data-testid="lessons-link"
        >
          Browse lessons
        </button>
      </div>
    );
  }

  return (
    <section
      className={embedded ? 'flex items-center justify-between gap-3 py-4' : 'rounded-card border-strong border-grove-lime bg-grove-moss p-5 flex items-center justify-between gap-3'}
      data-testid="next-lesson-card"
    >
      <div>
        <p className="font-ui text-sm font-bold uppercase tracking-wide text-grove-sprout">Your next lesson</p>
        <p className="mt-1 font-plant text-xl font-bold leading-tight text-grove-cream">{lesson.title}</p>
        <p className="mt-1 font-ui text-sm text-grove-cream">{lesson.blurb}</p>
        <button
          type="button"
          onClick={() => navigate('/lessons')}
          className="mt-1 min-h-touch font-ui text-sm text-grove-sprout underline underline-offset-2"
          data-testid="next-lesson-all"
        >
          All lessons
        </button>
      </div>
      <button
        type="button"
        onClick={() => navigate(lessonPath(queue.lessonId))}
        className={cn(buttonVariants(), "shrink-0")}
        data-testid="next-lesson-start"
      >
        Start
      </button>
    </section>
  );
}
