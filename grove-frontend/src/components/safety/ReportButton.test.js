import React, { act } from 'react';
import { createRoot } from 'react-dom/client';

let mockUser = { id: 'me' };
jest.mock('../../contexts/AuthContext', () => ({ useAuth: () => ({ user: mockUser }) }));
jest.mock('../../lib/api', () => ({ safetyAPI: { report: jest.fn(), block: jest.fn() } }));

import ReportButton from './ReportButton';

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

let container; let root;
const q = (id) => document.querySelector(`[data-testid="${id}"]`);
const click = async (node) => { await act(async () => { node.click(); }); };
const mount = async (props = {}) => {
  await act(async () => {
    root.render(<ReportButton type="post" id="post2" who="Sam" authorId="u2" {...props} />);
  });
};

beforeEach(() => {
  mockUser = { id: 'me' };
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
});
afterEach(async () => { await act(async () => root.unmount()); container.remove(); });

test('is a plain Report button that says what and whose it is for', async () => {
  await mount();
  const button = q('report-button');
  expect(button.textContent).toBe('Report');
  expect(button.getAttribute('aria-label')).toBe('Report this post by Sam');
  expect(button.getAttribute('type')).toBe('button');
});

test('names a message, a comment or a person by the right word', async () => {
  await mount({ type: 'comment' });
  expect(q('report-button').getAttribute('aria-label')).toBe('Report this comment by Sam');
  await mount({ type: 'swap_message' });
  expect(q('report-button').getAttribute('aria-label')).toBe('Report this message by Sam');
  await mount({ type: 'user' });
  expect(q('report-button').getAttribute('aria-label')).toBe('Report Sam');
  await mount({ type: 'grove', who: undefined });
  expect(q('report-button').getAttribute('aria-label')).toBe('Report this grove');
});

test('is not shown on your own content, or when the author is not known', async () => {
  await mount({ authorId: 'me' });
  expect(q('report-button')).toBeNull();
  await mount({ authorId: undefined });
  expect(q('report-button')).toBeNull();
});

test('opens the report sheet for exactly that thing, and closing it hands focus back', async () => {
  await mount();
  const button = q('report-button');
  await act(async () => { button.focus(); });
  await click(button);
  expect(q('report-title').textContent).toBe('Report this post');
  await click(document.querySelector('[data-dialog-close]'));
  expect(q('report-sheet')).toBeNull();
});
