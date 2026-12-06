import React from 'react';
import LegalPage from '../components/LegalPage';
import { TERMS_UPDATED, TERMS_INTRO, TERMS_SECTIONS } from '../legal/terms';

// Public: reachable signed out, from sign-up and from the App Store listing.
export default function TermsPage() {
  return (
    <LegalPage
      title="Terms of Use"
      updated={TERMS_UPDATED}
      intro={TERMS_INTRO}
      sections={TERMS_SECTIONS}
      otherTo="/privacy"
      otherLabel="Read the Privacy Policy"
      testId="terms-page"
    />
  );
}
