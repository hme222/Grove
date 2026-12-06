import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import SlowStartNote from './SlowStartNote';

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

let container; let root;
beforeEach(() => {
  jest.useFakeTimers();
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
});
afterEach(() => {
  act(() => root.unmount());
  container.remove();
  jest.useRealTimers();
});

test('says nothing at first, so a quick start never flashes it', () => {
  act(() => { root.render(<SlowStartNote />); });
  act(() => { jest.advanceTimersByTime(5000); });
  expect(container.querySelector('[data-testid="slow-start"]')).toBeNull();
});

test('after a few seconds it says, in Grove’s voice, that the wait is real and about how long', () => {
  act(() => { root.render(<SlowStartNote />); });
  act(() => { jest.advanceTimersByTime(6100); });
  const note = container.querySelector('[data-testid="slow-start"]');
  expect(note.textContent).toBe('Stretching toward the light. The first open after a quiet spell can take about a minute.');
  expect(note.getAttribute('role')).toBe('status'); // it appears on its own, so a screen reader is told
});
