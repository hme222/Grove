import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import AboutSheetBody from './AboutSheetBody';

jest.mock('react-router-dom', () => ({ useNavigate: () => jest.fn() }), { virtual: true });

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

test('shows the approved About text in one paragraph', () => {
  const container = document.createElement('div');
  const root = createRoot(container);
  act(() => { root.render(<AboutSheetBody />); });
  expect(container.querySelector('p').textContent).toBe('FloraGrove is for people who want to become confident with taking care of plants. It shows what each plant needs today and why, and helps you put things right when something goes wrong.');
  act(() => root.unmount());
});

test('links to the privacy policy and the terms of use', () => {
  const container = document.createElement('div');
  const root = createRoot(container);
  act(() => { root.render(<AboutSheetBody />); });
  expect(container.querySelector('a[href="/privacy"]').textContent).toBe('Privacy Policy');
  expect(container.querySelector('a[href="/terms"]').textContent).toBe('Terms of Use');
  act(() => root.unmount());
});
