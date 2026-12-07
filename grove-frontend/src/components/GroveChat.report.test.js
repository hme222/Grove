import React, { act } from 'react';
import { createRoot } from 'react-dom/client';

jest.mock('../contexts/AuthContext', () => ({ useAuth: () => ({ user: { id: 'me' } }) }));
jest.mock('../lib/api', () => ({
  groveChatAPI: {}, uploadAPI: {}, getFileUrl: (p) => p,
  safetyAPI: { report: jest.fn(), block: jest.fn() },
}));
jest.mock('sonner', () => ({ toast: { success: jest.fn(), error: jest.fn() } }));

import { ChatMessage } from './GroveChat';
import { safetyAPI } from '../lib/api';

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

let container; let root;
const flush = async () => { await act(async () => { await new Promise((r) => setTimeout(r, 0)); }); };
const click = async (node) => { await act(async () => { node.click(); }); await flush(); };
const SAM = { id: 'm1', user_id: 'u2', author_username: 'sam', author_display_name: 'Sam', body: 'hello', created_at: '2026-12-01T10:00:00Z' };
const mount = async (msg, props = {}) => {
  await act(async () => {
    root.render(<ChatMessage msg={msg} isOwn={false} canDeleteAny={false} editing={false} editBody="" setEditBody={() => {}}
      onEditBegin={() => {}} onEditCancel={() => {}} onEditSave={() => {}} onDelete={() => {}} onBlocked={() => {}} {...props} />);
  });
};

beforeEach(() => {
  jest.clearAllMocks();
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
});
afterEach(async () => { await act(async () => root.unmount()); container.remove(); });

test('someone else’s message has a Report button that says whose message it is', async () => {
  await mount(SAM);
  expect(container.querySelector('[data-testid="report-button"]').getAttribute('aria-label')).toBe('Report this message by Sam');
});

test('your own message has none, and neither does a removed message', async () => {
  await mount({ ...SAM, user_id: 'me' }, { isOwn: true });
  expect(container.querySelector('[data-testid="report-button"]')).toBeNull();
  await mount({ ...SAM, is_deleted: true });
  expect(container.querySelector('[data-testid="report-button"]')).toBeNull();
});

test('reporting it sends that message, and blocking the author tells the chat to drop their messages', async () => {
  const onBlocked = jest.fn();
  safetyAPI.block.mockResolvedValue({ data: { blocked: true, user_id: 'u2' } });
  await mount(SAM, { onBlocked });
  await click(container.querySelector('[data-testid="report-button"]'));
  await click(document.querySelector('[data-testid="report-block-start"]'));
  await click(document.querySelector('[data-testid="report-block-yes"]'));
  expect(safetyAPI.block).toHaveBeenCalledWith('u2');
  expect(onBlocked).toHaveBeenCalledWith('u2');
});
