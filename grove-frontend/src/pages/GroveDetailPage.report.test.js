import React, { act } from 'react';
import { createRoot } from 'react-dom/client';

const mockNavigate = jest.fn();
jest.mock('react-router-dom', () => ({
  useNavigate: () => mockNavigate, useParams: () => ({ groveId: 'g1' }), Navigate: () => null,
  Link: ({ children, to, ...p }) => <a href={to} {...p}>{children}</a>,
}), { virtual: true });
jest.mock('../contexts/AuthContext', () => ({ useAuth: () => ({ user: { id: 'me', username: 'maya' } }) }));
jest.mock('../lib/api', () => ({
  groveAPI: { getOne: jest.fn(), getMembers: jest.fn(), getFeed: jest.fn(), join: jest.fn(), leave: jest.fn() },
  feedAPI: { addKudos: jest.fn(), removeKudos: jest.fn(), createPost: jest.fn() },
  safetyAPI: { report: jest.fn(), block: jest.fn() },
  getFileUrl: (p) => p,
}));
jest.mock('sonner', () => ({ toast: { success: jest.fn(), error: jest.fn() } }));
jest.mock('../components/BackButton', () => () => null);
jest.mock('../components/VerifiedProBadge', () => () => null);
jest.mock('../components/GroveChat', () => () => null);

import GroveDetailPage from './GroveDetailPage';
import { groveAPI, safetyAPI } from '../lib/api';

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

let container; let root;
const flush = async () => { await act(async () => { await new Promise((r) => setTimeout(r, 0)); }); };
const click = async (node) => { await act(async () => { node.click(); }); await flush(); };
const labels = () => [...container.querySelectorAll('[data-testid="report-button"]')].map((b) => b.getAttribute('aria-label'));

const GROVE = { id: 'g1', name: 'Ferns', member_count: 3, is_member: true, user_role: 'member', created_by: 'u1' };
const MEMBERS = [
  { user_id: 'me', username: 'maya', display_name: 'Maya', role: 'member' },
  { user_id: 'u1', username: 'ana', display_name: 'Ana', role: 'admin' },
  { user_id: 'u2', username: 'sam', display_name: 'Sam', role: 'member' },
];
const POSTS = [
  { id: 'p-sam', user_id: 'u2', username: 'sam', display_name: 'Sam', caption: 'From Sam', created_at: new Date().toISOString() },
  { id: 'p-me', user_id: 'me', username: 'maya', display_name: 'Maya', caption: 'From me', created_at: new Date().toISOString() },
];

beforeEach(async () => {
  jest.clearAllMocks();
  groveAPI.getOne.mockResolvedValue({ data: GROVE });
  groveAPI.getMembers.mockResolvedValue({ data: MEMBERS });
  groveAPI.getFeed.mockResolvedValue({ data: { posts: POSTS } });
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
  await act(async () => { root.render(<GroveDetailPage />); });
  await flush();
});
afterEach(async () => { await act(async () => root.unmount()); container.remove(); });

test('the grove itself can be reported, from its header', async () => {
  expect(labels()).toContain('Report this grove');
});

test('your own grove has no Report button', async () => {
  await act(async () => root.unmount());
  groveAPI.getOne.mockResolvedValue({ data: { ...GROVE, created_by: 'me' } });
  root = createRoot(container);
  await act(async () => { root.render(<GroveDetailPage />); });
  await flush();
  expect(labels()).not.toContain('Report this grove');
});

test('posts in the grove can be reported unless they are yours', async () => {
  expect(labels()).toContain('Report this post by Sam');
  expect(labels()).not.toContain('Report this post by Maya');
});

test('each other member can be reported or blocked from the member list, and you cannot report yourself', async () => {
  const tab = [...container.querySelectorAll('[role="tab"]')].find((t) => /Members/.test(t.textContent));
  await act(async () => { tab.dispatchEvent(new MouseEvent('mousedown', { bubbles: true, button: 0, ctrlKey: false })); }); // Radix tabs switch on mouse-down
  await flush();
  const rows = [...container.querySelectorAll('[data-testid="grove-member-row"]')];
  expect(rows).toHaveLength(3);
  const names = rows.map((r) => [r.textContent.includes('Maya'), !!r.querySelector('[data-testid="report-button"]')]);
  expect(names).toEqual([[true, false], [false, true], [false, true]]);
  expect(rows[2].querySelector('[data-testid="report-button"]').getAttribute('aria-label')).toBe('Report Sam');
});

test('blocking a member takes them and their posts off the page', async () => {
  safetyAPI.block.mockResolvedValue({ data: { blocked: true, user_id: 'u2' } });
  await click(container.querySelector('[aria-label="Report this post by Sam"]'));
  await click(document.querySelector('[data-testid="report-block-start"]'));
  await click(document.querySelector('[data-testid="report-block-yes"]'));
  expect(safetyAPI.block).toHaveBeenCalledWith('u2');
  expect(container.textContent).not.toContain('From Sam');
  expect(container.textContent).toContain('From me');
});
