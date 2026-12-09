# Personal FloraGrove: your name, a quiz that counts, advanced lesson wording

Status: draft for Hillary's approval, 2026-12-09. Nothing here is built.

## Intent

Hillary's words: "i want my name to be a part of the app outside the username/email", "the quiz should be using results to lead to first lesson", "i want it to feel personal". She chose B (name and quiz) for everyone, plus C (custom lesson wording) "for the advanced tracks".

Everything under "Hillary decided" is hers. Everything marked **(proposed)** is a call made while writing this.

## Today

- Sign-up never asks for a name. `nameFromEmail` (frontend) and `display_name_from_email` (backend) guess one from the email, and nothing lets people change it. `PATCH /users/me` already accepts `display_name` (60 characters, content-filtered).
- The quiz picks a lesson by votes (`grove-backend/tracks.py`, `resolve_plan`). Of the 1,296 complete answer sets, 651 end in a tie that `TRACK_PRIORITY` breaks. Most experienced answers vote for nothing, so those people get the beginner soil test.
- Today already has `NextLessonCard`, which does not say why a lesson was picked.

## Approaches considered

| | Trade-off |
|---|---|
| A. Name only | Quickest; the quiz stays weak |
| **B. Name and quiz (chosen, for everyone)** | More work; no new care content |
| **C. Custom lesson wording (chosen, for advanced only)** | New writing; every new claim needs a source |

## Part 1: your name

- Sign-up asks **"What should we call you?"**, marked optional, above Email. Trimmed, 60 characters at most. Apple and Google sign-in keep the name they send.
- **The app stops guessing from the email**, in both frontend and backend. With no name, greetings leave it out ("Good morning") and Profile shows "Add your name" **(proposed)**.
- Profile's identity card gets an **Edit name** button that opens the existing settings sheet with one field, Save, and the existing save-error pattern.
- Existing accounts keep their current name until they edit it. Guessed names are not wiped **(proposed)**: we can't tell them from chosen ones.

## Part 2: a quiz that counts

A new `advanced` track joins the existing five. These answers vote for it: "A growing collection", "Plants are my job", "Check roots, soil and light", "Dialing in advanced care", "Skipping the basics", "I know the basics", "I like understanding how it works", "I want the science behind it". Its lessons are **Your window**, then the soil finger-test.

1. The track with the most votes wins.
2. **A tie goes to the "What would feel like a win?" answer** if its track is one of those tied. Otherwise the answers to question 1, then 4, then 2 decide **(proposed)**.
3. **No plants means no rescue or start-over lesson.** Anyone who answers "I don't have any yet" or "I don't own a plant yet" can't get Plant ER or Plant parent reset. Exception **(proposed)**: if they also say they were given a plant or want to save one, Plant ER is allowed. If nothing is left, they get "Your spot's light".
4. Nothing answered: the soil finger-test, as now.

The plan screen keeps its "Because you said" list. Saved results don't change until someone takes the quiz again.

## Part 3: Today feels like yours

```
Today                        [Plant help] [bell] [profile]
Good morning, Hillary
┌────────────────────────────────────┐
│ YOUR FIRST LESSON                  │
│ Habit stacking                     │
│ You said you want a simple care    │
│ routine.                  [Start]  │
└────────────────────────────────────┘
(today's plants, as now)
```

- The greeting follows the device clock: morning before noon, afternoon before 6, evening after.
- The lesson card sits at the top **until the first lesson is done**, then returns to its usual place, so plant care stays the focus **(proposed)**.
- The "You said" line comes from the "win" question. If it was skipped, the line is left out.
- The first-day banner drops its copy of the name, so it isn't said twice.

## Part 4: advanced lesson wording

Only people on the `advanced` track see this. Two styles:

| Style | Who | Wording |
|---|---|---|
| **Go deeper** | Advanced, any other question 4 answer | Practical; assumes the basics |
| **The science** | Advanced, and question 4 is "how it works" or "the science" | Explains the plant biology |

- It covers the two advanced lessons, **Your window** (4 cards) and the **soil finger-test** (5 cards). Interactive steps, card order and what gets saved stay the same; only the words change.
- **Sources:** new care claims come only from pages we open and read, starting with the RHS pages already in `lessons/sources.js`. Each is recorded there. If a page doesn't support a claim, the card keeps its standard wording.
- **Hillary reads and approves the wording before it ships.**

## Goals, non-goals, anti-goals

- **Goal:** people see their own name and a lesson that matches what they said.
- **Non-goals:** new lessons, changes to quiz questions, changing `@username`, turning on community features.
- **Anti-goals:** anything that feels like surveillance (no repeating answers beyond the one line), a required name, unsourced care advice.

## Constraints and conflicts

- **Audience:** `docs/product/confirmed-context.md` makes new plant owners the MVP audience and leaves experienced collectors for later. Part 4 serves the later group. It is limited to two existing lessons and is built last, so it can't hold up the rest.
- **Privacy:** `@username` is still made from the email. It must change before community features are turned on.
- **Done means:** large text, reduced motion, focus and error states checked; tests for every rule in Part 2 and all 1,296 answer sets; American English. No new colors or sizes outside the tokens.

## Order

1. Name. 2. Quiz rules. 3. Today. 4. Advanced wording. Parts 1 to 3 can ship without part 4.
