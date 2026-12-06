import React, { useEffect, useRef, useState } from 'react';
import { toast } from 'sonner';
import { AlertCircle } from 'lucide-react';
import { Button } from '../ui/button';
import ConfirmDialog from '../ConfirmDialog';
import { AppLink } from '../AppLink';
import PlantNotesExport from './PlantNotesExport';
import PasswordField from '../PasswordField';
import { useAuth } from '../../contexts/AuthContext';
import { authAPI } from '../../lib/api';
import { refusalFrom } from '../../lib/errors';
import { getProviderToken, CANCELLED } from '../../lib/sso';

const PROVIDER_NAME = { google: 'Google', apple: 'Apple' };

// What a failed delete says. Always whether anything was deleted, so nobody is left guessing.
function failureMessage(err) {
  const refusal = refusalFrom(err);
  if (refusal) return refusal.message;
  const response = err && err.response;
  const detail = response && response.data && response.data.detail;
  if (!response) return 'We couldn’t reach FloraGrove, so nothing was deleted. Check your connection and try again.';
  if (typeof detail === 'string' && response.status !== 404) return detail;
  return 'Something went wrong on our side, so your account is still here. Try again in a minute.';
}

// Body of the "Delete account" sheet. It asks for the password again, or for a fresh Google or Apple sign-in when that is how
// the account was made, then asks once more before anything is removed.
export default function DeleteAccountSheetBody() {
  const { user, logout } = useAuth();
  const providers = (user && user.sign_in_providers) || [];
  const passwordRef = useRef(null);
  const [password, setPassword] = useState('');
  const [method, setMethod] = useState(null); // 'password' | 'google' | 'apple': how this person is proving it is them
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const [fieldError, setFieldError] = useState('');
  const [formError, setFormError] = useState('');
  const [sso, setSso] = useState({});

  useEffect(() => {
    if (!providers.length) return undefined;
    let alive = true;
    Promise.resolve(authAPI.config())
      .then((res) => { if (alive && res && res.data) setSso(res.data.sso || {}); })
      .catch(() => {});
    return () => { alive = false; };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [providers.join(',')]);

  const focusPassword = () => setTimeout(() => passwordRef.current && passwordRef.current.focus(), 0);

  const startWithPassword = () => {
    setFormError('');
    if (!password) {
      setFieldError('Enter your password to delete your account.');
      focusPassword();
      return;
    }
    setFieldError('');
    setMethod('password');
    setAsking(true);
  };

  const startWithProvider = (provider) => {
    setFormError('');
    setFieldError('');
    setMethod(provider);
    setAsking(true);
  };

  const run = async () => {
    setBusy(true);
    setFormError('');
    try {
      let body;
      if (method === 'password') {
        body = { current_password: password };
      } else {
        const { idToken } = await getProviderToken(method, sso[method] || {});
        body = { provider: method, id_token: idToken };
      }
      await authAPI.deleteAccount(body);
      toast.success('Your account is deleted. See you next season. When you’re back, start with one plant.');
      logout();
    } catch (err) {
      setBusy(false);
      if (err && err.message === CANCELLED) return; // closed the Google or Apple prompt: nothing to report
      if (method === 'password' && err.response && err.response.status === 403) {
        setFieldError(failureMessage(err));
        focusPassword();
      } else {
        setFormError(failureMessage(err));
      }
    }
  };


  return (
    <div className="flex flex-col gap-5 font-ui text-sm text-grove-cream">
      <section aria-labelledby="before-you-go" className="space-y-4">
        <h3 id="before-you-go" className="font-plant text-lg text-grove-cream">Before you go</h3>
        <div className="space-y-2">
          <p>Just need a break? Your plants will be here when you’re back, and reminders can be switched off.</p>
          <AppLink to="/settings/notifications" className="inline-flex min-h-touch items-center underline underline-offset-2">Turn off reminders instead</AppLink>
        </div>
        <div className="space-y-2">
          <p className="font-semibold">Want to keep your plant notes?</p>
          <PlantNotesExport />
        </div>
      </section>

      <section aria-labelledby="delete-for-good" className="space-y-3">
        <h3 id="delete-for-good" className="font-plant text-lg text-grove-cream">Delete for good</h3>
        <div className="space-y-2 leading-relaxed">
          <p>This removes your plants, care history, photos, notes and anything you posted in groves or swaps. Your username can be used again.</p>
          <p className="font-semibold">This can’t be undone.</p>
        </div>
      </section>

      <PasswordField
        id="delete-password"
        label="Your password"
        value={password}
        onChange={(e) => { setPassword(e.target.value); if (fieldError) setFieldError(''); }}
        autoComplete="current-password"
        testId="delete-password"
        toggleTestId="delete-password-toggle"
        invalid={!!fieldError}
        describedBy={fieldError ? 'delete-password-error' : undefined}
        inputRef={passwordRef}
      />
      {fieldError && (
        <p id="delete-password-error" role="alert" className="-mt-3 flex items-start gap-2 text-destructive">
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          <span>{fieldError}</span>
        </p>
      )}

      <Button
        type="button"
        variant="outline"
        onClick={startWithPassword}
        disabled={busy}
        data-testid="delete-account-submit"
        className="w-full"
      >
        {busy ? 'Deleting…' : 'Delete my account'}
      </Button>

      {providers.length > 0 && (
        <div className="space-y-2">
          <p className="text-grove-sage">You signed up with {providers.map((p) => PROVIDER_NAME[p]).join(' and ')}. You can confirm with that instead.</p>
          {providers.map((p) => (
            <Button
              key={p}
              type="button"
              variant="outline"
              onClick={() => startWithProvider(p)}
              disabled={busy || !(sso[p] && sso[p].enabled)}
              data-testid={`delete-with-${p}`}
              className="w-full"
            >
              Confirm with {PROVIDER_NAME[p]}
            </Button>
          ))}
        </div>
      )}

      {formError && (
        <p role="alert" data-testid="delete-account-form-error" className="flex items-start gap-2 text-destructive">
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          <span>{formError}</span>
        </p>
      )}

      <ConfirmDialog
        open={asking}
        onOpenChange={setAsking}
        title="Delete your account for good?"
        description="Everything in your account is removed and can’t be brought back. Your username can be used again."
        confirmLabel="Delete my account"
        cancelLabel="Keep my account"
        onConfirm={run}
        testId="delete-account-confirm"
      />
    </div>
  );
}
