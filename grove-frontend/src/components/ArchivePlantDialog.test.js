import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import ArchivePlantDialog from './ArchivePlantDialog';

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

let container; let root; let onArchive; let onOpenChange;
const q = (id) => document.querySelector(`[data-testid="${id}"]`);
const click = async (node) => { await act(async () => { node.click(); }); };
const mount = async (props = {}) => {
  await act(async () => {
    root.render(<ArchivePlantDialog open onOpenChange={onOpenChange} plantName="Monstera" onArchive={onArchive} {...props} />);
  });
};
const chip = (label) => [...document.querySelectorAll('[data-testid="archive-dialog"] [aria-pressed]')].find((b) => b.textContent === label);

beforeEach(() => {
  onArchive = jest.fn();
  onOpenChange = jest.fn();
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
});
afterEach(async () => { await act(async () => root.unmount()); container.remove(); });

test('keeps what the old dialog promised: the plant, what is kept, and that it can be undone', async () => {
  await mount();
  const text = q('archive-dialog').textContent;
  expect(text).toContain('Archive Monstera?');
  expect(text).toMatch(/care history and photos are kept/i);
  expect(text).toMatch(/undo/i);
});

test('asks "what happened?" as a clearly optional question with five choices, none chosen', async () => {
  await mount();
  const group = q('archive-dialog').querySelector('[role="group"]');
  expect(group.getAttribute('aria-labelledby')).toBeTruthy();
  expect(document.getElementById(group.getAttribute('aria-labelledby')).textContent).toBe('What happened? (optional)');
  const chips = [...group.querySelectorAll('[aria-pressed]')];
  expect(chips.map((c) => c.textContent)).toEqual(['It died', 'I gave it away', 'I moved', 'It wasn’t for me', 'Something else']);
  expect(chips.every((c) => c.getAttribute('aria-pressed') === 'false')).toBe(true);
});

test('archiving without answering is one tap and sends no reason', async () => {
  await mount();
  await click(q('archive-confirm'));
  expect(onArchive).toHaveBeenCalledWith(null);
});

test('a chosen reason is sent, and tapping it again takes it back', async () => {
  await mount();
  await click(chip('I moved'));
  expect(chip('I moved').getAttribute('aria-pressed')).toBe('true');
  await click(chip('I moved'));
  expect(chip('I moved').getAttribute('aria-pressed')).toBe('false');
  await click(chip('I gave it away'));
  await click(q('archive-confirm'));
  expect(onArchive).toHaveBeenCalledWith('gave_away');
});

test('choosing one reason un-chooses another', async () => {
  await mount();
  await click(chip('It died'));
  await click(chip('I moved'));
  expect(chip('It died').getAttribute('aria-pressed')).toBe('false');
  expect(chip('I moved').getAttribute('aria-pressed')).toBe('true');
});

test('if it died, a gentle line appears, announced politely, with no blame', async () => {
  await mount();
  expect(q('archive-kind-note')).toBeNull();
  await click(chip('It died'));
  const note = q('archive-kind-note');
  expect(note.textContent).toBe('I’m sorry. Plants die, and it’s how most of us learn.');
  expect(note.getAttribute('role')).toBe('status');
  await click(chip('It died'));
  expect(q('archive-kind-note')).toBeNull();
});

test('keeping the plant sends nothing', async () => {
  await mount();
  await click(chip('It died'));
  await click(q('archive-cancel'));
  expect(onArchive).not.toHaveBeenCalled();
});

test('the choice is forgotten when the dialog is opened again', async () => {
  await mount();
  await click(chip('It died'));
  await mount({ open: false });
  await mount({ open: true });
  expect(chip('It died').getAttribute('aria-pressed')).toBe('false');
});
