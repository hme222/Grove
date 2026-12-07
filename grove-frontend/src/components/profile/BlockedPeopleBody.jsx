import React, { useCallback, useEffect, useState } from 'react';
import { AlertCircle } from 'lucide-react';
import { Button } from '../ui/button';
import { safetyAPI } from '../../lib/api';

// Body of the "Blocked people" sheet. Blocking is quiet and goes both ways; this is where it is undone.
export default function BlockedPeopleBody() {
  const [people, setPeople] = useState(null); // null while loading
  const [loadError, setLoadError] = useState(false);
  const [error, setError] = useState('');
  const [status, setStatus] = useState('');

  const load = useCallback(async () => {
    setLoadError(false);
    setPeople(null);
    try {
      const res = await safetyAPI.blocks();
      setPeople((res.data && res.data.blocked) || []);
    } catch {
      setLoadError(true);
    }
  }, []);
  useEffect(() => { load(); }, [load]);

  const unblock = async (person) => {
    const name = person.display_name || person.username;
    setError(''); setStatus('');
    try {
      await safetyAPI.unblock(person.user_id);
      setPeople((list) => list.filter((p) => p.user_id !== person.user_id));
      setStatus(`${name} is unblocked.`);
    } catch {
      setError(`We couldn’t unblock ${name} just now. Nothing changed. Try again in a moment.`);
    }
  };

  return (
    <div className="space-y-4 font-ui text-sm text-grove-cream">
      <p>When you block someone, you won’t see each other’s posts, messages or swaps. They aren’t told.</p>
      {loadError && (
        <div role="alert" data-testid="blocked-error" className="space-y-2 text-destructive">
          <p className="flex items-start gap-2"><AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" /><span>We couldn’t load your blocked list. Nothing was changed.</span></p>
          <Button type="button" variant="outline" onClick={load} data-testid="blocked-retry">Try again</Button>
        </div>
      )}
      {people === null && !loadError && <p data-testid="blocked-loading" className="text-grove-sage">Loading…</p>}
      {people && people.length === 0 && <p data-testid="blocked-empty" className="text-grove-sage">You haven’t blocked anyone.</p>}
      {people && people.length > 0 && (
        <ul className="space-y-2">
          {people.map((p) => {
            const name = p.display_name || p.username;
            return (
              <li key={p.user_id} data-testid="blocked-row" className="flex items-center justify-between gap-3">
                <span data-testid="blocked-name" className="truncate">{name}</span>
                <Button type="button" variant="outline" aria-label={`Unblock ${name}`} onClick={() => unblock(p)}>Unblock</Button>
              </li>
            );
          })}
        </ul>
      )}
      {error && (
        <p role="alert" data-testid="blocked-error" className="flex items-start gap-2 text-destructive">
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" /><span>{error}</span>
        </p>
      )}
      <p role="status" data-testid="blocked-status" className="text-grove-sage">{status}</p>
    </div>
  );
}
