import React, { act } from 'react';
import { createRoot } from 'react-dom/client';

jest.mock('../../lib/api', () => ({ safetyAPI: { blocks: jest.fn(), unblock: jest.fn() } }));

import BlockedPeopleBody from './BlockedPeopleBody';
import { safetyAPI } from '../../lib/api';

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

let container; let root;
const q = (id) => container.querySelector(`[data-testid="${id}"]`);
const flush = async () => { await act(async () => { await new Promise((r) => setTimeout(r, 0)); }); };
const click = async (node) => { await act(async () => { node.click(); }); await flush(); };
const mount = async () => { await act(async () => { root.render(<BlockedPeopleBody />); }); await flush(); };

beforeEach(() => {
  jest.clearAllMocks();
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
});
afterEach(async () => { await act(async () => root.unmount()); container.remove(); });

test('says what blocking does, and that nobody is blocked when nobody is', async () => {
  safetyAPI.blocks.mockResolvedValue({ data: { blocked: [] } });
  await mount();
  expect(container.textContent).toMatch(/won.t see each other.s posts, messages or swaps/i);
  expect(q('blocked-empty').textContent).toBe('You haven’t blocked anyone.');
});

test('lists blocked people by name, each with an Unblock button that names them', async () => {
  safetyAPI.blocks.mockResolvedValue({ data: { blocked: [{ user_id: 'u2', username: 'sam', display_name: 'Sam', blocked_at: '2026-12-01' }, { user_id: 'u3', username: 'lee', display_name: '' }] } });
  await mount();
  const rows = container.querySelectorAll('[data-testid="blocked-row"]');
  expect([...rows].map((r) => r.querySelector('[data-testid="blocked-name"]').textContent)).toEqual(['Sam', 'lee']);
  expect(rows[0].querySelector('button').getAttribute('aria-label')).toBe('Unblock Sam');
});

test('unblocking removes the person from the list and says so politely', async () => {
  safetyAPI.blocks.mockResolvedValue({ data: { blocked: [{ user_id: 'u2', username: 'sam', display_name: 'Sam' }] } });
  safetyAPI.unblock.mockResolvedValue({ data: { blocked: false } });
  await mount();
  await click(container.querySelector('[data-testid="blocked-row"] button'));
  expect(safetyAPI.unblock).toHaveBeenCalledWith('u2');
  expect(container.querySelectorAll('[data-testid="blocked-row"]')).toHaveLength(0);
  expect(q('blocked-status').textContent).toBe('Sam is unblocked.');
  expect(q('blocked-status').getAttribute('role')).toBe('status');
});

test('a failed unblock keeps the person listed and says nothing changed', async () => {
  safetyAPI.blocks.mockResolvedValue({ data: { blocked: [{ user_id: 'u2', username: 'sam', display_name: 'Sam' }] } });
  safetyAPI.unblock.mockRejectedValue(new Error('Network Error'));
  await mount();
  await click(container.querySelector('[data-testid="blocked-row"] button'));
  expect(container.querySelectorAll('[data-testid="blocked-row"]')).toHaveLength(1);
  expect(q('blocked-error').textContent).toMatch(/couldn.t unblock Sam/i);
  expect(q('blocked-error').getAttribute('role')).toBe('alert');
});

test('if the list cannot load it says so and offers another try', async () => {
  safetyAPI.blocks.mockRejectedValueOnce(new Error('Network Error'));
  await mount();
  expect(q('blocked-error').textContent).toMatch(/couldn.t load your blocked list/i);
  safetyAPI.blocks.mockResolvedValue({ data: { blocked: [] } });
  await click(q('blocked-retry'));
  expect(q('blocked-empty')).not.toBeNull();
});

test('shows a loading note while it fetches', async () => {
  let release;
  safetyAPI.blocks.mockReturnValue(new Promise((r) => { release = r; }));
  await act(async () => { root.render(<BlockedPeopleBody />); });
  expect(q('blocked-loading').textContent).toBe('Loading…');
  await act(async () => { release({ data: { blocked: [] } }); });
  await flush();
  expect(q('blocked-loading')).toBeNull();
});
