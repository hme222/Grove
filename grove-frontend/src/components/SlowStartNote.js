import React, { useEffect, useState } from 'react';

// The free server sleeps when quiet, so the first open can take about a minute. Say so, once it is plainly taking a while.
// role="status" because it appears on its own: a screen reader announces it without being asked.
export default function SlowStartNote() {
  const [slow, setSlow] = useState(false);
  useEffect(() => {
    const t = setTimeout(() => setSlow(true), 6000);
    return () => clearTimeout(t);
  }, []);
  if (!slow) return null;
  return (
    <p role="status" className="mt-2 font-ui text-sm text-grove-sage" data-testid="slow-start">
      Stretching toward the light. The first open after a quiet spell can take about a minute.
    </p>
  );
}
