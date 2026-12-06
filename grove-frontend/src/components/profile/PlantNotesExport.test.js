import React, { act } from 'react';
import { createRoot } from 'react-dom/client';

jest.mock('../../lib/api', () => ({ userAPI: { exportData: jest.fn() } }));

import PlantNotesExport from './PlantNotesExport';
import { userAPI } from '../../lib/api';

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const DATA = {
  exported_at: '2026-12-06T10:00:00+00:00',
  account: { username: 'maya', display_name: 'Maya', email: 'maya@x.com', joined: '2026-01-05' },
  plants: [{ name: 'Big Leafy', species: 'Monstera', latin_name: '', room: '', notes: '', added: '2026-02-01', archived: false, care: [] }],
};

let container; let root;
const q = (id) => container.querySelector(`[data-testid="${id}"]`);
const flush = async () => { await act(async () => { await new Promise((r) => setTimeout(r, 0)); }); };
const click = async (node) => { await act(async () => { node.click(); }); await flush(); };

beforeEach(() => {
  jest.clearAllMocks();
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
  Object.assign(navigator, { clipboard: { writeText: jest.fn().mockResolvedValue() } });
});
afterEach(async () => { await act(async () => root.unmount()); container.remove(); });

const mount = async () => { await act(async () => { root.render(<PlantNotesExport />); }); };

test('starts with one button and says what it gives you', async () => {
  await mount();
  expect(q('export-start').textContent).toBe('Get my plant notes');
  expect(container.textContent).toMatch(/plants and care history/i);
  expect(q('export-text')).toBeNull();
});

test('shows the notes as text you can read, copy or save', async () => {
  userAPI.exportData.mockResolvedValue({ data: DATA });
  await mount();
  await click(q('export-start'));
  expect(q('export-text').value).toContain('Big Leafy (Monstera)');
  expect(q('export-text').readOnly).toBe(true);
  expect(q('export-copy')).not.toBeNull();
  expect(q('export-download')).not.toBeNull();
});

test('copying puts the text on the clipboard and says so politely', async () => {
  userAPI.exportData.mockResolvedValue({ data: DATA });
  await mount();
  await click(q('export-start'));
  await click(q('export-copy'));
  expect(navigator.clipboard.writeText).toHaveBeenCalledWith(q('export-text').value);
  expect(q('export-status').textContent).toBe('Copied.');
  expect(q('export-status').getAttribute('role')).toBe('status');
});

test('saving makes a .txt file named for FloraGrove', async () => {
  userAPI.exportData.mockResolvedValue({ data: DATA });
  URL.createObjectURL = jest.fn(() => 'blob:x');
  URL.revokeObjectURL = jest.fn();
  const clicked = [];
  const original = HTMLAnchorElement.prototype.click;
  HTMLAnchorElement.prototype.click = function () { clicked.push(this.download); };
  await mount();
  await click(q('export-start'));
  await click(q('export-download'));
  HTMLAnchorElement.prototype.click = original;
  expect(clicked).toEqual(['floragrove-plant-notes.txt']);
  expect(URL.revokeObjectURL).toHaveBeenCalled();
});

test('a failure says nothing was lost and the button can be pressed again', async () => {
  userAPI.exportData.mockRejectedValue(new Error('Network Error'));
  await mount();
  await click(q('export-start'));
  expect(q('export-error').textContent).toMatch(/couldn.t get your plant notes/i);
  expect(q('export-error').getAttribute('role')).toBe('alert');
  expect(q('export-start').disabled).toBe(false);
});

test('asking too often shows the server’s own wait message', async () => {
  userAPI.exportData.mockRejectedValue({ response: { status: 429, data: { detail: { code: 'rate_limited', message: 'Too many tries. Wait a few minutes and try again.' } } } });
  await mount();
  await click(q('export-start'));
  expect(q('export-error').textContent).toContain('Too many tries');
});

test('while it loads the button is disabled and says so', async () => {
  let release;
  userAPI.exportData.mockReturnValue(new Promise((r) => { release = r; }));
  await mount();
  await click(q('export-start'));
  expect(q('export-start').disabled).toBe(true);
  expect(q('export-start').textContent).toBe('Getting your notes…');
  await act(async () => { release({ data: DATA }); });
  await flush();
  expect(q('export-text')).not.toBeNull();
});
