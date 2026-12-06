import React, { useEffect, useRef } from 'react';
import { AppLink } from './AppLink';
import { FloraGroveWordmark } from '@/components/brand/FloraGroveWordmark';

export const SUPPORT_EMAIL = 'support@floragrove.app';
export const COMPANY = 'FloraGrove LLC';
export const COMPANY_PHONE = '518-400-4590'; // the company's number, given for publication

// One layout for the privacy policy and the terms: a title, a date, then headed sections. Each section is
// { heading, body: [paragraph | { list: [...] }] }. Plain words, one h1, h2 per section, focus moves to the title.
export default function LegalPage({ title, updated, intro, sections, otherTo, otherLabel, testId }) {
  const headingRef = useRef(null);
  useEffect(() => {
    document.title = `${title} · FloraGrove`;
    if (headingRef.current) headingRef.current.focus({ preventScroll: true });
  }, [title]);

  return (
    <main className="min-h-screen bg-grove-forest px-4 py-8" data-testid={testId}>
      <div className="mx-auto w-full max-w-prose">
        <p className="mb-6"><AppLink to="/" aria-label="FloraGrove home" className="inline-flex min-h-touch items-center"><FloraGroveWordmark size={26} /></AppLink></p>
        <h1 ref={headingRef} tabIndex={-1} className="font-plant text-3xl text-grove-cream focus:outline-none">{title}</h1>
        <p className="mt-2 font-ui text-sm text-grove-sage">Last updated: {updated}</p>
        <p className="mt-4 font-ui text-base leading-relaxed text-grove-cream">{intro}</p>
        {sections.map((s) => (
          <section key={s.heading} className="mt-8" aria-labelledby={`h-${s.heading.replace(/\W+/g, '-').toLowerCase()}`}>
            <h2 id={`h-${s.heading.replace(/\W+/g, '-').toLowerCase()}`} className="font-plant text-xl text-grove-cream">{s.heading}</h2>
            {s.body.map((b, i) => (typeof b === 'string'
              ? <p key={i} className="mt-3 font-ui text-base leading-relaxed text-grove-cream">{b}</p>
              : (
                <ul key={i} className="mt-3 list-disc space-y-2 pl-6 font-ui text-base leading-relaxed text-grove-cream">
                  {b.list.map((item) => <li key={item}>{item}</li>)}
                </ul>
              )))}
          </section>
        ))}
        <section className="mt-8" aria-labelledby="h-contact">
          <h2 id="h-contact" className="font-plant text-xl text-grove-cream">Contact us</h2>
          <p className="mt-3 font-ui text-base leading-relaxed text-grove-cream">
            {COMPANY}. Write to{' '}
            <a href={`mailto:${SUPPORT_EMAIL}`} className="underline underline-offset-2">{SUPPORT_EMAIL}</a>, or call{' '}
            <a href={`tel:+1${COMPANY_PHONE.replace(/\D/g, '')}`} className="underline underline-offset-2">{COMPANY_PHONE}</a>.
          </p>
          <p className="mt-3 font-ui text-base text-grove-cream">
            <AppLink to={otherTo} className="inline-flex min-h-touch items-center underline underline-offset-2">{otherLabel}</AppLink>
          </p>
        </section>
      </div>
    </main>
  );
}
