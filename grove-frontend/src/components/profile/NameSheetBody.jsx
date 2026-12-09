import React, { useState } from 'react';
import { useAuth } from '../../contexts/AuthContext';
import { userAPI } from '../../lib/api';
import { saveErrorMessage } from '../../lib/errors';
import { MAX_NAME, personName } from '../../lib/personName';
import { Button } from '../ui/button';

// What FloraGrove calls you. One field with a Save button, because a half-typed name should not save itself.
export default function NameSheetBody({ onDone }) {
  const { user, updateUser } = useAuth();
  const [name, setName] = useState(() => personName(user));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const save = async (e) => {
    e.preventDefault();
    if (busy) return;
    const next = name.trim();
    setBusy(true);
    setError('');
    try {
      await userAPI.updateMe({ display_name: next });
      updateUser({ display_name: next });
      onDone();
    } catch (err) {
      setError(saveErrorMessage(err));
      setBusy(false);
    }
  };

  return (
    <form onSubmit={save} noValidate>
      <label htmlFor="edit-name-input" className="mb-1.5 block font-ui text-sm text-grove-cream">What should we call you?</label>
      <input
        id="edit-name-input"
        type="text"
        autoComplete="given-name"
        maxLength={MAX_NAME}
        value={name}
        onChange={(e) => { setName(e.target.value); if (error) setError(''); }}
        aria-invalid={error ? 'true' : 'false'}
        aria-describedby={error ? 'edit-name-note edit-name-error' : 'edit-name-note'}
        data-testid="edit-name-input"
        className="min-h-touch w-full rounded-inset border-hairline border-grove-inputOutline bg-grove-forest px-4 py-3 font-ui text-base text-grove-cream focus:outline-none focus-visible:ring-2 focus-visible:ring-grove-lime aria-[invalid=true]:border-destructive"
      />
      <p id="edit-name-note" className="mt-2 font-ui text-sm text-grove-sage">We use it to greet you. Leave it empty if you’d rather not say.</p>
      {error && <p id="edit-name-error" role="alert" data-testid="edit-name-error" className="mt-2 font-ui text-sm text-grove-blush">{error}</p>}
      <Button type="submit" aria-disabled={busy} aria-busy={busy} className="mt-4 w-full" data-testid="edit-name-save">
        {busy ? 'Saving…' : 'Save'}
      </Button>
    </form>
  );
}
