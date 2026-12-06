import React, { useState, useEffect } from "react";
import { holdFirstRun } from "./lib/firstRunGate";
import { Spinner } from './components/Loading';
import "@/App.css";
import "@/lib/microAnimations.css";
import { COMMUNITY_ENABLED, GUILDS_ENABLED, FLORIST_ENABLED } from './lib/features';
import { BrowserRouter, Routes, Route, Navigate, Outlet, useNavigate, useLocation } from "react-router-dom";
import { AuthProvider, useAuth } from "./contexts/AuthContext";
import { TooltipProvider } from "./contexts/TooltipContext";
import { Toaster } from "@/components/ui/sonner";
import { Onboarding } from "./components/Onboarding";
import LoginPage from "./pages/LoginPage";
import ConfirmEmailPage from "./pages/ConfirmEmailPage";
import ForgotPasswordPage from "./pages/ForgotPasswordPage";
import ResetPasswordPage from "./pages/ResetPasswordPage";
import CollectionPage from "./pages/CollectionPage";
import CarePage from "./pages/CarePage";
import CareGrowthPage from "./pages/CareGrowthPage";
import RoomPage from "./pages/RoomPage";
import PlantDetailPage from "./pages/PlantDetailPage";
import AddPlantPage from "./pages/AddPlantPage";
import ProfilePage from "./pages/ProfilePage";
import BouquetsPage from "./pages/BouquetsPage";
import AddBouquetPage from "./pages/AddBouquetPage";
import BouquetDetailPage from "./pages/BouquetDetailPage";
import FeedPage from "./pages/FeedPage";
import GrovesPage from "./pages/GrovesPage";
import GroveDetailPage from "./pages/GroveDetailPage";
import PublicBouquetPage from "./pages/PublicBouquetPage";
import HelpPage from "./pages/HelpPage";
import LessonsPage from "./pages/LessonsPage";
import LessonPage from "./pages/LessonPage";
import QuizFlow from "./components/QuizFlow";
import { shouldShowQuiz } from "./lessons/quizGate";
import { lessonPath } from "./lessons/lessonMeta";
import NookPage from "./pages/NookPage";
import NookOfferCard from "./nook/NookOfferCard";
import { shouldShowNookOffer } from "./nook/offerGate";
// Phase 14C.4 — GoalsPage deprecated. Goals are now pinned locked badges
// surfaced on /care/today. /care/goals redirects to /care/today.
import FloristDashboard from "./pages/FloristDashboard";
import NotificationsPage from "./pages/NotificationsPage";
import EncyclopediaPage from "./pages/EncyclopediaPage";
import SpeciesDetailPage from "./pages/SpeciesDetailPage";
import GuildDetailPage from "./pages/GuildDetailPage";
import WantListPage from "./pages/WantListPage";
import SwapsPage from "./pages/SwapsPage";
import VerifyPage from "./pages/VerifyPage";
import AdminDemoPage from "./pages/AdminDemoPage";
import SwapPage from "./pages/SwapPage";
import SwapMatchesPage from "./pages/SwapMatchesPage";
import SwapChatPage from "./pages/SwapChatPage";
import WishlistPage from "./pages/WishlistPage";
import NotificationPreferencesPage from "./pages/NotificationPreferencesPage";
import WaitlistPage from "./pages/WaitlistPage";
import PrivacyPage from "./pages/PrivacyPage";
import TermsPage from "./pages/TermsPage";
import BottomNav from "./components/BottomNav";
import { HelpSheetProvider } from "./components/help/HelpSheet";
import PipPeek from "./components/help/PipPeek";
import PipIntroGate from "./components/help/PipIntroGate";
import HelpMyPlantPage from "./pages/HelpMyPlantPage";
import SearchPage from "./pages/SearchPage";
import NotFoundPage from "./pages/NotFoundPage";
import CareLayout from "./components/CareLayout";
import LoadError from "./components/LoadError";
import { Analytics } from "@vercel/analytics/react";
import ErrorBoundary from "./components/ErrorBoundary";

// The free server sleeps when quiet, so the first open can take about a minute. Say so.
function SlowStartNote() {
  const [slow, setSlow] = useState(false);
  useEffect(() => {
    const t = setTimeout(() => setSlow(true), 6000);
    return () => clearTimeout(t);
  }, []);
  if (!slow) return null;
  return <p className="mt-2 font-ui text-sm text-grove-sage" data-testid="slow-start">Waking up. The first open after a quiet spell can take about a minute.</p>;
}

// The spinner only appears if loading takes a moment, so a quick start never flashes it.
function LoadingScreen() {
  const [show, setShow] = useState(false);
  useEffect(() => {
    const t = setTimeout(() => setShow(true), 400);
    return () => clearTimeout(t);
  }, []);
  return (
    <div className="flex items-center justify-center min-h-screen bg-grove-forest">
      <div className={show ? 'text-center' : 'text-center invisible'} role="status">
        <Spinner className="mx-auto mb-3 block h-8 w-8" />
        <p className="font-plant text-grove-cream text-lg">Loading FloraGrove…</p>
        <SlowStartNote />
      </div>
    </div>
  );
}

// Signed-in only. A signed-out visitor starts at the first-run welcome (/register), which links to sign in.
function RequireUser({ children }) {
  const { user, loading } = useAuth();
  if (loading) return <LoadingScreen />;
  if (!user) return <Navigate to="/register" replace />;
  return children;
}

// After a route change, move focus to the page so keyboard and screen-reader users start at its top.
// Both layouts use it, so moving between them keeps focus managed too; only the very first load is skipped.
let focusHookSeen = false;
function useFocusMainOnRoute() {
  const { pathname } = useLocation();
  useEffect(() => {
    if (!focusHookSeen) { focusHookSeen = true; return; }
    // Not while a modal flow (onboarding, a dialog) holds focus: the page behind it is hidden from assistive tech, so
    // taking focus there dropped it to the body right after "Create account".
    const active = document.activeElement;
    if (active && active.closest && active.closest('[aria-modal="true"]')) return;
    document.getElementById('main-content')?.focus({ preventScroll: true });
  }, [pathname]);
}

// Signed-in screens that fill the whole viewport and carry their own chrome (no tab bar).
// `withHelp` gives the screen the help sheet, so its header keeps the Plant help button in the same place as every
// other screen. It is left off for the lesson player and the verify flow, which are focused tasks.
function ProtectedFullScreen({ withHelp = false }) {
  useFocusMainOnRoute();
  const page = <ErrorBoundary><Outlet /></ErrorBoundary>;
  return (
    <RequireUser>
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-tip focus:flex focus:min-h-touch focus:items-center focus:rounded-control focus:bg-grove-lime focus:px-4 focus:font-ui focus:text-grove-root"
      >
        Skip to content
      </a>
      <main id="main-content" tabIndex={-1} aria-labelledby="page-title" className="focus:outline-none">
        {withHelp ? <HelpSheetProvider>{page}</HelpSheetProvider> : page}
      </main>
    </RequireUser>
  );
}

// The one shell: a layout route, so the tab bar and the page frame stay mounted while the
// route inside changes, instead of remounting on every navigation.
// Community routes send people to Today until the flag is on (see lib/features.js).
const communityOnly = (page) => (COMMUNITY_ENABLED ? page : <Navigate to="/care/today" replace />);

const guildsOnly = (page) => (GUILDS_ENABLED ? page : <Navigate to="/greenhouse" replace />);

function ProtectedShell() {
  useFocusMainOnRoute();
  return (
    <RequireUser>
      <HelpSheetProvider>
        <div className="app-shell min-h-screen bg-grove-forest">
          <a
            href="#main-content"
            className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-tip focus:flex focus:min-h-touch focus:items-center focus:rounded-control focus:bg-grove-lime focus:px-4 focus:font-ui focus:text-grove-root"
          >
            Skip to content
          </a>
          <a
            href="#main-nav"
            className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-16 focus:z-tip focus:flex focus:min-h-touch focus:items-center focus:rounded-control focus:bg-grove-lime focus:px-4 focus:font-ui focus:text-grove-root"
          >
            Skip to navigation
          </a>
          <main id="main-content" tabIndex={-1} aria-labelledby="page-title" className="focus:outline-none"><Outlet /></main>
          <BottomNav />
          <PipIntroGate />
          <PipPeek />
        </div>
      </HelpSheetProvider>
    </RequireUser>
  );
}

// Care's two views share one layout (first-visit tooltip for the active sub-tab).
function CareShell() {
  return <CareLayout><Outlet /></CareLayout>;
}

function AppRoutes() {
  const { user, loading, bootError, fetchUser, updateUser } = useAuth();
  const navigate = useNavigate();

  const [showOnboarding, setShowOnboarding] = useState(false);
  const [quizDone, setQuizDone] = useState(false);
  // /first-run replays the slides and the quiz for any signed-in account,
  // whatever its age or saved track, so the first-run flow can always be seen.
  const [replayFirstRun, setReplayFirstRun] = useState(false);
  const location = useLocation();

  useEffect(() => {
    // Inside the desktop phone preview, report the route so the outer address bar follows along.
    if (window.self !== window.top) {
      window.parent.postMessage({ type: 'grove-route', path: `${location.pathname}${location.search}` }, window.location.origin);
    }
  }, [location.pathname, location.search]);

  useEffect(() => {
    if (location.pathname !== '/first-run' || loading || !user) return;
    setQuizDone(false);
    setReplayFirstRun(true);
    setShowOnboarding(true);
    navigate('/', { replace: true });
  }, [location.pathname, loading, user, navigate]);
  const [offerDone, setOfferDone] = useState(false);
  const [handoff, setHandoff] = useState(null);

  // The cover comes down once the page it is waiting for shows words (or after two seconds, whatever happens).
  useEffect(() => {
    if (!handoff) return undefined;
    const started = Date.now();
    let frame;
    const check = () => {
      const main = document.getElementById('main-content');
      const ready = location.pathname === handoff && main && main.innerText.trim().length > 20;
      if (ready || Date.now() - started > 2000) setHandoff(null);
      else frame = requestAnimationFrame(check);
    };
    frame = requestAnimationFrame(check);
    return () => cancelAnimationFrame(frame);
  }, [handoff, location.pathname]);

  useEffect(() => {
    if (!loading && user && user.onboarding_complete === false) {
      setShowOnboarding(true);
    }
  }, [user, loading]);

  const handleOnboardingComplete = (choice) => {
    setShowOnboarding(false);
    // Someone who finished the first-run plan (or chose a place to go) is not asked the one-screen quiz too.
    if (choice?.to || choice?.planned) {
      setQuizDone(true);
      setReplayFirstRun(false);
    }
    if (choice?.to) {
      // Keep a plain cover up until the lesson has content, so Today does not flash through on the way there.
      setHandoff(choice.to);
      navigate(choice.to);
    }
    // Onboarding saved this on the server; mirror it so the quiz can follow right away.
    updateUser({ onboarding_complete: true });
  };

  // The first-run flow also covers sign-up: it is open at /register for a signed-out visitor, and it stays open
  // (same place in the tree, so its state survives) when the account is made and the person becomes signed in.
  const flowOpen = showOnboarding || (!!user && user.onboarding_complete === false) || (!user && location.pathname === '/register');

  const showQuiz = !flowOpen && !quizDone && (replayFirstRun || shouldShowQuiz(user));

  const handleQuizDone = (data) => {
    setQuizDone(true);
    setReplayFirstRun(false);
    if (data.skipped) return;
    updateUser({ primary_track: data.primary_track });
    const first = data.queue && data.queue[0];
    if (first) navigate(lessonPath(first));
  };

  // Pip's nook is offered once, after a new user's first real action. It waits for the first-run flow and the quiz,
  // and while they are inside a lesson (so it never stacks on the "Lesson done" dialog).
  const showOffer = !flowOpen && !showQuiz && !offerDone && shouldShowNookOffer(user, location.pathname);

  const handleOfferDone = (saved) => {
    updateUser(saved);
    setOfferDone(true);
    // "Try the room" shows the room, so the yes does something the person can see.
    if (saved?.nook_enabled) navigate('/nook');
  };

  const firstRunOpen = flowOpen || showQuiz || showOffer;
  useEffect(() => {
    if (!firstRunOpen) return undefined;
    return holdFirstRun();
  }, [firstRunOpen]);

  if (loading) return <LoadingScreen />;

  if (bootError && !user) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-grove-forest px-4">
        <LoadError what="FloraGrove" onRetry={fetchUser} />
      </div>
    );
  }

  return (
    <>
      {handoff && !flowOpen && (
        <div className="fixed inset-0 z-intro bg-grove-forest" data-testid="handoff-cover">
          <p role="status" className="sr-only">Opening your lesson</p>
        </div>
      )}
      {flowOpen && <Onboarding onComplete={handleOnboardingComplete} replay={replayFirstRun} launchIntro />}
      {showQuiz && <QuizFlow onDone={handleQuizDone} />}
      {showOffer && <NookOfferCard onDone={handleOfferDone} />}
      <Routes>
        {/* Outside every shell: signed-out pages, the public bouquet and the first-run replay. */}
        <Route path="/login" element={user ? <Navigate to="/" replace /> : <LoginPage />} />
        <Route path="/register" element={user ? <Navigate to="/" replace /> : null} />
        <Route path="/confirm-email" element={<ConfirmEmailPage />} />
        <Route path="/forgot-password" element={user ? <Navigate to="/" replace /> : <ForgotPasswordPage />} />
        <Route path="/reset-password" element={<ResetPasswordPage />} />
        <Route path="/bouquet/:slug" element={<PublicBouquetPage />} />
        <Route path="/first-run" element={user ? null : <Navigate to="/login" replace />} />
        <Route path="/waitlist" element={<WaitlistPage />} />
        <Route path="/privacy" element={<PrivacyPage />} />
        <Route path="/terms" element={<TermsPage />} />

        {/* Signed in, full screen with no tab bar (see Deliberate departures in design/README.md). */}
        <Route element={<ProtectedFullScreen withHelp />}>
          <Route path="/greenhouse/:speciesId" element={<SpeciesDetailPage />} />
          <Route path="/guilds/:slug" element={guildsOnly(<GuildDetailPage />)} />
        </Route>
        <Route element={<ProtectedFullScreen />}>
          <Route path="/lessons/:lessonId" element={<LessonPage />} />
          {/* Verification is part of swapping; its only link is on the Swaps page, so it waits for the community flag too. */}
          <Route path="/verify" element={communityOnly(<VerifyPage />)} />
          <Route path="/admin/demo" element={<AdminDemoPage />} />
        </Route>

        {/* Signed in, inside the shell (tab bar and page frame). */}
        <Route element={<ProtectedShell />}>
          <Route path="/help-my-plant" element={<HelpMyPlantPage />} />
          <Route path="/search" element={<SearchPage />} />
          <Route path="/lessons" element={<LessonsPage />} />
          <Route path="/nook" element={<NookPage />} />
          <Route path="/help" element={<HelpPage />} />
          <Route path="/plants" element={<CollectionPage />} />
          <Route element={<CareShell />}>
            <Route path="/care/today" element={<CarePage />} />
            <Route path="/care/growth" element={<CareGrowthPage />} />
          </Route>
          <Route path="/greenhouse" element={<EncyclopediaPage />} />
          <Route path="/wants" element={<WantListPage />} />
          <Route path="/swaps" element={communityOnly(<SwapsPage />)} />
          <Route path="/rooms" element={<RoomPage />} />
          <Route path="/feed" element={communityOnly(<FeedPage />)} />
          <Route path="/plants/:plantId" element={<PlantDetailPage />} />
          <Route path="/add-plant" element={<AddPlantPage />} />
          <Route path="/bouquets" element={<BouquetsPage />} />
          <Route path="/bouquets/new" element={<AddBouquetPage />} />
          <Route path="/bouquets/:bouquetId" element={<BouquetDetailPage />} />
          <Route path="/groves" element={communityOnly(<GrovesPage />)} />
          <Route path="/groves/:groveId" element={communityOnly(<GroveDetailPage />)} />
          <Route path="/profile" element={<ProfilePage />} />
          {/* Hidden for v1 like badges and challenges (lib/features FLORIST_ENABLED, docs/product/launch-checklist.md). */}
          <Route path="/florist" element={FLORIST_ENABLED ? <FloristDashboard /> : <Navigate to="/care/today" replace />} />
          <Route path="/notifications" element={<NotificationsPage />} />
          <Route path="/swap" element={communityOnly(<SwapPage />)} />
          <Route path="/swaps/matches" element={communityOnly(<SwapMatchesPage />)} />
          <Route path="/swaps/:swapId" element={communityOnly(<SwapChatPage />)} />
          <Route path="/wishlist" element={communityOnly(<WishlistPage />)} />
          <Route path="/settings/notifications" element={<NotificationPreferencesPage />} />
          {/* Anything else that signed-in people type or follow lands here, with a way home. */}
          <Route path="*" element={<NotFoundPage />} />
        </Route>

        {/* Redirects. Goals, Challenges and the Encyclopedia moved; Today is home. */}
        <Route path="/" element={<Navigate to="/care/today" replace />} />
        <Route path="/care" element={<Navigate to="/care/today" replace />} />
        <Route path="/care/goals" element={<Navigate to="/care/today" replace />} />
        <Route path="/care/fieldnotes" element={<Navigate to="/greenhouse" replace />} />
        <Route path="/goals" element={<Navigate to="/care/goals" replace />} />
        {/* Hidden for the MVP (docs/product/scope-v1.md, "Too many surfaces"); pages/ChallengesPage.js is kept unrouted. */}
        <Route path="/challenges" element={<Navigate to="/care/today" replace />} />
        {/* Badges are dormant too (scope-v1, "Dormant"); pages/BadgesPage.js is kept unrouted. */}
        <Route path="/badges" element={<Navigate to="/care/today" replace />} />
        <Route path="/encyclopedia" element={<Navigate to="/greenhouse" replace />} />
        <Route path="/encyclopedia/:speciesId" element={<Navigate to="/greenhouse" replace />} />
      </Routes>
    </>
  );
}

function App() {
  return (
    <BrowserRouter>
      <AuthProvider>
        <TooltipProvider>
          <AppRoutes />
          <Toaster position="bottom-center" offset="calc(var(--nav-height, 4.5rem) + 0.75rem)" />
          <Analytics />
        </TooltipProvider>
      </AuthProvider>
    </BrowserRouter>
  );
}

export default App;
