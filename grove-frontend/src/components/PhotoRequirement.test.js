import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import PhotoRequirement from './PhotoRequirement';
import { plantAPI } from '../lib/api';

jest.mock('../lib/api', () => ({
  plantAPI: { upload: jest.fn(), validatePhoto: jest.fn() },
  getFileUrl: (p) => `/files/${p}`,
}));
jest.mock('sonner', () => ({ toast: { error: jest.fn() } }));

global.IS_REACT_ACT_ENVIRONMENT = true;

let el;
let root;
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
const q = (id) => el.querySelector(`[data-testid="${id}"]`);

async function mount() {
  el = document.createElement('div');
  document.body.appendChild(el);
  root = createRoot(el);
  await act(async () => { root.render(<PhotoRequirement plantName="Fern" onPhotoReady={jest.fn()} />); });
}

async function pick(selector) {
  const input = el.querySelector(selector);
  const file = new File([new Uint8Array([1, 2, 3])], 'p.png', { type: 'image/png' });
  Object.defineProperty(input, 'files', { value: [file], configurable: true });
  await act(async () => { input.dispatchEvent(new Event('change', { bubbles: true })); });
  await flush();
  await flush();
}

beforeEach(() => {
  window.localStorage.clear();
  jest.clearAllMocks();
  plantAPI.upload.mockResolvedValue({ data: { path: 'grove-app/uploads/u1/p.png' } });
});
afterEach(() => { act(() => root.unmount()); el.remove(); });

test('a photo the check rejects shows the feedback with try again and use anyway', async () => {
  plantAPI.validatePhoto.mockResolvedValue({ data: { checked: true, accepted: false, feedback: 'A bit dark.' } });
  await mount();
  await pick('input[capture]');
  expect(q('photo-validation-feedback').textContent).toContain('A bit dark.');
  expect(q('photo-use-anyway')).not.toBeNull();
  expect(q('photo-check-unavailable')).toBeNull();
});

test('when the check could not run, the person is told, gets no "try another shot", and can use the photo', async () => {
  plantAPI.validatePhoto.mockResolvedValue({ data: { checked: false, accepted: null, error: 'validation_unavailable' } });
  await mount();
  await pick('input[capture]');
  expect(q('photo-validation-feedback')).toBeNull();
  expect(q('photo-check-unavailable').textContent.toLowerCase()).toContain('couldn');
  expect(q('photo-use-this')).not.toBeNull();
});

test('a failed request to the check is treated the same way', async () => {
  plantAPI.validatePhoto.mockRejectedValue(new Error('offline'));
  await mount();
  await pick('input[capture]');
  expect(q('photo-validation-feedback')).toBeNull();
  expect(q('photo-check-unavailable')).not.toBeNull();
  expect(q('photo-use-this')).not.toBeNull();
});

test('a library pick skips the check on purpose and says nothing about it', async () => {
  await mount();
  const inputs = el.querySelectorAll('input[type="file"]');
  const gallery = [...inputs].find((i) => !i.hasAttribute('capture'));
  const file = new File([new Uint8Array([1])], 'p.png', { type: 'image/png' });
  Object.defineProperty(gallery, 'files', { value: [file], configurable: true });
  await act(async () => { gallery.dispatchEvent(new Event('change', { bubbles: true })); });
  await flush();
  await flush();
  expect(plantAPI.validatePhoto).not.toHaveBeenCalled();
  expect(q('photo-check-unavailable')).toBeNull();
  expect(q('photo-use-this')).not.toBeNull();
});
