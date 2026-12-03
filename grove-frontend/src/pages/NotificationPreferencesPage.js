import LoadError from '../components/LoadError';
import Loading from '../components/Loading';
import React, { useState, useEffect } from 'react';
import SwitchRow from '../components/SwitchRow';
import { notificationAPI } from '../lib/api';
import { useAuth } from '../contexts/AuthContext';
import { COMMUNITY_ENABLED } from '../lib/features';
import { PageHeader } from '../components/PageHeader';
import { toast } from 'sonner';
import { useNavigate } from 'react-router-dom';
import { cn } from '../lib/utils';
import { buttonVariants } from '../components/ui/button';
import { Bell, Mail, Moon, Gauge, ChevronRight } from 'lucide-react';

export const CARE_CAP_CHOICES = [1, 2, 3];

// Streak alerts are retired, so they are never listed. Their stored values stay on the account, untouched.
// Bloom hour and grove challenge pushes are off by default and left out of the list for new owners.
// Someone who already turned one on still sees it, so they can turn it off again.
// A row for a feature that is switched off for this person (`feature`) is not listed at all: it cannot send them
// anything, and a new owner should not have to read about swaps or bouquets to find their care reminders.
export function visibleKeys(keys, prefs, enabled = {}) {
  return keys.filter((item) => (!item.feature || !!enabled[item.feature]) && (!item.quietByDefault || !!prefs?.[item.key]));
}

const TOGGLE_GROUPS = [
  {
    id: 'push-notifications', // stable test id; the title says what these are
    title: 'In-app alerts',
    icon: Bell,
    desc: 'In-app alerts that land in your notification center.',
    keys: [
      { key: 'push_care_due', label: 'Daily care check', help: 'One message that bundles every plant due for a check. It works best paired with a moment you already have, like your morning coffee or a Sunday.' },
      { key: 'push_care_overdue', label: 'Extra check-in nudges', help: 'A separate message when a plant has gone a while without a check. These plants are already in the daily care check.' },
      { key: 'push_swap_match', feature: 'community', label: 'Swap matches', help: 'When two groves align on plant wants.' },
      { key: 'push_swap_message', feature: 'community', label: 'Swap messages', help: 'New messages inside an active swap.' },
      { key: 'push_kudos_received', feature: 'community', label: 'Reactions on your posts', help: 'Leaf / light / cutting reactions from your grove.' },
      { key: 'push_sitter_logged', feature: 'community', label: 'Plant sitter activity', help: 'When a sitter logs care on your plants.' },
      { key: 'push_bloom_hour', label: 'Bloom hour', help: 'Daily moments when your grove is blooming.', quietByDefault: true },
      { key: 'push_bouquet_reminder', feature: 'florist', label: 'Bouquet reminders', help: 'Care actions for active arrangements.' },
      { key: 'push_grove_challenge', label: 'Grove challenges', help: 'Community challenge progress in your groves.', quietByDefault: true },
    ],
  },
  {
    id: 'email',
    title: 'Email',
    icon: Mail,
    desc: 'Daily digests and important events via email.',
    keys: [
      { key: 'email_digest', label: 'Daily digest', help: 'One calm summary email at 7am, only if you skipped the app.' },
      { key: 'email_swap_match', feature: 'community', label: 'Swap match emails', help: 'Immediate email when you match with another grower.' },
    ],
  },
];

export default function NotificationPreferencesPage() {
  const navigate = useNavigate();
  const { user } = useAuth();
  // Same rule as Profile's florist row: bouquets are a Pro / florist feature.
  const enabled = { community: COMMUNITY_ENABLED, florist: user?.tier === 'pro' || user?.tier === 'florist_pro' };
  const [prefs, setPrefs] = useState(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState(false);
  const [saving, setSaving] = useState(null);

  useEffect(() => {
    const fetch = async () => {
      try {
        setLoadError(false);
        const res = await notificationAPI.getPreferences();
        setPrefs(res.data);
      } catch (e) {
        setLoadError(true);
      } finally {
        setLoading(false);
      }
    };
    fetch();
  }, []);

  const update = async (partial) => {
    setSaving(Object.keys(partial)[0]);
    const before = prefs;
    const optimistic = { ...prefs, ...partial };
    setPrefs(optimistic);
    try {
      const res = await notificationAPI.updatePreferences(partial);
      setPrefs(res.data);
    } catch (e) {
      setPrefs(before);
      toast.error('Couldn\u2019t save that. Your change was undone. Check your connection and try again.');
    } finally {
      setSaving(null);
    }
  };

  const Toggle = ({ k, label, help }) => (
    <SwitchRow
      label={label}
      help={help}
      checked={!!prefs?.[k]}
      disabled={saving === k}
      onChange={(next) => update({ [k]: next })}
      rowTestId={`pref-row-${k}`}
      testId={`pref-toggle-${k}`}
      className="border-b-hairline border-grove-moss/40 last:border-b-0"
    />
  );

  return (
    <div>
      <PageHeader
        title="Notification settings"
        back={{ to: '/profile', where: 'Profile', testId: 'prefs-back' }}
      />

      <div className="max-w-column mx-auto px-4 py-4 space-y-4">
        {/* The inbox, which used to be a button on Profile. Shown even while the settings load. */}
        <button
          type="button"
          onClick={() => navigate('/notifications')}
          data-testid="notifications-recent-link"
          className={cn(buttonVariants({ variant: 'outline' }), 'flex w-full justify-start')}
        >
          <Bell className="h-4 w-4" aria-hidden="true" />
          Recent notifications
          <ChevronRight className="ml-auto h-4 w-4 text-grove-sage" aria-hidden="true" />
        </button>
        {loadError && !loading ? (<LoadError what="your notification settings" onRetry={() => window.location.reload()} />) : loading || !prefs ? (
          <Loading label="Loading your settings" />
        ) : (
          <>
            {TOGGLE_GROUPS.filter(({ keys }) => visibleKeys(keys, prefs, enabled).length > 0).map(({ id, title, icon: Icon, desc, keys }) => (
              <div
                key={id}
                data-testid={`pref-group-${id}`}
                className="rounded-card border-hairline border-grove-moss bg-grove-moss p-5"
              >
                <div className="flex items-center gap-2 mb-1">
                  <Icon className="h-4 w-4 text-grove-sprout" />
                  <h3 className="font-plant text-grove-cream text-base font-semibold ">{title}</h3>
                </div>
                <p className="font-ui text-xs text-grove-cream mb-3">{desc}</p>
                <div>
                  {visibleKeys(keys, prefs, enabled).map((item) => <Toggle key={item.key} k={item.key} label={item.label} help={item.help} />)}
                </div>
              </div>
            ))}

            {/* Daily care limit */}
            <fieldset
              data-testid="pref-group-daily-limit"
              aria-describedby="care-cap-desc"
              className="rounded-card border-hairline border-grove-moss bg-grove-moss p-5"
            >
              <legend className="sr-only">Daily limit</legend>
              <div className="flex items-center gap-2 mb-1" aria-hidden="true">
                <Gauge className="h-4 w-4 text-grove-sprout" />
                <h3 className="font-plant text-grove-cream text-base font-semibold ">Daily limit</h3>
              </div>
              <p id="care-cap-desc" className="font-ui text-xs text-grove-cream mb-3">
                The most care messages FloraGrove sends in a day. Extra plants wait for the next check.
              </p>
              <div className="grid grid-cols-3 gap-2">
                {CARE_CAP_CHOICES.map((n) => {
                  const active = (prefs.care_daily_cap || 1) === n;
                  return (
                    <label key={n} className="relative block">
                      <input
                        type="radio"
                        name="care_daily_cap"
                        value={n}
                        checked={active}
                        disabled={saving === 'care_daily_cap'}
                        onChange={() => update({ care_daily_cap: n })}
                        data-testid={`pref-care-cap-${n}`}
                        className="peer sr-only"
                      />
                      <span
                        className={`flex min-h-touch items-center justify-center rounded-inset border-hairline px-3 text-sm font-ui cursor-pointer peer-focus-visible:ring-2 peer-focus-visible:ring-grove-lime peer-focus-visible:ring-offset-2 peer-focus-visible:ring-offset-grove-forest peer-disabled:opacity-60 ${
                          active ? 'border-grove-fernLine bg-grove-lime text-grove-root' : 'border-grove-moss bg-grove-forest text-grove-cream hover:border-grove-fernLine'
                        }`}
                      >
                        {n} a day
                      </span>
                    </label>
                  );
                })}
              </div>
            </fieldset>

            {/* Quiet hours */}
            <div
              data-testid="pref-group-quiet-hours"
              className="rounded-card border-hairline border-grove-moss bg-grove-moss p-5"
            >
              <div className="flex items-center gap-2 mb-1">
                <Moon className="h-4 w-4 text-grove-sprout" />
                <h3 className="font-plant text-grove-cream text-base font-semibold ">Quiet hours</h3>
              </div>
              <p className="font-ui text-xs text-grove-cream mb-3">
                Hold non-urgent notifications and deliver them when quiet hours end. Nothing is ever permanently suppressed.
              </p>
              <Toggle
                k="quiet_hours_enabled"
                label="Enable quiet hours"
                help="When on, we hold delivery and resume at the end of your window."
              />
              {prefs.quiet_hours_enabled && (
                <div className="grid grid-cols-2 gap-3 mt-3">
                  {['quiet_hours_start', 'quiet_hours_end'].map((k) => (
                    <label key={k} className="block">
                      <span className="font-latin text-xs text-grove-cream">
                        {k === 'quiet_hours_start' ? 'Start' : 'End'}
                      </span>
                      <input
                        type="time"
                        value={prefs[k]}
                        onChange={(e) => update({ [k]: e.target.value })}
                        data-testid={`pref-${k}`}
                        className="mt-1 w-full rounded-inset border-hairline border-grove-moss bg-grove-forest px-3 py-2 text-sm font-ui text-grove-cream focus:outline-none focus:ring-2 focus:ring-grove-lime"
                      />
                    </label>
                  ))}
                </div>
              )}
            </div>

            {/* Plain words for what is true today: choices are saved; push and email delivery come later. */}
            <p className="font-ui text-xs text-grove-sage text-center py-2" data-testid="notifications-delivery-note">
              Push and email delivery come in a later update. Your choices are saved now.
            </p>
          </>
        )}
      </div>
    </div>
  );
}
