import React, { useState } from 'react';
import { Button } from '../ui/button';
import { useAuth } from '../../contexts/AuthContext';
import ReportSheet from './ReportSheet';

const WHAT = { post: 'this post', comment: 'this comment', grove_message: 'this message', swap_message: 'this message', grove: 'this grove' };

// A quiet "Report" button for someone else's post, comment, message or profile. It is not shown on your own things, or
// when we don't know who wrote it. It opens the report sheet, which also offers to block the person.
export default function ReportButton({ type, id, who, authorId, onBlocked, className }) {
  const { user } = useAuth();
  const [open, setOpen] = useState(false);
  if (!authorId || (user && authorId === user.id)) return null;
  const label = type === 'user' ? `Report ${who || 'this person'}` : type === 'grove' ? 'Report this grove' : `Report ${WHAT[type] || 'this'}${who ? ` by ${who}` : ''}`;
  return (
    <>
      <Button
        type="button" variant="link" aria-label={label} data-testid="report-button"
        onClick={() => setOpen(true)}
        className={className || 'px-2 text-xs text-grove-sage underline hover:text-grove-cream'}
      >
        Report
      </Button>
      <ReportSheet open={open} onClose={() => setOpen(false)} target={{ type, id }} who={who} userId={authorId} onBlocked={onBlocked} />
    </>
  );
}
