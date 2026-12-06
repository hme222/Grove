import React from 'react';
import { AppLink } from '../AppLink';
import { GROVE_BRAND } from '../../constants/brand';

// Body of the "About FloraGrove" sheet: the mission, and where to read the privacy policy and terms.
export default function AboutSheetBody() {
  const link = 'inline-flex min-h-touch items-center underline underline-offset-2';
  return (
    <div className="space-y-4">
      <p className="font-ui text-sm text-grove-cream leading-relaxed">{GROVE_BRAND.mission}</p>
      <p className="font-ui text-sm text-grove-cream">
        <AppLink to="/privacy" className={link}>Privacy Policy</AppLink>
        <span aria-hidden="true">{' · '}</span>
        <AppLink to="/terms" className={link}>Terms of Use</AppLink>
      </p>
    </div>
  );
}
