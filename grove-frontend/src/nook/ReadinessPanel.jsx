import React, { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Check } from 'lucide-react';
import { speciesAPI } from '../lib/api';
import { READINESS_STEP_LABELS, READINESS_STATE_LABELS } from './nookCopy';
import { PAPER_BUTTON, PAPER_BUTTON_QUIET, PAPER_ERROR, PAPER_FIELD, PAPER_LABEL, PAPER_LINK, PAPER_PANEL } from './paperStyles';

// For people with no plant yet. They pick a species and tick off three steps. The
// plant has only seed, sprouting, and ready states, and it never has a need.
export default function ReadinessPanel({ readiness, busy, onStart, onStep }) {
  const navigate = useNavigate();
  const [changing, setChanging] = useState(false);
  const [query, setQuery] = useState('');
  const [results, setResults] = useState(null);
  const [searching, setSearching] = useState(false);
  const [error, setError] = useState('');
  // A tapped button is replaced by the next screen, which would drop focus to the page. The tap says where focus
  // goes next ('heading', 'query' or 'step'), and the effect below moves it once the new screen is on the page.
  const sectionRef = useRef(null);
  const headingRef = useRef(null);
  const pendingFocus = useRef(null);

  useEffect(() => {
    const target = pendingFocus.current;
    if (!target) return;
    pendingFocus.current = null;
    const section = sectionRef.current;
    let el = null;
    if (target === 'query') el = section?.querySelector('[data-testid="readiness-query"]');
    if (target === 'step') {
      el = section?.querySelector('[data-testid^="readiness-step-"]') || section?.querySelector('[data-testid="readiness-add-plant"]');
    }
    (el || headingRef.current)?.focus();
  }, [readiness, changing]);

  const search = async (event) => {
    event.preventDefault();
    if (query.trim().length < 2) {
      setError('Type at least two letters.');
      return;
    }
    setError('');
    setSearching(true);
    try {
      const res = await speciesAPI.search(query.trim());
      setResults(res.data || []);
    } catch (_e) {
      setError('Couldn’t search plants. Try again.');
    } finally {
      setSearching(false);
    }
  };

  const pick = (species) => {
    pendingFocus.current = 'heading';
    setChanging(false);
    setResults(null);
    setQuery('');
    onStart(species.id);
  };

  if (!readiness || changing) {
    return (
      <section ref={sectionRef} className={PAPER_PANEL} data-testid="readiness-search">
        <h2 ref={headingRef} tabIndex={-1} className="mb-1 font-plant text-lg text-grove-root focus:outline-none">Getting ready for a plant?</h2>
        <p className="mb-3 font-ui text-sm text-grove-ink">Pick the plant you have in mind. You&apos;ll get ready for it in three small steps.</p>
        <form onSubmit={search} className="flex gap-2">
          <label className={`flex-1 ${PAPER_LABEL}`}>
            Plant name
            <input
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder="Snake plant"
              className={`${PAPER_FIELD} normal-case tracking-normal`}
              data-testid="readiness-query"
            />
          </label>
          <button
            type="submit"
            aria-busy={searching}
            className={`${PAPER_BUTTON} self-end`}
            data-testid="readiness-search-button"
          >
            Search
          </button>
        </form>
        {error && (
          <p role="alert" className={`mt-2 ${PAPER_ERROR}`} data-testid="readiness-error">
            {error}
          </p>
        )}
        {/* Always on the page so a screen reader hears the result of each search. Spoken only when there are results. */}
        <p role="status" className={results && results.length === 0 ? 'mt-2 font-ui text-sm text-grove-inkSoft' : 'sr-only'} data-testid="readiness-results-status">
          {results === null ? '' : results.length === 0 ? 'No plants found. Try another name.' : `${Math.min(results.length, 8)} ${Math.min(results.length, 8) === 1 ? 'plant' : 'plants'} found.`}
        </p>
        {results && results.length > 0 && (
          <ul className="mt-3 space-y-2">
            {results.slice(0, 8).map((species) => (
              <li key={species.id}>
                <button
                  type="button"
                  onClick={() => pick(species)}
                  className="min-h-touch w-full rounded-small border-hairline border-grove-paperBorder bg-grove-paperCard px-4 py-3 text-left font-ui text-sm text-grove-ink hover:border-grove-paperGreen"
                  data-testid={`readiness-result-${species.id}`}
                >
                  {species.common_name}
                </button>
              </li>
            ))}
          </ul>
        )}
        {readiness && (
          <button type="button" onClick={() => { pendingFocus.current = 'heading'; setChanging(false); }} className={`mt-3 ${PAPER_LINK}`}>
            Keep {readiness.species_name}
          </button>
        )}
      </section>
    );
  }

  return (
    <section ref={sectionRef} className={PAPER_PANEL} data-testid="readiness-panel">
      <h2 ref={headingRef} tabIndex={-1} className="font-plant text-lg text-grove-root focus:outline-none">Getting ready for a {readiness.species_name}</h2>
      <p role="status" className="mb-3 font-ui text-sm text-grove-ink" data-testid="readiness-state">
        {READINESS_STATE_LABELS[readiness.state]}. This is a practice plant, so it never needs anything.
      </p>
      <ul className="space-y-2">
        {readiness.steps.map((step) => (
          <li key={step.id} className="flex items-center justify-between gap-3 rounded-small bg-grove-paperCard px-4 py-3">
            <span className="font-ui text-sm text-grove-ink">{READINESS_STEP_LABELS[step.id]}</span>
            {step.done ? (
              <span className="inline-flex items-center gap-1 font-ui text-sm text-grove-paperAccent" data-testid={`readiness-done-${step.id}`}>
                <Check className="h-4 w-4" aria-hidden="true" />
                Done
              </span>
            ) : (
              <button
                type="button"
                onClick={() => { pendingFocus.current = 'step'; onStep(step.id); }}
                aria-busy={busy}
                className={PAPER_BUTTON_QUIET}
                data-testid={`readiness-step-${step.id}`}
              >
                Mark done
              </button>
            )}
          </li>
        ))}
      </ul>

      {readiness.state === 'ready' && (
        <div className="mt-3" data-testid="readiness-ready">
          <p className="font-ui text-sm text-grove-ink">
            A {readiness.species_name} usually likes water about every {readiness.watering_days} days. That is a rough starting point, not a schedule.
          </p>
          <p className="mb-2 font-plant text-base text-grove-root">Ready to meet a real one?</p>
          <button
            type="button"
            onClick={() => navigate('/add-plant')}
            className={PAPER_BUTTON}
            data-testid="readiness-add-plant"
          >
            Add a plant
          </button>
        </div>
      )}

      <button type="button" onClick={() => { pendingFocus.current = 'query'; setChanging(true); }} className={`mt-3 ${PAPER_LINK}`} data-testid="readiness-change">
        Pick a different plant
      </button>
    </section>
  );
}
