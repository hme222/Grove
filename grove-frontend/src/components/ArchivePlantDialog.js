import React, { useEffect, useState } from 'react';
import { Archive } from 'lucide-react';
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription,
  AlertDialogFooter, AlertDialogHeader, AlertDialogTitle,
} from './ui/alert-dialog';
import { Button } from './ui/button';
import { ARCHIVE_REASONS, KIND_NOTE_DIED } from '../lib/plantGoodbye';

// The confirm step for archiving a plant, with one optional, gently asked question: what happened? Answering is never
// needed, so archiving stays one tap. The answer is sent with the archive and only used to make the goodbye kind.
export default function ArchivePlantDialog({ open, onOpenChange, plantName, onArchive, onCloseAutoFocus }) {
  const [reason, setReason] = useState(null);
  useEffect(() => { if (!open) setReason(null); }, [open]);

  return (
    <AlertDialog open={open} onOpenChange={onOpenChange}>
      <AlertDialogContent data-testid="archive-dialog" onCloseAutoFocus={onCloseAutoFocus}>
        <AlertDialogHeader>
          <AlertDialogTitle>Archive {plantName || 'this plant'}?</AlertDialogTitle>
          <AlertDialogDescription>
            It leaves your collection and your Today list. Its care history and photos are kept, and you can undo this right after.
          </AlertDialogDescription>
        </AlertDialogHeader>
        <div>
          <p id="archive-reason-label" className="font-ui text-sm text-grove-cream">What happened? (optional)</p>
          <div role="group" aria-labelledby="archive-reason-label" className="mt-2 flex flex-wrap gap-1.5">
            {ARCHIVE_REASONS.map((r) => (
              <Button
                key={r.value}
                type="button"
                variant="chip"
                aria-pressed={reason === r.value}
                onClick={() => setReason((current) => (current === r.value ? null : r.value))}
              >
                {r.label}
              </Button>
            ))}
          </div>
          {reason === 'died' && (
            <p role="status" data-testid="archive-kind-note" className="mt-3 font-ui text-sm text-grove-sage">{KIND_NOTE_DIED}</p>
          )}
        </div>
        <AlertDialogFooter>
          <AlertDialogCancel data-testid="archive-cancel" variant="default">Keep it</AlertDialogCancel>
          <AlertDialogAction variant="outline" data-testid="archive-confirm" onClick={() => onArchive(reason)}>
            <Archive className="mr-1.5 h-4 w-4" aria-hidden="true" />Archive
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
