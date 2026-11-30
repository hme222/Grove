# "New plant owner": operational definition

Status: **confirmed by the founder, Nov 30, 2026**, and recorded in
`docs/product/confirmed-context.md`. It is a recruitment rule, not evidence
that these people have the problem Grove solves.

## Why define it by behavior, not by label

A senior UX researcher would not recruit on "I'm new to plants". People
under-claim and over-claim, and the label says nothing about the problem Grove
solves. So the screener tests how many plants someone has, whether they make
the care decisions, and whether they have recently been unsure, and treats the
self-label as a bonus.

## Core criteria

A new plant owner is someone who has **0 to 2 indoor plants today**, including
someone who has no plant yet (founder, Nov 30, 2026). This matches the
survey's "strict-new" band exactly. All of these are required:

1. **Has 0 to 2 indoor plants today.**
2. **Makes, or will make, the care decisions themselves.** Someone who waters a
   parent's plants while they travel (one survey respondent) is not making
   care decisions.
3. **Has recently been unsure, or is plant-curious.** With a plant, they were
   unsure in the last 30 days what it needed (water, light, or looking unwell)
   and can describe what happened. With no plant yet, they are plant-curious or
   want to be a plant person (founder's wording, Nov 30, 2026). The 30-day
   bound for the has-a-plant group is still my proposal.
4. **Not a plant professional or collector, and no Grove involvement.** No
   florists, nursery or garden-center staff, plant influencers, or people
   who have helped build Grove.

Two sub-groups, analyzed separately so one doesn't hide the other: **has a
plant** and **no plant yet**.

## Where excluded groups go

| Group | Why excluded from the MVP study | Goes to |
| --- | --- | --- |
| Mostly buys or receives bouquets | Not confirmed as in scope; different problem | Later study, if bouquets stay in scope |
| Owns 3 or more and describes themselves as experienced | The confirmed first expansion audience | Collector study |
| Owns plants but says they are not good at them (2 survey respondents) | Likely close to new owners, but unproven | Second wave, analyzed separately |
| Florists, influencers, horticulturalists | Confirmed later, distinct audiences | Separate discovery |

## Mix to aim for in the first five sessions

Not quotas, a coverage check so five people don't all look alike:

- At least 1 with no plant yet and at least 1 with a plant.
- At least 2 who were given their first plant rather than buying it (if they have one).
- At least 1 who has lost a plant.
- At least 1 who uses large text, zoom, or a screen reader (the
  accessibility rule in `CLAUDE.md` applies to research as well as screens).
- A spread of ages and of how often they check on their plants.

## Study 001 and people with no plant yet

Decided (founder, Nov 30, 2026): the stand-in for someone with no plant is the
**virtual plant** in the app, in place of "add one real plant". Assumption to
confirm: this means the practice plant and Pip room that Study 002 read from
spec v2 and the inline prototype. I haven't checked whether that build is
ready to put in front of participants.

What this means for the study:

- The no-plant group tests the virtual-plant path only. Their sessions can't
  show whether real-plant care guidance is trusted, and shouldn't be pooled
  with the has-a-plant group.
- Study 001's artifact list needs a virtual-plant branch, and its thresholds
  need a separate line for this group.
- Plant-curious people may not have the "recent uncertainty" to describe, so
  the screener should ask what draws them to plants instead.

Survey findings about strict-new people (n=14, for example light-confidence
mean 2.38) now line up with this definition, but they were self-reported and
still aren't evidence of need.

## What would change this

If early sessions show the screener excludes people who clearly have the
problem, or admits people who don't, revise the criteria and log why. Don't
loosen them quietly to fill sessions.
