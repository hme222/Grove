import { WELCOME_COPY, FINAL_COPY, SUCCESS_COPY } from './pactContent';

// Signing the pact is a promise, not a check of who someone is, so the screens don't say "verified".
const words = (v) => JSON.stringify(v).toLowerCase();

test('the welcome screen calls it the community pact, not verification', () => {
  expect(words(WELCOME_COPY)).not.toMatch(/verif/);
  expect(words(WELCOME_COPY)).toMatch(/community pact/);
});

test('the closing screen asks people to sign the pact', () => {
  expect(words(FINAL_COPY)).not.toMatch(/verif/);
  expect(FINAL_COPY.ctaAgree).toMatch(/pact/i);
});

test('the success screen and the badge name say the pact was signed', () => {
  expect(words(SUCCESS_COPY)).not.toMatch(/verif/);
  expect(SUCCESS_COPY.badgeName).toBe('Pact signed');
});
