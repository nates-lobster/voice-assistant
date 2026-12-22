export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return '—';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
  });
}

export function formatShortDate(iso: string | null | undefined): string {
  if (!iso) return '—';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleDateString(undefined, {
    month: 'short',
    day: 'numeric',
  });
}

export function formatDuration(startIso: string, endIso: string | null): string {
  if (!endIso) return 'Active';
  const start = new Date(startIso).getTime();
  const end = new Date(endIso).getTime();
  if (Number.isNaN(start) || Number.isNaN(end) || end < start) return '—';
  const mins = Math.max(1, Math.round((end - start) / 60000));
  return `${mins} min`;
}

export function humanizeKey(raw: string): string {
  return raw
    .replace(/[_-]+/g, ' ')
    .replace(/\b\w/g, (ch) => ch.toUpperCase());
}

export function stateLabel(state: string): string {
  switch (state) {
    case 'idle':
      return 'Standby';
    case 'connecting':
      return 'Connecting';
    case 'listening':
      return 'Listening';
    case 'hearing':
      return 'Hearing speech';
    case 'processing':
      return 'Thinking';
    case 'responding':
      return 'Speaking';
    case 'paused':
      return 'Paused';
    case 'ended':
      return 'Ended';
    default:
      return humanizeKey(state);
  }
}

export function candidateStatusLabel(status: string): string {
  switch (status) {
    case 'pending':
      return 'Pending review';
    case 'approved':
      return 'Approved';
    case 'contextualized':
      return 'Context added';
    case 'rejected':
      return 'Rejected';
    default:
      return humanizeKey(status);
  }
}
