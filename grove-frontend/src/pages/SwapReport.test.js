import React, { act } from 'react';
import { createRoot } from 'react-dom/client';

const mockNavigate = jest.fn();
jest.mock('react-router-dom', () => ({
  useNavigate: () => mockNavigate, useParams: () => ({ swapId: 's1' }), Navigate: () => null,
  Link: ({ children, to, ...p }) => <a href={to} {...p}>{children}</a>,
}), { virtual: true });
jest.mock('../contexts/AuthContext', () => ({ useAuth: () => ({ user: { id: 'me', display_name: 'Maya' } }) }));
jest.mock('../lib/api', () => ({
  swapsAPI: { getSwap: jest.fn(), eligibility: jest.fn(), interest: jest.fn(), pass: jest.fn() },
  safetyAPI: { report: jest.fn(), block: jest.fn() },
  getFileUrl: (p) => p,
}));
jest.mock('axios', () => ({ __esModule: true, default: { get: jest.fn() } }));
jest.mock('sonner', () => ({ toast: { success: jest.fn(), error: jest.fn(), info: jest.fn() } }));
jest.mock('../components/PageHeader', () => ({
  PageHeader: ({ title }) => <h1>{title}</h1>,
  HeaderAction: ({ children, icon: _i, pressed: _p, ...p }) => <button type="button" {...p}>{children}</button>,
}));
jest.mock('../components/BackButton', () => () => null);
jest.mock('../components/VerifiedProBadge', () => () => null);
jest.mock('../components/PhotoBand', () => () => null);

import SwapChatPage from './SwapChatPage';
import SwapPage from './SwapPage';
import { swapsAPI, safetyAPI } from '../lib/api';
import axios from 'axios';

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

let container; let root;
const flush = async () => { await act(async () => { await new Promise((r) => setTimeout(r, 0)); }); };
const click = async (node) => { await act(async () => { node.click(); }); await flush(); };
const reportLabels = () => [...container.querySelectorAll('[data-testid="report-button"]')].map((b) => b.getAttribute('aria-label'));

beforeEach(() => {
  jest.clearAllMocks();
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
});
afterEach(async () => { await act(async () => root.unmount()); container.remove(); });

describe('swap chat', () => {
  beforeEach(() => { Element.prototype.scrollIntoView = jest.fn(); }); // the page scrolls to the newest message; jsdom has no scrolling
  const SWAP = { id: 's1', status: 'messaging', user_a: 'me', user_b: 'u2' };
  const SAM = { id: 'u2', username: 'sam', display_name: 'Sam' };
  const MESSAGES = [
    { id: 'm1', sender_id: 'u2', body: 'hello', created_at: '2026-12-01T10:00:00Z' },
    { id: 'm2', sender_id: 'me', body: 'hi back', created_at: '2026-12-01T10:01:00Z' },
  ];
  const mount = async () => {
    swapsAPI.getSwap.mockResolvedValue({ data: { swap: SWAP, other_user: SAM, messages: MESSAGES } });
    await act(async () => { root.render(<SwapChatPage />); });
    await flush();
  };

  test('the other person can be reported from the header, and each of their messages can be reported, but not yours', async () => {
    await mount();
    expect(reportLabels()).toEqual(['Report Sam', 'Report this message by Sam']);
  });

  test('blocking the other person leaves the chat and goes back to your matches', async () => {
    safetyAPI.block.mockResolvedValue({ data: { blocked: true, user_id: 'u2' } });
    await mount();
    await click(container.querySelector('[data-testid="report-button"]'));
    await click(document.querySelector('[data-testid="report-block-start"]'));
    await click(document.querySelector('[data-testid="report-block-yes"]'));
    expect(safetyAPI.block).toHaveBeenCalledWith('u2');
    expect(mockNavigate).toHaveBeenCalledWith('/swaps/matches');
  });
});

describe('swap deck', () => {
  const CARDS = [
    { plant_id: 'pb', owner_id: 'u2', common_name: 'Fern', owner_username: 'sam', photo_url: '' },
    { plant_id: 'pc', owner_id: 'u3', common_name: 'Aloe', owner_username: 'lee', photo_url: '' },
  ];
  const mount = async () => {
    swapsAPI.eligibility.mockResolvedValue({ data: { eligible: true } });
    axios.get.mockResolvedValue({ data: { unlocked: true, cards: CARDS } });
    await act(async () => { root.render(<SwapPage />); });
    await flush();
  };

  test('the owner on the card can be reported', async () => {
    await mount();
    expect(reportLabels()).toEqual(['Report sam']);
  });

  test('blocking the owner takes their plants off the deck and shows the next card', async () => {
    safetyAPI.block.mockResolvedValue({ data: { blocked: true, user_id: 'u2' } });
    await mount();
    expect(container.textContent).toContain('Fern');
    await click(container.querySelector('[data-testid="report-button"]'));
    await click(document.querySelector('[data-testid="report-block-start"]'));
    await click(document.querySelector('[data-testid="report-block-yes"]'));
    expect(safetyAPI.block).toHaveBeenCalledWith('u2');
    expect(container.textContent).not.toContain('Fern');
    expect(container.textContent).toContain('Aloe');
  });
});
