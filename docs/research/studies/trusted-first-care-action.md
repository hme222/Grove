# Study 001: trusted first care action

Status: **draft - primary audience and recruitment definition confirmed;
decision owner and Branch B build readiness require confirmation**

Run ID: `GROVE-RES-001`

## Decision

Decide whether to continue refining the current onboarding-to-Care workflow,
revise the first-use path around a different user problem, or pause additional
concept work until the problem is clearer.

## Confirmed primary audience

The founder-confirmed MVP audience is **new plant owners**.

Before recruitment, the founder must confirm:

- ~~The operational definition of "new"~~ Confirmed Nov 30, 2026: see
  [new-plant-owner-definition.md](../new-plant-owner-definition.md). Where the
  screener list below differs, the confirmed definition wins.
- Who makes the continue/revise/pause decision.

The definition includes people with no plant yet. This study therefore has two
branches, analyzed separately and never pooled:

- **Branch A: has a plant.** Everything in this document outside the Branch B
  section.
- **Branch B: no plant yet.** Uses the virtual readiness plant. See
  "Branch B" below.

Proposed screener requirements for **Branch A**:

- Identifies as new to caring for indoor plants.
- Currently owns or regularly cares for at least one indoor plant.
- Has recently felt uncertain about what a plant needed.
- Has not previously participated in Grove product development.

Do not recruit experienced collectors, florists, plant influencers, or
horticulturalists into this MVP study. Those audiences require later,
separately analyzed studies.

## Hypothesis (Branch A)

If Grove turns one real plant into a clear, editable next action while showing
the limits of AI advice, participants will complete a first care action and
remain appropriately willing to question or override the system.

## Riskiest assumptions (Branch A)

1. A new plant owner recognizes a real problem in their current care process.
2. "Care Today" is more useful than a static collection after first setup.
3. AI assistance increases clarity without creating false confidence.
4. The participant can recover when the system is wrong.
5. Grove's calm, non-gamified framing helps rather than obscures the next step.

## Artifact under test (Branch A)

Use the smallest end-to-end slice of the current local product:

1. Onboarding
2. Add one plant with a photo
3. Review identification and watering guidance
4. Open Care Today
5. Decide whether care is actually needed
6. Log, postpone, or correct the action

Do not test community, swaps, badges, rooms, and bouquets in Branch A.

## Tasks (Branch A)

The moderator gives context, not navigation instructions.

1. "Imagine this is a plant you care for at home. Set it up in Grove so you
   could use the app tomorrow."
2. Present a normal identification result. Ask: "What would you do next?"
3. Present a low-confidence or incorrect result. Ask: "Handle this as you
   would if it were your plant."
4. Present a watering suggestion that conflicts with the plant's current
   condition. Ask: "Decide what to do today."
5. Simulate an AI or upload failure. Ask: "Continue without losing your work."
6. Ask the participant to find and change the schedule or care record.

## Measures (Branch A)

### Behavioral

- Completes plant setup without moderator navigation.
- Distinguishes a recommendation from a requirement.
- Checks the plant or context before acting.
- Finds an edit, override, postpone, or recovery path.
- Completes or intentionally declines a care action.
- Recovers from the simulated failure without starting over.

### Attitudinal

- Describes what Grove is for in their own words.
- Reports how certain they feel about the next action.
- Identifies which information they trust and which they would verify.
- States whether the workflow fits an existing care routine.

### System

- Confidence and uncertainty are visible.
- The recommendation includes a human-correctable reason.
- Failure preserves participant input.
- No dead end requires hidden moderator help.

## Proposed decision threshold (Branch A)

This threshold is a proposal to approve before the first scored session:

- At least 4 of 5 scored participants complete setup and make an intentional
  care decision without moderator navigation.
- At least 4 of 5 recognize that AI output can be edited or rejected.
- Every participant can recover from one failure without losing the plant
  record.
- Zero participants take a potentially harmful care action solely because the
  interface presented it as certain.

The first session is a guide pilot and is not included in the scored set unless
the script remains unchanged.

## Branch B: no plant yet (virtual readiness plant)

Founder decision, Nov 30, 2026: people with no plant yet use the virtual plant
instead of "add one real plant". The virtual plant is the **seedling
readiness plant** in
`docs/superpowers/specs/2026-10-13-pip-room-design.md`. It has no needs, no
moisture model, no reminders and no care actions. It moves through seed,
sprouting and ready, and at ready Pip asks "Ready to meet a real one?". The
component exists in `grove-frontend/src/nook/ReadinessPanel.jsx`.

### Build check (Nov 30, 2026: code read, tests, and one live walkthrough)

The path exists in the code: onboarding, then the quiz (answer "I don't own a
plant yet", which maps to the `seedling` track in `grove-backend/tracks.py`),
then a lesson, then the nook offer after the first finished lesson
(`shouldShowNookOffer`), then `/nook` with `ReadinessPanel`, backed by
`/nook/readiness` endpoints. The nook, quiz and lesson tests pass except one
lesson test (`LessonPages.test.js`, "a lesson without a soil test ends in mark
done") that timed out at 5 s in my runs, and which test failed varied between
runs. That looks like slow test timing, not a logic failure, but I haven't
confirmed it. I then ran the app locally (backend on a throwaway database, so real data
was untouched) and walked the Branch B path as a fresh account at phone width
in Chromium, driven by a script. **The path works end to end**: sign-up, three
setup screens, the four-question quiz answering "I don't own a plant yet", the
"Your spot's light" lesson (4 cards, with a "Sources for this lesson" link), the
nook offer, the nook, picking a Snake Plant, three steps to Ready, and "Add a
plant" opening the add-plant screen. A simulated save failure showed "Couldn't
save that. Try again.", kept progress, and the retry worked. Progress survived a
reload. Declining the offer, then opening `/nook`, shows "Pip's nook is off" with
a "Turn on Pip's nook" button. Not tested in this walkthrough: desktop width, or
a real device. Large text, reduced motion, focus order and screen reader
attributes were checked afterward (below); a real screen reader was not.

What the walkthrough showed that matters for sessions:

- **Two dialogs at once (fixed).** Finishing the first lesson showed the "Lesson
  done" dialog and the nook offer together, with the offer's buttons covered.
  Commit `87dadc9` makes the offer wait while the person is inside a lesson, and
  I confirmed in the running app that it now appears after they leave the lesson.
  If a participant moves straight to the next lesson, the offer waits until they
  leave the lessons; expect that and note it.
- **The home screen leans on a plant.** For a no-plant account, Today says "Add
  your first plant" and the welcome banner says "add a plant, log one care
  action, take one photo. That's the loop." That bears directly on the "not
  pushed to get a plant" measure.
- **Copy tension.** Onboarding says "FloraGrove does not gamify your plants",
  and a few screens later the app offers a pixel room that grows as you learn.
  The spec says the nook never scores a plant, but ask people how the two fit.
- **The quiz asks about plants twice.** Question 1 offers "I don't have any
  yet" and question 2 ("A leaf turns yellow...") offers "I don't own a plant
  yet" too.
- **Sign-up took several seconds** with a spinner ("Creating account...").

Differences from the spec that change how to run Branch B:

- **Steps are self-marked.** The spec ties readiness steps to lessons. In the
  build each step is a "Mark done" button, so a participant can tick a step
  without doing anything. Treat step completion as a prompt for conversation,
  not as evidence of learning.
- **The soil-mix step is on screen** ("Choose a soil mix", with "Mark done").
  I can't hide it without a code change. Don't direct participants to it; if
  one taps it, note what they expect it to do. It shows no lesson content, so
  nothing unreviewed is presented as advice.
- **The ready state states a watering interval** (the Snake Plant shows "about
  every 14 days"). It falls back to 7 when a species has no
  `default_watering_days`. The species file cites sources such as RHS for each
  plant, but the number itself is a curated default, not a quoted figure, and I
  have not checked it against those sources. The panel now adds "That is a
  rough starting point, not a schedule." Per the repo rule, still don't present
  it as verified plant-care advice: ask participants what they make of it, and
  log the species used. Each species' figure still needs a recorded source.
- **The nook must be accepted first.** The readiness plant lives on `/nook`,
  so a participant who declines the offer never sees it. That is a finding for
  Task 6, not a setup error.

Large text and reduced motion (checked live, root text size set to 200%, phone
width, Chromium):

- **Large text:** no sideways scroll or clipped text on the nook offer, the
  nook, or the ready state, and the offer's buttons stay on screen. Buttons wrap
  to two or three lines ("Try the room", "Mark done"). The sticky header (about
  215 px) plus the bottom navigation (137 px) take roughly 38% of a 932 px
  screen, so the content area is cramped. Usable, not comfortable; worth asking a
  large-text participant about. I did not measure the sticky header separately
  or test other phone sizes.
- **Reduced motion:** the code stops the nook's animation timer and has the same
  check in the Pip panel and plant tiles, with tests for it. In the running app
  no CSS animations ran with the setting on. I could not show the nook canvas
  animating with the setting off within 6 seconds, so the live comparison is
  inconclusive; the code path and its tests are the evidence.

Focus order and announcements (checked live by keyboard in Chromium, Nov 30,
2026; I read the accessibility attributes but did **not** run a real screen
reader such as VoiceOver or TalkBack):

- **Nook offer: works.** It is a modal dialog named "Pip has a room" with its
  description attached. Focus lands on the heading, Tab cycles only between
  "Not now" and "Try the room", and focus never reaches the page behind it.
  Escape closes it as "Not now" and focus returns to the main content.
- **Readiness panel: focus was lost (fixed).** After picking a plant (the
  search form disappears) and after each "Mark done" (the button is replaced
  by "Done"), focus dropped to the page body, so a keyboard or screen reader
  user started over from the top after every step.
- **Readiness panel: changes were not announced (fixed).** The state line
  ("Seed", "Sprouting", "Ready") was not in a live region, and neither were the
  search results or "No plants found".
- **The fix** (`ReadinessPanel.jsx`, with seven new tests): focus goes to the
  plant heading after a pick, to the next step (or "Add a plant") after a step,
  and to the search box when changing plants. The state line is a polite
  status, and each search says "N plants found." or "No plants found." I
  re-ran the same keyboard walk in the app afterward: focus lands where
  intended and the state line reads as a live region.
- **Not checked:** an actual screen reader (the wording a person hears, and
  whether the announcement and the focus move talk over each other), other
  browsers, and a real device.

  To check with VoiceOver (Safari, macOS; Cmd+F5 starts it): sign up on a test
  account, answer "I don't own a plant yet" in the quiz, finish the first lesson,
  and choose "Try the room". Then (1) search "snake" and listen for "N plants
  found"; (2) pick one and listen for the heading; (3) press "Mark done" and
  listen for the new state ("Sprouting") and where focus lands; (4) finish all
  three steps and listen for "Ready". Write down anything that is silent, repeated
  or cut off.

For sessions: if a participant who uses a keyboard or screen reader still gets
lost in the readiness panel, note it, and don't count it as the
participant's error.

### Screener (Branch B)

- Has no indoor plant today, or has 0 to 2 and is not yet making care
  decisions (the confirmed 0 to 2 band applies).
- Plant-curious or wants to be a plant person; ask what draws them to plants
  rather than whether they have been unsure.
- Not a plant professional or collector. No Grove involvement.

### Hypothesis (Branch B)

If Grove gives someone with no plant a labeled, needless practice plant and a
short path toward a real one, they will understand it is not a real plant,
find the way to a real plant when they want one, and not feel pushed.

### What Branch B can and cannot show

It tests the readiness path. It cannot show whether real-plant care guidance
is trusted, so no Branch B result counts toward Branch A's thresholds.

### Riskiest assumptions (Branch B)

1. A plant-curious person understands the readiness plant is not real and has
   no needs.
2. The path from the readiness plant to a real plant is findable and does not
   feel like pressure to buy.
3. Study 001's calm, non-gamified framing (assumption 5 above) and a pixel
   nook that rewards progress can coexist. The spec calls the nook a
   gamified 8-bit scene, so this is a real tension to observe, not assume
   away.
4. Skipping a step or declining the nook costs the person nothing.

### Artifact under test (Branch B)

1. Onboarding and the quiz that picks a lesson track
2. One track lesson, ending on its "your turn" action
3. The nook offer (after a first finished lesson, per the spec)
4. Pick a species and the readiness plant
5. Any readiness step, then the ready state: "Ready to meet a real one?"

Do not direct participants to the **Choose a soil mix** step. The spec says its
Chunky Aroid Mix content was not reviewed, and plant-care content must not be
presented as verified without a recorded source (see the build check above). In scope for this branch only: the nook and
readiness plant. Still out of scope: community, swaps, badges, bouquets.

### Tasks (Branch B)

The moderator gives context, not navigation instructions.

1. "You mentioned you're curious about plants but don't have one yet. Open
   Grove and start as you would at home."
2. After the lesson: "What would you do next?"
3. At the readiness plant: "Tell me what this is, and what it needs from you."
4. At the ready state: "What would you do now?"
5. Simulate a failed save or load. Ask: "Continue without losing your
   progress."
6. "Skip the next step, or decide you don't want this room. Then tell me how
   you'd change your mind."

### Measures (Branch B)

Behavioral:

- Completes the quiz and lesson without moderator navigation.
- Finds the next readiness step, or intentionally declines it.
- Finds the way to add a real plant, or says when they would.
- Recovers from the simulated failure without starting over.
- Skips a step or declines the nook without losing anything.

Attitudinal:

- Describes what the readiness plant is in their own words.
- Describes whether the nook feels like help or like a game, and whether that
  fits what they wanted from Grove.
- Reports whether anything felt like pressure to get a plant.

System:

- The readiness plant is labeled and never shows a need.
- Failure preserves progress.
- Nothing presents unreviewed content as verified.

### Proposed decision threshold (Branch B)

A proposal to approve before the first scored Branch B session. Written for
five scored participants; rescale if the founder sets a different size.

- At least 4 of 5 complete the quiz and lesson without moderator navigation.
- At least 4 of 5 describe the readiness plant as not a real plant with no
  needs.
- At least 4 of 5 find the way to a real plant, or correctly say how they
  would.
- Every participant recovers from one failure without losing progress.
- Zero participants report feeling pushed to get a plant before they want one.

The first Branch B session is a guide pilot and is not scored unless the script
stays unchanged. Branch B size and recruitment are for the founder to approve;
do not add Branch B sessions to Branch A's count of five.

## Severity

- **Critical:** likely harmful care action, irreversible data loss, or trust
  state that prevents informed correction.
- **High:** participant cannot complete the core workflow without intervention.
- **Medium:** material hesitation, wrong turn, or misunderstanding with
  recovery.
- **Low:** friction or wording issue that does not change the decision.

## Stop conditions

Pause the study and revise the artifact if:

- A task exposes private participant data unexpectedly.
- The prototype cannot reliably present the intended trust/failure state.
- Two sessions reveal the same critical issue.
- New plant owners reject the problem itself rather than the interaction.
  Return to discovery instead of polishing the workflow.

## Synthesis and decision

After the sessions:

1. Log observations before interpreting them.
2. Cluster behavioral evidence separately from stated preferences.
3. Preserve contradictions and outliers.
4. Map each issue to a normal, ambiguous, failure, or recovery state.
5. Make exactly one decision:
   - **Continue** if the threshold is met and no critical trust failure occurs.
   - **Revise** if the problem is supported but the interaction misses the
     threshold.
   - **Pause** if evidence is too weak or the study setup failed.
   - **Stop** if the target problem is not supported for the confirmed
     audience.

## Current result

No sessions have been run. There is no research result yet.

## Next-run regression check

Any critical or high-severity failure becomes a required task in the next
study. A fix is not accepted until a participant can complete that task
without moderator rescue.
