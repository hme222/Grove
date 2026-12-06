import { ARCHIVE_REASONS } from './plantGoodbye';

// The plant-notes export as plain text a person can read, copy into a note or save. Empty fields are left out.
const day = (iso) => (iso ? String(iso).slice(0, 10) : '');
const reasonWords = { died: 'it died', gave_away: 'given away', moved: 'moved', not_for_me: 'it wasn’t for me', other: 'something else' };

export function formatPlantNotes(data) {
  const account = (data && data.account) || {};
  const plants = (data && data.plants) || [];
  const who = account.display_name || account.username || 'you';
  const saved = data && data.exported_at
    ? new Date(data.exported_at).toLocaleDateString('en-US', { year: 'numeric', month: 'long', day: 'numeric', timeZone: 'UTC' })
    : '';
  const lines = [`FloraGrove plant notes for ${who}`];
  if (saved) lines.push(`Saved ${saved}`);
  lines.push('');
  if (!plants.length) lines.push('No plants yet.');
  plants.forEach((p) => {
    const kinds = [p.species !== p.name ? p.species : '', p.latin_name].filter(Boolean);
    lines.push(kinds.length ? `${p.name} (${kinds.join(', ')})` : p.name);
    if (p.room) lines.push(`Room: ${p.room}`);
    if (p.notes) lines.push(`Notes: ${p.notes}`);
    if (p.added) lines.push(`Added: ${day(p.added)}`);
    if (p.archived) {
      const why = p.archive_reason && ARCHIVE_REASONS.some((r) => r.value === p.archive_reason) ? ` (${reasonWords[p.archive_reason]})` : '';
      lines.push(`Archived${why}`);
    }
    if (p.care && p.care.length) {
      lines.push('Care history:');
      p.care.forEach((c) => lines.push(`${day(c.date)}  ${c.action}${c.notes ? `: ${c.notes}` : ''}`));
    }
    lines.push('');
  });
  return lines.join('\n').trimEnd() + '\n';
}
