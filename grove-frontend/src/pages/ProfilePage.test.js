import React, { act } from 'react';
import { createRoot } from 'react-dom/client';

const mockNavigate = jest.fn();
jest.mock('react-router-dom', () => ({
  useNavigate: () => mockNavigate,
  useLocation: () => ({ pathname: '/profile' }),
}), { virtual: true });

// A tiny live store so updateUser re-renders the page the way the real AuthContext does.
let mockUser;
const mockListeners = new Set();
const mockApplyPatch = (patch) => {
  mockUser = { ...mockUser, ...patch };
  mockListeners.forEach((l) => l());
};
const mockUpdateUser = jest.fn();
const mockLogout = jest.fn();
jest.mock('../contexts/AuthContext', () => {
  const R = require('react');
  const subscribe = (l) => { mockListeners.add(l); return () => mockListeners.delete(l); };
  return {
    useAuth: () => {
      const user = R.useSyncExternalStore(subscribe, () => mockUser);
      return { user, updateUser: mockUpdateUser, logout: mockLogout, refreshUser: jest.fn() };
    },
  };
});
jest.mock('../contexts/TooltipContext', () => ({
  useTooltips: () => ({ tooltipsActive: false, daysRemaining: 0, resetAll: jest.fn() }),
}));
jest.mock('../lib/api', () => ({
  userAPI: { updateMe: jest.fn(), getBadges: jest.fn(), replayTutorial: jest.fn(), generatePersonality: jest.fn() },
  notificationAPI: { getPreferences: jest.fn() },
  statsAPI: { getStats: jest.fn() },
  badgeAPI: { getAll: jest.fn(), getMine: jest.fn(), setFeatured: jest.fn() },
  careAPI: { getDueToday: jest.fn() },
  nookAPI: { settings: jest.fn() },
  safetyAPI: { blocks: jest.fn(), unblock: jest.fn() },
}));
let mockCommunity = false;
jest.mock('../lib/features', () => ({ ZIP_ZONE_ENABLED: false, get COMMUNITY_ENABLED() { return mockCommunity; } }));
jest.mock('sonner', () => ({ toast: { success: jest.fn(), error: jest.fn() } }));
jest.mock('../components/NotificationBell', () => () => null);
jest.mock('../nook/PipPanel', () => ({ __esModule: true, default: () => <span data-testid="pip-sprite" /> }));
jest.mock('../nook/usePipForm', () => ({ usePipForm: () => 'seed' }));

import ProfilePage from './ProfilePage';
import PipPeek from '../components/help/PipPeek';
import { HelpSheetContext } from '../components/help/helpSheetContext';
import { userAPI, notificationAPI, statsAPI, badgeAPI, careAPI, safetyAPI } from '../lib/api';
import { resetPipNudges } from '../lib/pipNudges';
import { GROVE_BRAND } from '../constants/brand';

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const TILES = ['lessons', 'tutorials', 'care-style', 'home', 'pip', 'notifications'];
let container; let root;
const el = (id) => document.querySelector(`[data-testid="${id}"]`);
const tick = (ms = 0) => new Promise((r) => setTimeout(r, ms));
const mount = async (withPeek = false) => {
  await act(async () => {
    root.render(
      <HelpSheetContext.Provider value={{ open: jest.fn() }}>
        <ProfilePage />
        {withPeek && <PipPeek />}
      </HelpSheetContext.Provider>,
    );
  });
  await act(async () => {});
};
const openTile = async (id) => {
  await act(async () => { el(`profile-tile-${id}`).focus(); el(`profile-tile-${id}`).click(); });
  await act(async () => {});
};
const pressEscape = async (sheetId) => {
  await act(async () => { el(sheetId).dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })); });
  await act(async () => { await tick(); });
};

beforeEach(() => {
  jest.clearAllMocks();
  // CRA resets mock implementations between tests, so the live store is wired up here.
  mockUpdateUser.mockImplementation(mockApplyPatch);
  localStorage.clear();
  resetPipNudges();
  mockUser = { id: 'u1', username: 'fern', tier: 'free', has_pets: null, hemisphere: 'north', pip_introduced: true };
  notificationAPI.getPreferences.mockResolvedValue({ data: { push_care_due: true } });
  userAPI.updateMe.mockResolvedValue({ data: {} });
  careAPI.getDueToday.mockResolvedValue({ data: [] });
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
});
afterEach(async () => {
  await act(async () => root.unmount());
  container.remove();
  await act(async () => { await tick(); });
});

test('shows exactly six tiles, each a button with a label, a state line and a hidden icon', async () => {
  await mount();
  const tiles = container.querySelectorAll('[data-testid^="profile-tile-"]');
  const buttons = Array.from(tiles).filter((n) => n.tagName === 'BUTTON');
  expect(buttons.map((b) => b.getAttribute('data-testid'))).toEqual(TILES.map((t) => `profile-tile-${t}`));
  buttons.forEach((b) => {
    const id = b.getAttribute('data-testid');
    const label = el(`${id}-label`);
    const state = el(`${id}-state`);
    expect(label.textContent.trim()).not.toBe('');
    expect(state.textContent.trim()).not.toBe('');
    expect(b.contains(label)).toBe(true);
    expect(b.contains(state)).toBe(true);
    expect(state.className).not.toContain('truncate');
    b.querySelectorAll('svg').forEach((svg) => expect(svg.getAttribute('aria-hidden')).toBe('true'));
  });
  expect(el('profile-tile-home-state').textContent).toBe('Pets not set · Northern');
  expect(el('profile-tile-pip-state').textContent).toBe('On · peeks in');
  expect(el('profile-tile-notifications-state').textContent).toBe('Daily care check on');
  expect(el('profile-tile-care-style-label').textContent).toBe('Care style');
});

test('the notifications state line falls back when the preferences fail to load', async () => {
  notificationAPI.getPreferences.mockRejectedValue(new Error('offline'));
  await mount();
  expect(el('profile-tile-notifications-state').textContent).toBe('Reminders and quiet hours');
  expect(el('profile-tile-lessons')).not.toBeNull();
});

test('Care style opens its sheet, and Escape puts focus back on the tile', async () => {
  await mount();
  await openTile('care-style');
  expect(el('care-style-sheet')).not.toBeNull();
  expect(el('care-style-sheet-title').textContent).toBe('Care style');
  await pressEscape('care-style-sheet');
  expect(el('care-style-sheet')).toBeNull();
  expect(document.activeElement).toBe(el('profile-tile-care-style'));
});

test.each([
  ['tutorials', 'tutorials-sheet', 'Tutorials'],
  ['home', 'home-sheet', 'Your home'],
  ['pip', 'pip-sheet', 'Pip'],
])('the %s tile opens %s titled %s', async (tile, sheet, title) => {
  await mount();
  await openTile(tile);
  expect(el(`${sheet}-title`).textContent).toBe(title);
  await pressEscape(sheet);
  expect(el(sheet)).toBeNull();
});

test('Lessons and Notifications go to their pages', async () => {
  await mount();
  await act(async () => { el('profile-tile-lessons').click(); });
  expect(mockNavigate).toHaveBeenCalledWith('/lessons');
  await act(async () => { el('profile-tile-notifications').click(); });
  expect(mockNavigate).toHaveBeenCalledWith('/settings/notifications');
});

test('the retired cards are gone', async () => {
  mockUser = { ...mockUser, tier: 'florist_pro', is_admin: true };
  await mount();
  ['profile-stats-card', 'generate-personality-button', 'profile-badges', 'profile-bouquets-link',
    'profile-challenges-link', 'profile-verification', 'profile-inbox-button'].forEach((id) => {
    expect(el(id)).toBeNull();
  });
  expect(container.textContent.toLowerCase()).not.toMatch(/\btier\b/);
});

test('the hub fetches no stats or badges', async () => {
  await mount();
  expect(statsAPI.getStats).not.toHaveBeenCalled();
  expect(userAPI.getBadges).not.toHaveBeenCalled();
  Object.values(badgeAPI).forEach((fn) => expect(fn).not.toHaveBeenCalled());
});

test('Help goes to /help and About opens the mission sheet', async () => {
  await mount();
  await act(async () => { el('profile-help-button').click(); });
  expect(mockNavigate).toHaveBeenCalledWith('/help');
  await act(async () => { el('profile-about-tile').focus(); el('profile-about-tile').click(); });
  await act(async () => {});
  expect(el('about-sheet-title').textContent).toBe('About FloraGrove');
  expect(el('about-sheet-body').textContent).toContain(GROVE_BRAND.mission);
  await pressEscape('about-sheet');
  expect(document.activeElement).toBe(el('profile-about-tile'));
});

test('Delete account sits below Sign out, opens its own sheet and gives focus back on close', async () => {
  await mount();
  const logout = el('profile-logout-button');
  const del = el('profile-delete-account-button');
  expect(del.textContent).toContain('Delete account');
  expect(logout.compareDocumentPosition(del) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  await act(async () => { del.focus(); del.click(); });
  await act(async () => {});
  expect(el('delete-account-sheet-title').textContent).toBe('Delete account');
  expect(el('delete-password')).not.toBeNull();
  expect(mockLogout).not.toHaveBeenCalled();
  await pressEscape('delete-account-sheet');
  expect(document.activeElement).toBe(del);
});

test('Blocked people is offered only where community features are on, and opens its own sheet', async () => {
  await mount();
  expect(el('profile-blocked-button')).toBeNull();
  await act(async () => root.unmount());
  mockCommunity = true;
  root = createRoot(container);
  try {
    safetyAPI.blocks.mockResolvedValue({ data: { blocked: [] } });
    await mount();
    const row = el('profile-blocked-button');
    expect(row.textContent).toContain('Blocked people');
    await act(async () => { row.focus(); row.click(); });
    await act(async () => {});
    expect(el('blocked-sheet-title').textContent).toBe('Blocked people');
    await pressEscape('blocked-sheet');
    expect(document.activeElement).toBe(row);
  } finally {
    mockCommunity = false;
  }
});

test('admin rows show only for admins, below Sign out', async () => {
  await mount();
  expect(el('profile-replay-onboarding-button')).toBeNull();
  expect(el('profile-admin-button')).toBeNull();
  await act(async () => root.unmount());
  root = createRoot(container);
  mockUser = { ...mockUser, is_admin: true };
  await mount();
  const logout = el('profile-logout-button');
  ['profile-replay-onboarding-button', 'profile-admin-button'].forEach((id) => {
    expect(el(id)).not.toBeNull();
    expect(logout.compareDocumentPosition(el(id)) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });
  await act(async () => { el('profile-replay-onboarding-button').click(); });
  expect(mockNavigate).toHaveBeenCalledWith('/first-run');
});

// The florist dashboard is held back from v1 (lib/features FLORIST_ENABLED is off), so no tier sees its row.
test.each([['free'], ['pro'], ['florist_pro']])('no Florist Pro row while florist pages are held back (tier %s)', async (tier) => {
  mockUser = { ...mockUser, tier };
  await mount();
  expect(el('profile-florist-button')).toBeNull();
});

test('Sign out calls logout', async () => {
  await mount();
  await act(async () => { el('profile-logout-button').click(); });
  expect(mockLogout).toHaveBeenCalled();
});

test('a failed save in a sheet leaves the tile showing the old value once the sheet closes', async () => {
  userAPI.updateMe.mockRejectedValue(new Error('offline'));
  await mount();
  await openTile('home');
  await act(async () => { el('profile-pets-yes').click(); });
  await act(async () => {});
  expect(el('pets-error')).not.toBeNull();
  await pressEscape('home-sheet');
  expect(el('profile-tile-home-state').textContent).toBe('Pets not set · Northern');
});

test('a successful save shows on the tile once the sheet closes', async () => {
  await mount();
  await openTile('home');
  await act(async () => { el('profile-pets-no').click(); });
  await pressEscape('home-sheet');
  expect(el('profile-tile-home-state').textContent).toBe('No pets · Northern');
});

test('Pip does not peek in while a sheet is open', async () => {
  const overdue = { id: 'a', nickname: 'Monty', next_water_due: new Date(Date.now() - 3 * 86400000 - 5000).toISOString() };
  careAPI.getDueToday.mockResolvedValue({ data: [overdue] });
  await mount(true);
  expect(el('pip-peek')).not.toBeNull();
  await openTile('care-style');
  expect(el('care-style-sheet')).not.toBeNull();
  expect(el('pip-peek')).toBeNull();
});

const typeName = async (value) => {
  const input = el('edit-name-input');
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(input, value);
    input.dispatchEvent(new Event('input', { bubbles: true }));
  });
};
const openName = async () => {
  await act(async () => { el('profile-edit-name').focus(); el('profile-edit-name').click(); });
  await act(async () => {});
};
const saveName = async () => {
  await act(async () => { el('edit-name-save').click(); });
  await act(async () => { await tick(); });
};

test('someone with no name is offered Add your name; saving it shows it and returns focus', async () => {
  mockUser = { ...mockUser, display_name: '' };
  await mount();
  expect(el('profile-name').textContent).toBe('@fern');
  expect(el('profile-edit-name').textContent).toBe('Add your name');
  await openName();
  expect(document.querySelector('label[for="edit-name-input"]').textContent).toBe('What should we call you?');
  await typeName('  Hillary ');
  await saveName();
  expect(userAPI.updateMe).toHaveBeenCalledWith({ display_name: 'Hillary' });
  expect(el('name-sheet')).toBeNull();
  expect(el('profile-name').textContent).toBe('Hillary');
  expect(el('profile-edit-name').textContent).toBe('Edit name');
  expect(document.activeElement).toBe(el('profile-edit-name'));
});

test('a name that fails to save keeps the sheet and the typing, and says why', async () => {
  mockUser = { ...mockUser, display_name: 'Fern' };
  userAPI.updateMe.mockRejectedValue(new Error('offline'));
  await mount();
  await openName();
  expect(el('edit-name-input').value).toBe('Fern');
  await typeName('Hillary');
  await saveName();
  expect(el('edit-name-input').value).toBe('Hillary');
  expect(el('edit-name-error').getAttribute('role')).toBe('alert');
  expect(el('edit-name-error').textContent).toContain('Check your connection');
  expect(el('edit-name-input').getAttribute('aria-describedby')).toContain('edit-name-error');
  expect(el('profile-name').textContent).toBe('Fern');
});
