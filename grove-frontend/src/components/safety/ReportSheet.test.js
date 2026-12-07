import React, { act } from 'react';
import { createRoot } from 'react-dom/client';

jest.mock('../../lib/api', () => ({ safetyAPI: { report: jest.fn(), block: jest.fn() } }));

import ReportSheet from './ReportSheet';
import { safetyAPI } from '../../lib/api';

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

let container; let root; let onClose; let onBlocked;
const q = (id) => document.querySelector(`[data-testid="${id}"]`);
const flush = async () => { await act(async () => { await new Promise((r) => setTimeout(r, 0)); }); };
const click = async (node) => { await act(async () => { node.click(); }); await flush(); };
const typeInto = async (node, value) => {
  await act(async () => {
    const set = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, 'value').set;
    set.call(node, value);
    node.dispatchEvent(new Event('input', { bubbles: true }));
  });
};
const mount = async (props = {}) => {
  await act(async () => {
    root.render(<ReportSheet open onClose={onClose} target={{ type: 'post', id: 'post2' }} who="Sam" userId="u2" onBlocked={onBlocked} {...props} />);
  });
};
const reason = (label) => [...document.querySelectorAll('[data-testid="report-sheet"] input[type="radio"]')]
  .find((r) => document.querySelector(`label[for="${r.id}"]`).textContent === label);

beforeEach(() => {
  jest.clearAllMocks();
  onClose = jest.fn(); onBlocked = jest.fn();
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
});
afterEach(async () => { await act(async () => root.unmount()); container.remove(); });

test('names what is being reported and says where it goes', async () => {
  await mount();
  expect(q('report-title').textContent).toBe('Report this post');
  expect(q('report-sheet').textContent).toMatch(/goes to the FloraGrove team/i);
  expect(q('report-sheet').textContent).toMatch(/isn.t told it was you/i);
});

test.each([
  ['comment', 'Report this comment'], ['grove_message', 'Report this message'], ['swap_message', 'Report this message'], ['user', 'Report this person'], ['grove', 'Report this grove'],
])('a %s is called by the right word', async (type, title) => {
  await mount({ target: { type, id: 'x' } });
  expect(q('report-title').textContent).toBe(title);
});

test('offers the six reasons as a group of radio buttons with a label, none chosen', async () => {
  await mount();
  const labels = [...document.querySelectorAll('[data-testid="report-sheet"] input[type="radio"]')]
    .map((r) => document.querySelector(`label[for="${r.id}"]`).textContent);
  expect(labels).toEqual(['Spam or selling', 'Harassment or bullying', 'Inappropriate or harmful', 'Unsafe or dangerous', 'Pretending to be someone', 'Something else']);
  expect(document.querySelectorAll('input[type="radio"]:checked')).toHaveLength(0);
  expect(q('report-sheet').querySelector('fieldset legend').textContent).toBe('What’s wrong?');
});

test('sending with no reason chosen says so at the reasons, moves focus there and sends nothing', async () => {
  await mount();
  await click(q('report-submit'));
  expect(q('report-reason-error').textContent).toBe('Choose a reason.');
  expect(q('report-reason-error').getAttribute('role')).toBe('alert');
  expect(safetyAPI.report).not.toHaveBeenCalled();
  expect(document.activeElement.getAttribute('type')).toBe('radio');
});

test('sends the reason and the optional note, then says thanks, politely announced', async () => {
  safetyAPI.report.mockResolvedValue({ data: { reported: true, already_reported: false, user_id: 'u2' } });
  await mount();
  await click(reason('Harassment or bullying'));
  await typeInto(q('report-details'), 'They keep messaging me.');
  await click(q('report-submit'));
  expect(safetyAPI.report).toHaveBeenCalledWith({ target_type: 'post', target_id: 'post2', reason: 'harassment', details: 'They keep messaging me.' });
  expect(q('report-thanks').textContent).toContain('Thanks. We’ve got your report.');
  expect(q('report-thanks').getAttribute('role')).toBe('status');
});

test('the note is left out when empty, and is limited to 500 characters', async () => {
  safetyAPI.report.mockResolvedValue({ data: { reported: true, user_id: 'u2' } });
  await mount();
  expect(q('report-details').getAttribute('maxlength')).toBe('500');
  await click(reason('Spam or selling'));
  await click(q('report-submit'));
  expect(safetyAPI.report).toHaveBeenCalledWith({ target_type: 'post', target_id: 'post2', reason: 'spam' });
});

test('reporting the same thing again is met with calm, not an error', async () => {
  safetyAPI.report.mockResolvedValue({ data: { reported: true, already_reported: true, user_id: 'u2' } });
  await mount();
  await click(reason('Spam or selling'));
  await click(q('report-submit'));
  expect(q('report-thanks').textContent).toContain('You already reported this. We’ve got it.');
});

test('after reporting, blocking the person is one tap and says what it means', async () => {
  safetyAPI.report.mockResolvedValue({ data: { reported: true, user_id: 'u2' } });
  safetyAPI.block.mockResolvedValue({ data: { blocked: true, user_id: 'u2' } });
  await mount();
  await click(reason('Spam or selling'));
  await click(q('report-submit'));
  expect(q('report-block-after').textContent).toBe('Block Sam');
  await click(q('report-block-after'));
  expect(safetyAPI.block).toHaveBeenCalledWith('u2');
  expect(onBlocked).toHaveBeenCalledWith('u2');
  expect(q('report-blocked').textContent).toContain('Sam is blocked.');
  expect(q('report-blocked').textContent).toMatch(/won.t see each other/i);
  expect(q('report-blocked').textContent).toMatch(/undo this in Profile/i);
});

test('you can block without reporting, after one more question', async () => {
  safetyAPI.block.mockResolvedValue({ data: { blocked: true, user_id: 'u2' } });
  await mount();
  await click(q('report-block-start'));
  expect(q('report-block-confirm').textContent).toMatch(/Block Sam\?/);
  expect(safetyAPI.block).not.toHaveBeenCalled();
  await click(q('report-block-yes'));
  expect(safetyAPI.block).toHaveBeenCalledWith('u2');
  expect(safetyAPI.report).not.toHaveBeenCalled();
  expect(onBlocked).toHaveBeenCalledWith('u2');
});

test('changing your mind about blocking changes nothing', async () => {
  await mount();
  await click(q('report-block-start'));
  await click(q('report-block-no'));
  expect(q('report-block-confirm')).toBeNull();
  expect(safetyAPI.block).not.toHaveBeenCalled();
});

test('a failed send says nothing was sent and can be tried again', async () => {
  safetyAPI.report.mockRejectedValue(new Error('Network Error'));
  await mount();
  await click(reason('Spam or selling'));
  await click(q('report-submit'));
  expect(q('report-error').textContent).toMatch(/couldn.t send your report/i);
  expect(q('report-error').textContent).toMatch(/nothing was sent/i);
  expect(q('report-submit').disabled).toBe(false);
});

test('too many reports shows the server’s own wait message; a thing that is gone says so', async () => {
  safetyAPI.report.mockRejectedValueOnce({ response: { status: 429, data: { detail: { code: 'rate_limited', message: 'Too many tries. Wait a few minutes and try again.' } } } });
  await mount();
  await click(reason('Spam or selling'));
  await click(q('report-submit'));
  expect(q('report-error').textContent).toContain('Too many tries');
  safetyAPI.report.mockRejectedValueOnce({ response: { status: 404, data: { detail: 'Not found' } } });
  await click(q('report-submit'));
  expect(q('report-error').textContent).toBe('That’s no longer there, so there’s nothing to report.');
});

test('a failed block says so and nothing changes', async () => {
  safetyAPI.block.mockRejectedValue(new Error('Network Error'));
  await mount();
  await click(q('report-block-start'));
  await click(q('report-block-yes'));
  expect(q('report-error').textContent).toMatch(/couldn.t block/i);
  expect(onBlocked).not.toHaveBeenCalled();
});

test('while sending, the button cannot be pressed twice', async () => {
  let release;
  safetyAPI.report.mockReturnValue(new Promise((r) => { release = r; }));
  await mount();
  await click(reason('Spam or selling'));
  await click(q('report-submit'));
  expect(q('report-submit').disabled).toBe(true);
  expect(q('report-submit').textContent).toBe('Sending…');
  await act(async () => { release({ data: { reported: true, user_id: 'u2' } }); });
  await flush();
  expect(safetyAPI.report).toHaveBeenCalledTimes(1);
});

test('with no known author there is no block button', async () => {
  safetyAPI.report.mockResolvedValue({ data: { reported: true } });
  await mount({ userId: undefined });
  expect(q('report-block-start')).toBeNull();
  await click(reason('Spam or selling'));
  await click(q('report-submit'));
  expect(q('report-block-after')).toBeNull();
});

test('closing and reopening starts fresh', async () => {
  await mount();
  await click(reason('Spam or selling'));
  await mount({ open: false });
  await mount({ open: true });
  expect(document.querySelectorAll('input[type="radio"]:checked')).toHaveLength(0);
});
