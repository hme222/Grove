import React, { useState } from 'react';
import { AlertCircle } from 'lucide-react';
import { Button } from '../ui/button';
import { userAPI } from '../../lib/api';
import { refusalFrom } from '../../lib/errors';
import { formatPlantNotes } from '../../lib/plantNotesText';

function failure(err) {
  const refusal = refusalFrom(err);
  if (refusal) return refusal.message;
  return 'We couldn’t get your plant notes just now. Nothing was lost. Try again in a moment.';
}

// "Take your plant notes with you." The notes appear as text, because a file download does not work reliably inside the
// phone app: you can copy them straight into a note, or save a .txt where saving works.
export default function PlantNotesExport() {
  const [busy, setBusy] = useState(false);
  const [text, setText] = useState('');
  const [error, setError] = useState('');
  const [status, setStatus] = useState('');

  const start = async () => {
    setBusy(true); setError(''); setStatus('');
    try {
      const res = await userAPI.exportData();
      setText(formatPlantNotes(res.data));
    } catch (err) {
      setError(failure(err));
    } finally {
      setBusy(false);
    }
  };

  const copy = async () => {
    try { await navigator.clipboard.writeText(text); setStatus('Copied.'); } catch { setStatus('Couldn’t copy. Select the text and copy it by hand.'); }
  };

  const download = () => {
    const url = URL.createObjectURL(new Blob([text], { type: 'text/plain' }));
    const a = document.createElement('a');
    a.href = url; a.download = 'floragrove-plant-notes.txt';
    document.body.appendChild(a); a.click(); a.remove();
    URL.revokeObjectURL(url);
    setStatus('Saved.');
  };

  return (
    <div className="space-y-3">
      <p>Your plants and care history, as plain text you can keep.</p>
      <Button type="button" variant="outline" className="w-full" onClick={start} disabled={busy} data-testid="export-start">
        {busy ? 'Getting your notes…' : 'Get my plant notes'}
      </Button>
      {error && (
        <p role="alert" data-testid="export-error" className="flex items-start gap-2 text-destructive">
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" /><span>{error}</span>
        </p>
      )}
      {text && (
        <div className="space-y-2">
          <label htmlFor="export-text" className="sr-only">Your plant notes</label>
          <textarea id="export-text" data-testid="export-text" readOnly value={text} rows={8}
            className="w-full rounded-inset border-hairline border-grove-fernLine bg-grove-canopy px-3 py-2 font-ui text-sm text-grove-cream focus:outline-none focus-visible:ring-2 focus-visible:ring-grove-lime" />
          <div className="flex gap-2">
            <Button type="button" variant="outline" className="flex-1" onClick={copy} data-testid="export-copy">Copy</Button>
            <Button type="button" variant="outline" className="flex-1" onClick={download} data-testid="export-download">Save as file</Button>
          </div>
          <p role="status" data-testid="export-status" className="text-grove-sage">{status}</p>
        </div>
      )}
    </div>
  );
}
