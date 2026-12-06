import React from 'react';
import LegalPage from '../components/LegalPage';
import { PRIVACY_UPDATED, PRIVACY_INTRO, PRIVACY_SECTIONS } from '../legal/privacy';

// Public: reachable signed out, from sign-up and from the App Store listing.
export default function PrivacyPage() {
  return (
    <LegalPage
      title="Privacy Policy"
      updated={PRIVACY_UPDATED}
      intro={PRIVACY_INTRO}
      sections={PRIVACY_SECTIONS}
      otherTo="/terms"
      otherLabel="Read the Terms of Use"
      testId="privacy-page"
    />
  );
}
