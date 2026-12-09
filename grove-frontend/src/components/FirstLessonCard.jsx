import React from 'react';
import { useNavigate } from 'react-router-dom';
import { LESSON_META, lessonPath } from '../lessons/lessonMeta';
import { winSentence } from '../constants/onboardingQuiz';
import { Button } from './ui/button';

// Top of Today until the lesson the quiz picked is done, with the person's own answer as the reason for it.
export default function FirstLessonCard({ lessonId, reason }) {
  const navigate = useNavigate();
  const lesson = LESSON_META[lessonId];
  if (!lesson) return null;
  return (
    <section
      aria-labelledby="first-lesson-title"
      className="flex flex-wrap items-center justify-between gap-3 rounded-card border-strong border-grove-lime bg-grove-moss p-5"
      data-testid="first-lesson-card"
    >
      <div className="min-w-0 flex-1 basis-40">
        <p className="font-ui text-sm font-bold uppercase tracking-wide text-grove-sprout">Your first lesson</p>
        <h2 id="first-lesson-title" className="mt-1 font-plant text-xl font-bold leading-tight text-grove-cream">{lesson.title}</h2>
        <p className="mt-1 font-ui text-sm text-grove-cream" data-testid="first-lesson-why">{winSentence(reason) || lesson.blurb}</p>
      </div>
      <Button
        type="button"
        onClick={() => navigate(lessonPath(lessonId))}
        aria-label={`Start ${lesson.title}`}
        className="shrink-0"
        data-testid="first-lesson-start"
      >
        Start
      </Button>
    </section>
  );
}
