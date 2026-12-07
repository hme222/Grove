import React, { useEffect, useRef, useState } from 'react';
import { AlertCircle } from 'lucide-react';
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '../ui/dialog';
import { Button } from '../ui/button';
import { safetyAPI } from '../../lib/api';
import { refusalFrom } from '../../lib/errors';

const NOUN = { post: 'post', comment: 'comment', grove_message: 'message', swap_message: 'message', user: 'person', grove: 'grove' };
export const REPORT_REASONS = [
  { value: 'spam', label: 'Spam or selling' },
  { value: 'harassment', label: 'Harassment or bullying' },
  { value: 'inappropriate', label: 'Inappropriate or harmful' },
  { value: 'unsafe', label: 'Unsafe or dangerous' },
  { value: 'impersonation', label: 'Pretending to be someone' },
  { value: 'other', label: 'Something else' },
];

function reportFailure(err) {
  const refusal = refusalFrom(err);
  if (refusal) return refusal.message;
  if (err && err.response && err.response.status === 404) return 'That’s no longer there, so there’s nothing to report.';
  return 'We couldn’t send your report. Nothing was sent. Check your connection and try again.';
}

// Report a post, comment, message or person, or block them. A report goes to the FloraGrove team and the person is not
// told. Afterwards (or instead) the reporter can block the author, which hides the two of them from each other.
export default function ReportSheet({ open, onClose, target, who, userId, onBlocked }) {
  const name = who || 'this person';
  const noun = NOUN[target && target.type] || 'post';
  const firstRadio = useRef(null);
  const [reason, setReason] = useState('');
  const [details, setDetails] = useState('');
  const [reasonError, setReasonError] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [step, setStep] = useState('form'); // form | thanks | blocked
  const [already, setAlready] = useState(false);
  const [confirming, setConfirming] = useState(false);

  useEffect(() => {
    if (!open) { setReason(''); setDetails(''); setReasonError(''); setError(''); setBusy(false); setStep('form'); setAlready(false); setConfirming(false); }
  }, [open]);

  const send = async () => {
    setError('');
    if (!reason) {
      setReasonError('Choose a reason.');
      setTimeout(() => firstRadio.current && firstRadio.current.focus(), 0);
      return;
    }
    setReasonError('');
    setBusy(true);
    try {
      const body = { target_type: target.type, target_id: target.id, reason };
      if (details.trim()) body.details = details.trim();
      const res = await safetyAPI.report(body);
      setAlready(!!(res.data && res.data.already_reported));
      setStep('thanks');
    } catch (err) {
      setError(reportFailure(err));
    } finally {
      setBusy(false);
    }
  };

  const block = async () => {
    setError('');
    setBusy(true);
    try {
      await safetyAPI.block(userId);
      setConfirming(false);
      setStep('blocked');
      if (onBlocked) onBlocked(userId);
    } catch {
      setError(`We couldn’t block ${name} just now. Nothing changed. Try again in a moment.`);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={(next) => { if (!next) onClose(); }}>
      <DialogContent data-testid="report-sheet">
        <DialogHeader>
          <DialogTitle data-testid="report-title">Report this {noun}</DialogTitle>
          <DialogDescription>This goes to the FloraGrove team. The person isn’t told it was you.</DialogDescription>
        </DialogHeader>

        {step === 'form' && (
          <div className="space-y-4 font-ui text-sm text-grove-cream">
            <fieldset aria-describedby={reasonError ? 'report-reason-error' : undefined}>
              <legend className="mb-2 font-semibold">What’s wrong?</legend>
              <div className="space-y-1">
                {REPORT_REASONS.map((r, i) => (
                  <div key={r.value} className="flex min-h-touch items-center gap-3">
                    <input
                      ref={i === 0 ? firstRadio : undefined}
                      type="radio" name="report-reason" id={`report-reason-${r.value}`} value={r.value}
                      checked={reason === r.value}
                      onChange={() => { setReason(r.value); setReasonError(''); }}
                      className="h-5 w-5 accent-grove-lime"
                    />
                    <label htmlFor={`report-reason-${r.value}`}>{r.label}</label>
                  </div>
                ))}
              </div>
              {reasonError && (
                <p id="report-reason-error" role="alert" data-testid="report-reason-error" className="mt-2 flex items-start gap-2 text-destructive">
                  <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" /><span>{reasonError}</span>
                </p>
              )}
            </fieldset>
            <div>
              <label htmlFor="report-details" className="mb-1.5 block">Anything else we should know? (optional)</label>
              <textarea
                id="report-details" data-testid="report-details" rows={3} maxLength={500} value={details}
                onChange={(e) => setDetails(e.target.value)}
                className="w-full rounded-inset border-hairline border-grove-fernLine bg-grove-canopy px-3 py-2 text-grove-cream focus:outline-none focus-visible:ring-2 focus-visible:ring-grove-lime"
              />
            </div>
            <Button type="button" className="w-full" onClick={send} disabled={busy} data-testid="report-submit">
              {busy ? 'Sending…' : 'Send report'}
            </Button>

            {userId && (
              <div className="space-y-2 border-t-hairline border-grove-fernLine pt-4">
                <p className="text-grove-sage">Or just stop seeing {name}.</p>
                {!confirming ? (
                  <Button type="button" variant="outline" className="w-full" onClick={() => setConfirming(true)} data-testid="report-block-start">
                    Block {name}
                  </Button>
                ) : (
                  <div data-testid="report-block-confirm" className="space-y-2">
                    <p>Block {name}? You won’t see each other’s posts, messages or swaps, and any swap in progress is cancelled. You can undo this in Profile.</p>
                    <div className="flex gap-2">
                      <Button type="button" variant="outline" className="flex-1" onClick={block} disabled={busy} data-testid="report-block-yes">Block</Button>
                      <Button type="button" className="flex-1" onClick={() => setConfirming(false)} data-testid="report-block-no">Not now</Button>
                    </div>
                  </div>
                )}
              </div>
            )}
          </div>
        )}

        {step === 'thanks' && (
          <div className="space-y-3 font-ui text-sm text-grove-cream">
            <p role="status" data-testid="report-thanks">{already ? 'You already reported this. We’ve got it.' : 'Thanks. We’ve got your report.'}</p>
            {userId && (
              <Button type="button" variant="outline" className="w-full" onClick={block} disabled={busy} data-testid="report-block-after">
                Block {name}
              </Button>
            )}
            <Button type="button" className="w-full" onClick={onClose} data-testid="report-done">Done</Button>
          </div>
        )}

        {step === 'blocked' && (
          <div className="space-y-3 font-ui text-sm text-grove-cream">
            <p role="status" data-testid="report-blocked">{name} is blocked. You won’t see each other’s posts, messages or swaps. You can undo this in Profile.</p>
            <Button type="button" className="w-full" onClick={onClose} data-testid="report-done">Done</Button>
          </div>
        )}

        {error && (
          <p role="alert" data-testid="report-error" className="flex items-start gap-2 font-ui text-sm text-destructive">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" /><span>{error}</span>
          </p>
        )}
      </DialogContent>
    </Dialog>
  );
}
