# Researching Grove with limited user access

Status: **draft lens, not a study. No participants contacted, no findings.**
Source: a pasted article on UX research without access to users (summarized
and paraphrased here; not stored in the repo).

## Why this lens fits Grove

Grove has no shipped users, no support inbox and no sales or customer-success
team (`docs/product/confirmed-context.md` lists shipped status and usage as
unknown; `docs/research/README.md` says no participants are recruited and no
sessions have run). So most of the article's first move, "befriend the
colleagues closest to customers", has no Grove equivalent. The rest of its
advice still applies: use several indirect sources, label them honestly, and
ask for a small, steady commitment to talk to real people.

## What Grove already has, by the article's own categories

| Article technique | Grove today | Evidence type | Limit |
| --- | --- | --- | --- |
| Existing data and logs | Concept survey, 37 responses, May 22 to Oct 16, 2026 (`findings/2026-grove-concept-survey.md`). 14 "strict-new" respondents; 18 answered the new-owner block. | Attitudinal | Self-report about features that mostly don't exist. Small n for new owners. |
| Synthetic testing (the article says this is not research) | Study 002, five invented personas | Hypotheses only | Already labeled "Not evidence from real users". Keep it that way; never cite it in a claim. |
| Searching what people ask | Nothing yet. After the landing page is live, Search Console shows the queries that reach it; Google Trends shows public query interest. | Behavioral, unscreened | Searchers are not confirmed new owners. |
| Competitor and app-store reviews | Not done | Attitudinal, unscreened | Reviewers include collectors and pros. Tag a review as new-owner evidence only when the reviewer says so. |
| Colleagues near customers, call logs, tickets | None exist | n/a | Skip until real usage exists. |
| Recruit via panels | Study 001 screener drafted, none recruited | Behavioral if run | Costs money and contacts people: needs approval. |
| Small steady cadence (article: 5 people x 30 min, monthly) | Study 001 already scores 5 participants | Behavioral | The five-person rule is the article's heuristic, not a guarantee. Study 001 sets Grove's own thresholds. |

## Gaps to close before leaning on any of this

1. **Waitlist: 4 signups**, all from the landing page, Oct 22 to Nov 3, 2026
   (count only, checked Nov 30 against the database the backend `.env`
   points at; I haven't confirmed that is the same database the deployed page
   writes to). Per Hillary, signups agreed to app updates, not research, so
   they are not a research pool unless someone asks and they opt in
   separately. Four people is not a sample either way.
2. **Survey follow-up consent: yes**, per Hillary. The anonymized CSV has no
   contact fields, so reaching respondents needs the original file, and
   contacting them still needs approval.
3. **"New plant owner" definition: confirmed Nov 30, 2026.** See
   [new-plant-owner-definition.md](new-plant-owner-definition.md). Survey and
   review evidence can now be screened against it.

## What this lens suggests, in order

1. **Mine what exists, with labels.** Re-read the survey's 14 strict-new
   respondents separately from the 14 experienced ones. Write competitor-review
   themes into the evidence log as *attitudinal, unscreened*.
2. **Read public query data once the page is deployed.** Search Console and
   Google Trends can show what plant-care questions people type. Treat as a
   hypothesis source for the landing page and lessons outline, not proof of need.
3. **Ask for the small commitment.** Confirm the definition and decision owner
   for Study 001, then request five 30-minute sessions as the first batch.
4. **Hold claims to their evidence.** The landing hero ("Stop guessing when to
   water") is consistent with the survey's top new-owner stressor (watering,
   13 of 18 in the new-owner block), but that is self-report from a small
   group. Keep it as a hypothesis in any write-up.

## Approval gates (nothing here is done)

- Emailing waitlist or survey respondents: ask first.
- Recruiting through a panel or paying incentives: ask first.
- Posting recruitment calls anywhere public: ask first.
- Installing analytics on the landing page: ask first (privacy and consent).
