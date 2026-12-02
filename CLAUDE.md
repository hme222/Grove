# Grove (FloraGrove)

Plant-care app for new plant owners. This folder (`main` branch) is the canonical Grove repo. `Grove-merge` (`merge/nook-into-main`), `Grove-nook` (`feat/light-map`) and `Grove-onboarding` (`onboarding`) are working copies of feature branches; do not treat them as sources of truth or copy files between them by hand.

## Layout

- `grove-frontend/`: React app (craco). `npm test`, `npm run build`. Design tokens are generated from `design/tokens.json` with `npm run tokens`; never edit the generated CSS or Tailwind theme.
- `grove-backend/`: FastAPI (Python); dependencies in `requirements.txt`. Deployment notes in `docs/deploy-backend.md`.
- `grove-landing/`: waitlist/landing page.
- `design/`: tokens (`tokens.json` is the single source), design canvases, and `design/README.md` with the current status.
- `docs/product/confirmed-context.md`: founder-confirmed audience and scope. `docs/research/`: research system and studies. `docs/designpowers/` and `docs/superpowers/`: briefs and plans.

## Rules

- Primary MVP audience is new plant owners. Do not generalize evidence from collectors, florists, influencers or horticulturalists to them, or the reverse. Check `confirmed-context.md` before audience-dependent decisions.
- MVP decisions optimize for early care confidence, understandable next actions, and safe recovery from mistakes.
- `.env` holds secrets and is untracked; never print or commit values.
- Do not claim plant-care advice is verified unless the source is recorded. Plant safety and toxicity claims need a cited source.
- Large-text, reduced-motion, focus management and error states are part of "done" for any screen change (recent panel runs fixed these repeatedly).
- Ask before deploying, publishing, or emailing anything.
