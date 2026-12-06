import React, { act } from 'react';
import { createRoot } from 'react-dom/client';

let mockUser;
const mockLogout = jest.fn();
jest.mock('../../contexts/AuthContext', () => ({ useAuth: () => ({ user: mockUser, logout: mockLogout }) }));
jest.mock('../../lib/api', () => ({ authAPI: { deleteAccount: jest.fn(), config: jest.fn() }, userAPI: { exportData: jest.fn() } }));
jest.mock('react-router-dom', () => ({ useNavigate: () => jest.fn() }), { virtual: true });
jest.mock('../../lib/sso', () => ({ getProviderToken: jest.fn(), CANCELLED: 'cancelled' }));
jest.mock('sonner', () => ({ toast: { success: jest.fn(), error: jest.fn() } }));

import DeleteAccountSheetBody from './DeleteAccountSheetBody';
import { authAPI } from '../../lib/api';
import { getProviderToken } from '../../lib/sso';
import { toast } from 'sonner';

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

let container; let root;
const el = (id) => document.querySelector(`[data-testid="${id}"]`);
const flush = async () => { await act(async () => { await new Promise((r) => setTimeout(r, 0)); }); };
const click = async (node) => { await act(async () => { node.click(); }); await flush(); };
const type = async (node, value) => {
  await act(async () => {
    const set = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
    set.call(node, value);
    node.dispatchEvent(new Event('input', { bubbles: true }));
  });
};
const mount = async () => { await act(async () => { root.render(<DeleteAccountSheetBody />); }); await flush(); };

beforeEach(() => {
  jest.clearAllMocks();
  mockUser = { id: 'u1', email: 'maya@x.com', sign_in_providers: [] };
  authAPI.config.mockResolvedValue({ data: { sso: { google: { enabled: true, client_id: 'g' }, apple: { enabled: true, client_id: 'a', redirect_uri: 'r' } } } });
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
});
afterEach(async () => {
  await act(async () => root.unmount());
  container.remove();
});

test('offers the gentler choices first: turn off reminders, or take your plant notes, before any delete control', async () => {
  await mount();
  const reminders = container.querySelector('a[href="/settings/notifications"]');
  expect(reminders.textContent).toBe('Turn off reminders instead');
  const exportButton = el('export-start');
  const password = el('delete-password');
  const before = (a, b) => !!(a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING);
  expect(before(reminders, password)).toBe(true);
  expect(before(exportButton, password)).toBe(true);
  expect(container.textContent).toMatch(/Before you go/);
  expect(container.textContent).toMatch(/Just need a break\?/);
});

test('says plainly what goes and that it cannot be undone', async () => {
  await mount();
  const text = container.textContent;
  expect(text).toMatch(/can.t be undone/i);
  expect(text).toMatch(/plants/i);
  expect(text).toMatch(/photos/i);
});

test('an empty password is caught before anything is asked or sent, and focus goes to the field', async () => {
  await mount();
  await click(el('delete-account-submit'));
  expect(container.querySelector('#delete-password-error').textContent).toMatch(/enter your password/i);
  expect(el('delete-account-confirm')).toBeNull();
  expect(authAPI.deleteAccount).not.toHaveBeenCalled();
  expect(document.activeElement).toBe(el('delete-password'));
});

test('with the password typed, one more question is asked, and keeping the account sends nothing', async () => {
  await mount();
  await type(el('delete-password'), 'moss-fern-71');
  await click(el('delete-account-submit'));
  expect(el('delete-account-confirm')).not.toBeNull();
  await click(el('delete-account-confirm-cancel'));
  expect(authAPI.deleteAccount).not.toHaveBeenCalled();
  expect(mockLogout).not.toHaveBeenCalled();
});

test('confirming deletes the account, signs out here and says so', async () => {
  authAPI.deleteAccount.mockResolvedValue({ data: { deleted: true } });
  await mount();
  await type(el('delete-password'), 'moss-fern-71');
  await click(el('delete-account-submit'));
  await click(el('delete-account-confirm-confirm'));
  expect(authAPI.deleteAccount).toHaveBeenCalledWith({ current_password: 'moss-fern-71' });
  expect(mockLogout).toHaveBeenCalledTimes(1);
  expect(toast.success).toHaveBeenCalledWith('Your account is deleted. See you next season. When you’re back, start with one plant.');
});

test('a wrong password shows the reason at the field, keeps the account and puts focus back', async () => {
  authAPI.deleteAccount.mockRejectedValue({ response: { status: 403, data: { detail: 'We couldn’t confirm it’s you. Check your password and try again.' } } });
  await mount();
  await type(el('delete-password'), 'nope-nope-nope');
  await click(el('delete-account-submit'));
  await click(el('delete-account-confirm-confirm'));
  expect(container.querySelector('#delete-password-error').textContent).toMatch(/couldn.t confirm/i);
  expect(mockLogout).not.toHaveBeenCalled();
  expect(document.activeElement).toBe(el('delete-password'));
});

test('a dropped connection says nothing was deleted and offers another try', async () => {
  authAPI.deleteAccount.mockRejectedValue(new Error('Network Error'));
  await mount();
  await type(el('delete-password'), 'moss-fern-71');
  await click(el('delete-account-submit'));
  await click(el('delete-account-confirm-confirm'));
  const alert = el('delete-account-form-error');
  expect(alert.textContent).toMatch(/nothing was deleted/i);
  expect(mockLogout).not.toHaveBeenCalled();
});

test('too many wrong tries shows the server’s own wait message', async () => {
  authAPI.deleteAccount.mockRejectedValue({ response: { status: 429, data: { detail: { code: 'rate_limited', message: 'Too many tries. Wait a few minutes and try again.' } } } });
  await mount();
  await type(el('delete-password'), 'moss-fern-71');
  await click(el('delete-account-submit'));
  await click(el('delete-account-confirm-confirm'));
  expect(el('delete-account-form-error').textContent).toContain('Too many tries');
});

test('an account made with Google offers a Google confirmation, and sends the fresh sign-in', async () => {
  mockUser = { id: 'u1', email: 'maya@gmail.com', sign_in_providers: ['google'] };
  getProviderToken.mockResolvedValue({ idToken: 'fresh-token' });
  authAPI.deleteAccount.mockResolvedValue({ data: { deleted: true } });
  await mount();
  expect(el('delete-with-apple')).toBeNull();
  await click(el('delete-with-google'));
  expect(authAPI.deleteAccount).not.toHaveBeenCalled(); // asked first, then the provider
  await click(el('delete-account-confirm-confirm'));
  expect(getProviderToken).toHaveBeenCalledWith('google', expect.objectContaining({ client_id: 'g' }));
  expect(authAPI.deleteAccount).toHaveBeenCalledWith({ provider: 'google', id_token: 'fresh-token' });
  expect(mockLogout).toHaveBeenCalledTimes(1);
});

test('closing the provider prompt is not an error and deletes nothing', async () => {
  mockUser = { id: 'u1', email: 'maya@gmail.com', sign_in_providers: ['google'] };
  getProviderToken.mockRejectedValue(new Error('cancelled'));
  await mount();
  await click(el('delete-with-google'));
  await click(el('delete-account-confirm-confirm'));
  expect(authAPI.deleteAccount).not.toHaveBeenCalled();
  expect(el('delete-account-form-error')).toBeNull();
});

test('while it works the buttons cannot be pressed twice', async () => {
  let release;
  authAPI.deleteAccount.mockReturnValue(new Promise((r) => { release = r; }));
  await mount();
  await type(el('delete-password'), 'moss-fern-71');
  await click(el('delete-account-submit'));
  await click(el('delete-account-confirm-confirm'));
  expect(el('delete-account-submit').disabled).toBe(true);
  expect(el('delete-account-submit').textContent).toMatch(/deleting/i);
  await act(async () => { release({ data: { deleted: true } }); });
  await flush();
  expect(authAPI.deleteAccount).toHaveBeenCalledTimes(1);
});
