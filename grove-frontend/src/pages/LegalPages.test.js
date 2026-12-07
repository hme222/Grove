import React, { act } from 'react';
import { createRoot } from 'react-dom/client';

const mockNavigate = jest.fn();
jest.mock('react-router-dom', () => ({
  useNavigate: () => mockNavigate,
  useLocation: () => ({ pathname: '/privacy' }),
}), { virtual: true });
jest.mock('@/components/brand/FloraGroveWordmark', () => ({ FloraGroveWordmark: () => <span>FloraGrove</span> }));

import PrivacyPage from './PrivacyPage';
import TermsPage from './TermsPage';

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

let container; let root;
const mount = async (Page) => { await act(async () => { root.render(<Page />); }); };
const text = () => container.textContent;

beforeEach(() => {
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
});
afterEach(async () => { await act(async () => root.unmount()); container.remove(); });

describe.each([
  ['Privacy Policy', PrivacyPage, 'privacy-page'],
  ['Terms of Use', TermsPage, 'terms-page'],
])('%s', (title, Page, testId) => {
  test('has one h1 with the title, a date and the company, and moves focus to the heading', async () => {
    await mount(Page);
    const h1s = container.querySelectorAll('h1');
    expect(h1s).toHaveLength(1);
    expect(h1s[0].textContent).toBe(title);
    expect(document.activeElement).toBe(h1s[0]);
    expect(document.title).toContain(title);
    expect(container.querySelector(`[data-testid="${testId}"]`)).not.toBeNull();
    expect(text()).toMatch(/Last updated: [A-Z][a-z]+ \d{1,2}, \d{4}/);
    expect(text()).toContain('FloraGrove LLC');
  });

  test('gives the support email as a working link', async () => {
    await mount(Page);
    const link = container.querySelector('a[href="mailto:support@floragrove.app"]');
    expect(link).not.toBeNull();
    expect(link.textContent).toBe('support@floragrove.app');
  });

  test('sections are headed with h2 in order, and each one has words under it', async () => {
    await mount(Page);
    const sections = container.querySelectorAll('section');
    expect(sections.length).toBeGreaterThanOrEqual(8);
    sections.forEach((s) => {
      expect(s.querySelector('h2')).not.toBeNull();
      expect(s.textContent.length).toBeGreaterThan(40);
    });
  });

  test('links to the other page', async () => {
    await mount(Page);
    const other = title === 'Privacy Policy' ? '/terms' : '/privacy';
    expect(container.querySelector(`a[href="${other}"]`)).not.toBeNull();
  });

  test('gives the company phone as a call link, and no other phone number or a personal email', async () => {
    await mount(Page);
    const call = container.querySelector('a[href="tel:+15184004590"]');
    expect(call).not.toBeNull();
    expect(call.textContent).toBe('518-400-4590');
    const numbers = text().match(/\d{3}[-. ]\d{3}[-. ]\d{4}/g) || [];
    expect(numbers).toEqual(['518-400-4590']);
    expect(text()).not.toMatch(/gmail\.com/i);
  });
});

describe('Privacy Policy facts', () => {
  beforeEach(async () => { await mount(PrivacyPage); });

  test('names the outside services the app really uses', () => {
    ['Anthropic', 'MongoDB Atlas', 'Render', 'Vercel', 'Google', 'Apple'].forEach((name) => expect(text()).toContain(name));
  });

  test('says what is not done: no selling, no ads', () => {
    expect(text()).toMatch(/do not sell/i);
    expect(text()).toMatch(/no ads|do not show ads/i);
  });

  test('says how to delete the account in the app and what stays in backups', () => {
    expect(text()).toMatch(/Profile/);
    expect(text()).toMatch(/Delete account/);
    expect(text()).toMatch(/backups?/i);
  });

  test('says reports and blocks are kept, that a reported item is copied, and what deletion does to them', () => {
    expect(text()).toMatch(/reports you make/i);
    expect(text()).toMatch(/people you block/i);
    expect(text()).toMatch(/copy of what was reported/i);
    expect(text()).toMatch(/delete.*reports/i);
  });

  test('says photos you submit for plant checks go to Anthropic', () => {
    expect(text()).toMatch(/photo/i);
    expect(text()).toMatch(/Anthropic/);
  });
});

describe('Terms facts', () => {
  beforeEach(async () => { await mount(TermsPage); });

  test('says plant-care and safety information is general guidance, not expert advice', () => {
    expect(text()).toMatch(/general guidance/i);
    expect(text()).toMatch(/veterinarian|poison control/i);
  });

  test('explains reporting and blocking, and that content can be removed and accounts closed', () => {
    expect(text()).toMatch(/Report button/);
    expect(text()).toMatch(/block/i);
    expect(text()).toMatch(/remove content or close accounts/i);
  });

  test('covers what you post, swaps between people, and ending an account', () => {
    expect(text()).toMatch(/what you post/i);
    expect(text()).toMatch(/swap/i);
    expect(text()).toMatch(/Delete account/);
  });
});
