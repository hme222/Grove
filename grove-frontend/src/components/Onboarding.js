import React, { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { Check } from 'lucide-react';
import { cn } from '@/lib/utils';
import { buttonVariants } from '@/components/ui/button';
import { AppLink } from '@/components/AppLink';
import { WelcomeScreen } from '@/components/WelcomeScreen';
import LaunchIntro from '@/components/LaunchIntro';
import { launchIntroSeen, markLaunchIntroSeen } from '@/lib/launchIntroSeen';
import { useAuth } from '@/contexts/AuthContext';
import { authAPI, userAPI } from '@/lib/api';
import { lessonPath } from '@/lessons/lessonMeta';
import { PLAN_QUESTIONS } from '@/constants/onboardingQuiz';
import AccountStep from './onboarding/AccountStep';
import { CheckEmailStep, ConfirmedStep } from './onboarding/EmailSteps';
import { ZoneStep, HemisphereStep } from './onboarding/ZoneSteps';
import { QuizIntroStep, QuestionStep } from './onboarding/QuizSteps';
import { BuildingStep, PlanStep } from './onboarding/PlanSteps';
import StepScreen, { StepActions, Underlined } from './onboarding/StepScreen';
import PhotoBand from './PhotoBand';
import { personName } from '@/lib/personName';
import * as features from '@/lib/features';

// The first-run flow, from the Figma file "Grove App" (Full Onboarding, with the Sill-style additions):
//   welcome, three intro slides, create account (1 of 3), [check email], where you grow (2 of 3),
//   four quick questions (3 of 3), building your plan, welcome with your plan.
// Someone who is already signed in (a replay, or a sign-up that was left half done) starts after the account step.
// Everything after the intro slides is optional and can be skipped.

// The step after the account (and the email check) is the zip step, or, with that held back, the hemisphere
// question when we don't know it yet, or the quiz.
const setupStage = (user) => (features.ZIP_ZONE_ENABLED ? 'zone' : user && user.hemisphere ? 'quiz-intro' : 'hemisphere');

const OFF = { email_verification: false, sso: {} };

const SLIDES = [
  {
    kicker: 'Grow together',
    title: 'Track care, not metrics',
    lead: 'FloraGrove gives you simple, clear tools to help plants thrive.',
    body: 'FloraGrove does not gamify your plants. It helps you pay attention to plant care and build a rhythm.',
    photo: '/photos/onboarding-shelf.jpg',
    sparkle: 'thrive.',
  },
  {
    kicker: null,
    title: 'Each plant has a story',
    lead: 'Whether or not you’re a plant parent, we’re here to become a part of that story.',
    body: 'FloraGrove will always explain the “why” behind any plant care suggestion',
    photo: '/photos/onboarding-plants.jpg',
    underline: 'story',
  },
];

const STAGE_LABELS = {
  welcome: 'Welcome to FloraGrove',
  account: 'Create your account',
  steps: 'Three short steps to set up',
  'check-email': 'Check your email',
  confirmed: 'Email confirmed',
  zone: 'Where you grow',
  hemisphere: 'Where you grow',
  'quiz-intro': 'A few quick questions',
  question: 'A few quick questions',
  building: 'Building your plan',
  plan: 'Your plan',
};

const FOCUSABLE = 'a[href],button:not([disabled]),textarea:not([disabled]),input:not([disabled]):not([type="hidden"]),select:not([disabled])';

// Keeps Tab inside the flow. It does not move focus in: each screen puts focus on its own headline.
function trapTab(event, root) {
  if (event.key !== 'Tab' || !root) return;
  const items = [...root.querySelectorAll(FOCUSABLE)].filter((el) => el.getClientRects().length > 0);
  if (!items.length) { event.preventDefault(); return; }
  const first = items[0];
  const last = items[items.length - 1];
  if (!root.contains(document.activeElement)) { event.preventDefault(); first.focus(); }
  else if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
  else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
}

export function firstName(value) {
  const word = (value || '').trim().split(/\s+/)[0] || '';
  return /^\p{L}{2,}$/u.test(word) ? word : '';
}

// Three tiny four-point stars that pop in beside a word once, then stay. Decoration only.
function Sparkled({ children }) {
  const star = (cls) => (
    <svg aria-hidden="true" viewBox="0 0 24 24" className={`os-spark ${cls}`}>
      <path d="M12 0c.8 6.5 5.5 11.2 12 12-6.5.8-11.2 5.5-12 12-.8-6.5-5.5-11.2-12-12 6.5-.8 11.2-5.5 12-12z" fill="currentColor" />
    </svg>
  );
  return (
    <span className="relative inline-block">
      {children}
      {star('os-spark-1')}{star('os-spark-2')}{star('os-spark-3')}
    </span>
  );
}

// The slide's words, with its one emphasized word marked: sparkles on `sparkle`, a lime underline on `underline`.
function withEmphasis(text, word, wrap) {
  const at = word ? text.indexOf(word) : -1;
  if (at < 0) return text;
  return <>{text.slice(0, at)}{wrap(word)}{text.slice(at + word.length)}</>;
}

function IntroStep({ index, onBack, onNext, onSkip }) {
  const slide = SLIDES[index];
  return (
    <StepScreen
      heading={withEmphasis(slide.title, slide.underline, (w) => <Underlined>{w}</Underlined>)}
      eyebrow={slide.kicker}
      reserveEyebrow
      onBack={onBack}
      skip={{ label: 'Skip', ariaLabel: 'Skip intro', onClick: onSkip, testId: 'onboarding-skip' }}
      testId={`onboarding-intro-${index + 1}`}
    >
      <div className="mt-4 flex flex-1 flex-col">
        <p className="font-ui text-base font-medium text-grove-cream">{withEmphasis(slide.lead, slide.sparkle, (w) => <Sparkled>{w}</Sparkled>)}</p>
        <PhotoBand src={slide.photo} ratio="photo" eager={index === 0} className="mt-6" testId="hero-image" />
        {/* The explanation sits just above the buttons, where the photo used to be. */}
        <p className="mt-auto pt-6 font-ui text-sm leading-relaxed text-grove-cream">{slide.body}</p>
        <StepActions
          className="mt-0 pt-12"
          primary={(
            <button type="button" onClick={onNext} className={cn(buttonVariants(), 'w-full')} data-testid="onboarding-continue">
              Continue
            </button>
          )}
          secondary={<span className="sr-only">{index + 1} of {SLIDES.length}</span>}
        />
      </div>
    </StepScreen>
  );
}

// Right after the account: the three steps, numbered, so "Step 2 of 3" on the next screens means something.
// The account is already done; the other two can be skipped.
const STEPS = [
  { title: 'Make your account', note: 'Done' },
  { title: 'Tell us where you grow', note: 'Skippable. Helps with light and seasons.' },
  { title: 'Answer four quick questions', note: 'Skippable. They only choose your first lesson.' },
];

function StepsStep({ onBack, onNext }) {
  return (
    <StepScreen heading="Three short steps to set up" reserveEyebrow onBack={onBack} testId="onboarding-steps">
      <div className="mt-4 flex flex-1 flex-col">
        {/* The same shape as the intro slides: a line, the photo in the same place, then the detail below it. */}
        <p className="min-h-12 font-ui text-base font-medium text-grove-cream">You can change any answer later.</p>
        <PhotoBand src="/photos/room-1.jpg" ratio="photo" eager className="mt-6" testId="hero-image" />
        <ol className="mt-4 space-y-2" data-testid="steps-list">
          {STEPS.map((item, i) => (
            <li key={item.title} className="flex items-start gap-3">
              <span
                aria-hidden="true"
                className={cn('flex h-8 w-8 shrink-0 items-center justify-center rounded-pill font-plant text-base', i === 0 ? 'os-fill bg-grove-lime text-grove-root' : 'border-strong border-grove-lime text-grove-sprout')}
              >
                {i === 0 ? <Check className="h-4 w-4" /> : i + 1}
              </span>
              <span>
                <span className="block font-ui text-base font-medium text-grove-cream">{item.title}</span>
                <span className="block font-ui text-sm text-grove-sage">
                  {i === 0 ? <><Underlined delay={0.9}>{item.note}</Underlined>.</> : item.note}
                </span>
              </span>
            </li>
          ))}
        </ol>
        <StepActions
          className="mt-0 pt-12"
          primary={(
            <button type="button" onClick={onNext} className={cn(buttonVariants(), 'w-full')} data-testid="onboarding-continue">
              Continue
            </button>
          )}
        />
      </div>
    </StepScreen>
  );
}

export function Onboarding({ onComplete, replay = false, launchIntro = false }) {
  const { user, updateUser } = useAuth();
  const [stage, setStage] = useState(() => (user && !replay ? setupStage(user) : 'welcome'));
  const [config, setConfig] = useState(null);
  const [name, setName] = useState('');
  const [answers, setAnswers] = useState({});
  const [qIndex, setQIndex] = useState(0);
  const [planResult, setPlanResult] = useState(null);
  const [finishing, setFinishing] = useState(false);
  const [finishError, setFinishError] = useState('');
  // The launch intro plays once, before the welcome screen, for someone who is not signed in yet and has not seen it
  // on this device. A return visit signed out goes straight to the welcome screen.
  const [introPlaying, setIntroPlaying] = useState(() => launchIntro && !user && !replay && !launchIntroSeen());
  useEffect(() => { if (introPlaying) markLaunchIntroSeen(); }, [introPlaying]);
  // While the first-run flow covers the app, the page behind it must not move: a swipe on the flow would otherwise scroll
  // the app underneath and show it at the edge of the screen.
  useEffect(() => {
    const html = document.documentElement;
    const prev = [html.style.overflow, html.style.overscrollBehavior];
    html.style.overflow = 'hidden';
    html.style.overscrollBehavior = 'none';
    return () => { html.style.overflow = prev[0]; html.style.overscrollBehavior = prev[1]; };
  }, []);
  const endIntro = useCallback(() => setIntroPlaying(false), []);
  // Near the end of the intro the welcome screen mounts beneath it, so the intro's name can glide to its wordmark.
  const [introGlide, setIntroGlide] = useState(false);
  const startGlide = useCallback(() => setIntroGlide(true), []);
  const shell = useRef(null);

  useEffect(() => {
    let alive = true;
    Promise.resolve(authAPI.config())
      .then((res) => { if (alive) setConfig(res.data || OFF); })
      .catch(() => { if (alive) setConfig(OFF); });
    return () => { alive = false; };
  }, []);

  useEffect(() => {
    const onKey = (e) => trapTab(e, shell.current);
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, []);

  // While the flow is open the app behind it is inert (and hidden from screen readers), so Tab and the
  // virtual cursor cannot wander into Today's controls under the overlay. Restored when it closes.
  useEffect(() => {
    const host = shell.current && shell.current.parentElement;
    if (!host) return undefined;
    const marked = new Set();
    // The app behind may mount a moment after the overlay (routes render after the first-run redirect), so
    // mark siblings now and again whenever the root's children change.
    const mark = () => [...host.children].forEach((el) => {
      if (el === shell.current || marked.has(el) || el.hasAttribute('inert')) return;
      el.setAttribute('inert', '');
      el.setAttribute('aria-hidden', 'true');
      marked.add(el);
    });
    mark();
    const observer = typeof MutationObserver === 'function' ? new MutationObserver(mark) : null;
    if (observer) observer.observe(host, { childList: true });
    return () => {
      if (observer) observer.disconnect();
      marked.forEach((el) => {
        el.removeAttribute('inert');
        el.removeAttribute('aria-hidden');
      });
    };
  }, []);

  // The welcome screen has no StepScreen to take focus, so put it on its headline (or Continue).
  useEffect(() => {
    if (stage !== 'welcome' || introPlaying || !shell.current) return;
    const target = shell.current.querySelector('h1') || shell.current.querySelector('button[data-testid="welcome-continue"], button');
    if (!target) return;
    if (!target.hasAttribute('tabindex')) target.setAttribute('tabindex', '-1');
    target.style.outline = 'none';
    target.focus({ preventScroll: true });
  }, [stage, introPlaying]);

  // A save error belongs to the screen it happened on.
  useEffect(() => { setFinishError(''); }, [stage]);

  const greetName = name || personName(user);

  const finish = async ({ to, planned } = {}) => {
    setFinishing(true);
    setFinishError('');
    try {
      // A replay by someone who already finished has nothing to save, so leaving it never needs the network.
      if (!(user && user.onboarding_complete)) await userAPI.updateMe({ onboarding_complete: true });
      onComplete(to || planned ? { ...(to ? { to } : {}), planned: !!planned } : undefined);
    } catch {
      setFinishError('We couldn’t save that. Check your connection and try again.');
      setFinishing(false);
    }
  };

  const skipIntro = () => finish();

  const afterAccount = ({ user: created, name: given, sso }) => {
    setName(sso ? firstName(given) : given || '');
    if (sso && created && created.onboarding_complete) { onComplete(); return; }
    if (!sso && config && config.email_verification && created && created.email_confirmed === false) setStage('check-email');
    else setStage('steps');
  };

  const goConfirmed = useCallback(() => setStage('confirmed'), []);
  const goZone = useCallback(() => setStage('steps'), []);

  const afterZone = (saved) => {
    if (saved && updateUser) updateUser(saved);
    const known = (saved && saved.hemisphere) || (user && user.hemisphere);
    setStage(known ? 'quiz-intro' : 'hemisphere');
  };

  const answerNow = (id) => setAnswers((prev) => ({ ...prev, [PLAN_QUESTIONS[qIndex].id]: id }));
  const leaveQuestion = (clear) => {
    if (clear) setAnswers((prev) => { const next = { ...prev }; delete next[PLAN_QUESTIONS[qIndex].id]; return next; });
    if (qIndex < PLAN_QUESTIONS.length - 1) setQIndex(qIndex + 1);
    else setStage('building');
  };
  const backFromQuestion = () => { if (qIndex > 0) setQIndex(qIndex - 1); else setStage('quiz-intro'); };

  const planReady = useCallback((result) => {
    if (updateUser) updateUser({ primary_track: result.primary_track });
    setPlanResult(result);
    // Pip has said hello on the loading screen, so he counts as introduced: no second "Meet Pip" card after sign-up.
    // The loading screen says how to turn him off (Profile). A failed save is harmless: the card then appears later.
    if (!(user && user.pip_introduced)) {
      userAPI.updateMe({ pip_introduced: true }).then(() => { if (updateUser) updateUser({ pip_introduced: true }); }).catch(() => {});
    }
    setStage('plan');
  }, [updateUser, user]);

  const welcome = stage === 'welcome';
  // "Welcome, Maya" is one screen, not a page: when it fits the window it cannot scroll at all. Only a window too short
  // to hold it (a landscape phone, a very short laptop window) keeps scrolling, so nothing is ever cut off.
  const [planFits, setPlanFits] = useState(false);
  useLayoutEffect(() => {
    if (stage !== 'plan') { setPlanFits(false); return undefined; }
    const measure = () => {
      const el = shell.current;
      if (el) setPlanFits(el.scrollHeight <= el.clientHeight + 1);
    };
    measure();
    window.addEventListener('resize', measure);
    return () => window.removeEventListener('resize', measure);
  }, [stage, planResult]);
  let body = null;
  if (welcome) {
    // One welcome tree for the whole time: it mounts under the intro when the name starts to glide and is never
    // rebuilt when the intro ends, so its entrance does not restart. Until then it is hidden from assistive tech
    // and unfocusable, and its own wordmark waits for the intro's name to land on it.
    body = (
      <>
        {(introGlide || !introPlaying) && (
          <div className={introPlaying ? 'gw-intro-live' : undefined} aria-hidden={introPlaying ? 'true' : undefined} inert={introPlaying ? true : undefined}>
            <WelcomeScreen onContinue={() => setStage(user ? 'steps' : 'account')} onSkip={() => finish()} disabled={finishing} showSkip={!!user} afterIntro={introGlide} />
            {!user && !introPlaying && (
              <AppLink
                to="/login"
                data-testid="welcome-signin"
                className="fixed inset-x-0 bottom-0 z-intro flex min-h-touch items-center justify-center bg-grove-forest font-ui text-sm text-grove-cream"
              >
                Already have an account? Sign in
              </AppLink>
            )}
          </div>
        )}
        {introPlaying && <LaunchIntro onGlide={startGlide} onDone={endIntro} />}
      </>
    );
  } else if (stage.startsWith('intro-')) {
    const index = Number(stage.slice(6));
    body = (
      <IntroStep
        key={stage}
        index={index}
        onBack={() => setStage(index === 0 ? 'steps' : `intro-${index - 1}`)}
        onNext={() => (index < SLIDES.length - 1 ? setStage(`intro-${index + 1}`) : setStage(setupStage(user)))}
        onSkip={skipIntro}
      />
    );
  } else if (stage === 'steps') {
    body = <StepsStep onBack={replay ? () => setStage('welcome') : undefined} onNext={() => setStage('intro-0')} />;
  } else if (stage === 'account') {
    body = <AccountStep config={config || OFF} onBack={() => setStage('welcome')} onDone={afterAccount} />;
  } else if (stage === 'check-email') {
    body = <CheckEmailStep onConfirmed={goConfirmed} onLater={goZone} />;
  } else if (stage === 'confirmed') {
    body = <ConfirmedStep name={greetName} onContinue={goZone} />;
  } else if (stage === 'zone') {
    body = (
      <ZoneStep
        onBack={replay ? () => setStage(`intro-${SLIDES.length - 1}`) : undefined}
        onSaved={afterZone}
        onSkip={() => afterZone(null)}
      />
    );
  } else if (stage === 'hemisphere') {
    body = <HemisphereStep onBack={() => setStage(features.ZIP_ZONE_ENABLED ? 'zone' : `intro-${SLIDES.length - 1}`)} onDone={(saved) => { if (saved && updateUser) updateUser(saved); setStage('quiz-intro'); }} />;
  } else if (stage === 'quiz-intro') {
    body = (
      <QuizIntroStep
        onBack={() => setStage(features.ZIP_ZONE_ENABLED ? 'zone' : 'hemisphere')}
        onStart={() => { setQIndex(0); setStage('question'); }}
        onSkip={() => { setAnswers({}); setStage('building'); }}
      />
    );
  } else if (stage === 'question') {
    body = (
      <QuestionStep
        key={qIndex}
        index={qIndex}
        value={answers[PLAN_QUESTIONS[qIndex].id]}
        onPick={answerNow}
        onNext={() => leaveQuestion(false)}
        onSkip={() => leaveQuestion(true)}
        onBack={backFromQuestion}
      />
    );
  } else if (stage === 'building') {
    body = <BuildingStep answers={answers} onResult={planReady} onSkip={() => finish({ planned: true })} />;
  } else if (stage === 'plan') {
    const first = planResult && planResult.queue && planResult.queue[0];
    body = (
      <PlanStep
        name={greetName}
        result={planResult}
        busy={finishing}
        onStart={() => finish({ to: lessonPath(first), planned: true })}
        onExplore={() => finish({ planned: true })}
      />
    );
  }

  const introIndex = stage.startsWith('intro-') ? Number(stage.slice(6)) : -1;
  const dialogLabel = introIndex >= 0 ? SLIDES[introIndex].title : STAGE_LABELS[stage] || 'Welcome to FloraGrove';

  // Each step starts at its top. The whole flow scrolls in this one container, and each screen focuses its headline
  // without scrolling, so without this a step opened where the last one was scrolled to (often mid-page at large text).
  useEffect(() => {
    if (shell.current) shell.current.scrollTop = 0;
  }, [stage]);

  return (
    <div
      ref={shell}
      role="dialog"
      aria-modal="true"
      aria-label={dialogLabel}
      className={welcome ? undefined : cn('no-scrollbar fixed inset-0 z-intro bg-grove-forest', stage === 'plan' && planFits ? 'overflow-y-hidden' : 'overflow-y-auto')}
      data-testid="onboarding-flow"
    >
      {body}
      {/* One slot for every stage: a failed save while leaving (the welcome X, Skip intro, Skip for now on
          the plan) says so here. The skip stays enabled, so pressing it again retries. */}
      <p
        role="alert"
        className={finishError ? 'fixed inset-x-4 top-4 z-celebration mx-auto max-w-md rounded-small border-hairline border-destructive bg-grove-canopy px-4 py-3 font-ui text-sm text-grove-cream' : 'sr-only'}
        data-testid="onboarding-finish-error"
      >
        {finishError}
      </p>
    </div>
  );
}
