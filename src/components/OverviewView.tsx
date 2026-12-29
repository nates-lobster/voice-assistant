import { useState } from 'react';
import { AlertTriangle, ArrowRight, CheckCircle2, Info, MessageSquareWarning } from 'lucide-react';
import type { MemoryCandidate, OverviewPayload, ReviewItem, SessionRecord, ViewId } from '../types';
import { formatDateTime, formatDuration, humanizeKey, stateLabel } from '../lib/format';

export type ReviewItemOutcome =
  | 'acknowledged'
  | 'resolved'
  | 'dismissed'
  | 'verified'
  | 'contextualized'
  | 'rejected';

interface OverviewViewProps {
  overview: OverviewPayload;
  onNavigate: (view: ViewId, sessionId?: string) => void;
  onReviewItemAction?: (
    itemId: number,
    status: ReviewItemOutcome,
    options?: { caregiver_note?: string; fact_value?: string }
  ) => Promise<void>;
}

const URGENCY_RANK: Record<string, number> = {
  urgent: 0,
  high: 1,
  medium: 2,
  low: 3,
};

function urgencyStyles(urgency: string): { card: string; label: string; badge: string; icon: typeof AlertTriangle } {
  if (urgency === 'urgent') {
    return {
      card: 'border-rose-200 bg-rose-50/60',
      label: 'Urgent',
      badge: 'text-rose-800',
      icon: AlertTriangle,
    };
  }
  if (urgency === 'high') {
    return {
      card: 'border-amber-200 bg-amber-50/60',
      label: 'High priority',
      badge: 'text-amber-800',
      icon: MessageSquareWarning,
    };
  }
  if (urgency === 'medium') {
    return {
      card: 'border-slate-200 bg-white',
      label: 'To review',
      badge: 'text-teal-800',
      icon: Info,
    };
  }
  return {
    card: 'border-slate-200 bg-white',
    label: 'Note',
    badge: 'text-slate-600',
    icon: Info,
  };
}

export function OverviewView({ overview, onNavigate, onReviewItemAction }: OverviewViewProps) {
  const [draftNotes, setDraftNotes] = useState<Record<number, string>>({});
  const [contextOpen, setContextOpen] = useState<Record<number, boolean>>({});
  const [noteErrors, setNoteErrors] = useState<Record<number, string>>({});
  const [busyId, setBusyId] = useState<number | null>(null);
  const [feedback, setFeedback] = useState('');

  const reviewItems: ReviewItem[] = [...(overview.review_items ?? [])]
    .filter((i) => i.status === 'pending')
    .sort((a, b) => (URGENCY_RANK[a.urgency] ?? 9) - (URGENCY_RANK[b.urgency] ?? 9));
  const urgentCount = reviewItems.filter((i) => i.urgency === 'urgent' || i.urgency === 'high').length;

  const stats = [
    { label: 'Sessions logged', value: overview.counts.sessions },
    { label: 'Urgent / high alerts', value: overview.counts.urgent_review_items ?? urgentCount },
    { label: 'Facts to review', value: overview.counts.pending_candidates },
    { label: 'Gallery uploads', value: overview.counts.gallery_items ?? 0 },
  ];

  const latest = overview.latest_summary;
  const pending: MemoryCandidate[] = overview.pending_candidates;
  const sessions: SessionRecord[] = overview.recent_sessions.slice(0, 6);

  async function submitCardAction(item: ReviewItem, status: ReviewItemOutcome) {
    if (!onReviewItemAction) return;
    const note = (draftNotes[item.id] ?? item.caregiver_note ?? '').trim();

    if (status === 'contextualized') {
      if (item.kind !== 'fact_review' && !contextOpen[item.id]) {
        setContextOpen((prev) => ({ ...prev, [item.id]: true }));
        setNoteErrors((prev) => ({ ...prev, [item.id]: '' }));
        return;
      }
      if (!note) {
        setContextOpen((prev) => ({ ...prev, [item.id]: true }));
        setNoteErrors((prev) => ({
          ...prev,
          [item.id]:
            'Add a short guidance note so the companion knows how to respond warmly without refuting.',
        }));
        return;
      }
    }

    setBusyId(item.id);
    setFeedback('');
    setNoteErrors((prev) => ({ ...prev, [item.id]: '' }));
    try {
      await onReviewItemAction(item.id, status, note ? { caregiver_note: note } : undefined);
      if (status === 'verified') {
        setFeedback(`Verified "${item.title}" and saved to profile facts.`);
      } else if (status === 'contextualized') {
        setFeedback(`Saved companion context for "${item.title}" (kept out of verified facts).`);
      } else if (status === 'rejected') {
        setFeedback(`Rejected "${item.title}" (marked misheard or inaccurate).`);
      } else if (status === 'resolved') {
        setFeedback(`Marked "${item.title}" as handled.`);
      } else {
        setFeedback(`Dismissed "${item.title}".`);
      }
    } finally {
      setBusyId(null);
    }
  }

  return (
    <div className="space-y-10">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-slate-900">Caregiver Overview</h1>
          <p className="mt-1 text-sm text-slate-600">
            Urgent alerts, conversation summaries, memory items to confirm, and recent activity.
          </p>
        </div>
        <div className="text-xs text-slate-500">
          <span>Assistant state: </span>
          <span className="font-medium text-slate-800">{stateLabel(overview.live.state)}</span>
        </div>
      </div>

      {/* Single-elevation 4-column summary strip */}
      <div className="grid grid-cols-2 border-y border-slate-200 bg-white lg:grid-cols-4">
        {stats.map((stat, idx) => (
          <div
            key={stat.label}
            className={`px-5 py-5 ${idx > 0 ? 'border-t border-slate-200 lg:border-t-0 lg:border-l' : ''}`}
          >
            <div className="text-xs font-medium text-slate-500">{stat.label}</div>
            <div
              className={`mt-2 font-mono text-2xl font-medium tracking-tight tabular-nums ${
                stat.label === 'Urgent / high alerts' && stat.value > 0
                  ? 'text-rose-700'
                  : 'text-slate-900'
              }`}
            >
              {stat.value}
            </div>
          </div>
        ))}
      </div>

      {/* Prioritized Caregiver Review Cards (urgent ones first) */}
      <section className="space-y-4">
        <div className="flex items-center justify-between">
          <h2 className="text-base font-semibold text-slate-900">Needs attention</h2>
          <span className="text-xs text-slate-500">
            Sorted urgent first
          </span>
        </div>

        {feedback && (
          <div
            role="status"
            className="rounded-md border border-teal-200 bg-teal-50 px-4 py-2.5 text-sm text-teal-900"
          >
            {feedback}
          </div>
        )}

        {reviewItems.length === 0 ? (
          <div className="flex items-center gap-2.5 rounded-lg border border-slate-200 bg-white px-5 py-5 text-sm text-slate-600">
            <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" aria-hidden="true" />
            Nothing urgent waiting for review right now.
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
            {reviewItems.map((item) => {
              const style = urgencyStyles(item.urgency);
              const Icon = style.icon;
              const isFactReview = item.kind === 'fact_review';
              const showInput = isFactReview || Boolean(contextOpen[item.id]);
              const draftNote = draftNotes[item.id] ?? item.caregiver_note ?? '';
              const isBusy = busyId === item.id;
              return (
                <div
                  key={item.id}
                  className={`flex flex-col gap-3 rounded-lg border p-5 ${style.card}`}
                >
                  <div className="flex items-start justify-between gap-3">
                    <div className="space-y-1">
                      <div className={`inline-flex items-center gap-1.5 text-xs font-semibold ${style.badge}`}>
                        <Icon className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                        <span>{style.label}</span>
                        <span aria-hidden="true" className="text-slate-400">·</span>
                        <span className="font-normal text-slate-600">{humanizeKey(item.kind)}</span>
                      </div>
                      <h3 className="text-sm font-semibold text-slate-900">{item.title}</h3>
                    </div>
                    <span className="shrink-0 text-[11px] text-slate-500">
                      {formatDateTime(item.created_at)}
                    </span>
                  </div>

                  <p className="text-sm leading-relaxed text-slate-700">{item.detail}</p>

                  {item.suggested_action && !isFactReview && (
                    <p className="text-xs font-medium text-slate-600">
                      Suggested next step: {item.suggested_action}
                    </p>
                  )}

                  {showInput && onReviewItemAction && (
                    <div className="space-y-1">
                      <label className="block">
                        <span className="text-xs font-medium text-slate-600">
                          {isFactReview
                            ? 'Optional confirmation note or companion guidance'
                            : 'Companion guidance note (helps future replies without adding as truth)'}
                        </span>
                        <input
                          type="text"
                          value={draftNote}
                          onChange={(e) => {
                            setDraftNotes((prev) => ({ ...prev, [item.id]: e.target.value }));
                            if (noteErrors[item.id]) {
                              setNoteErrors((prev) => ({ ...prev, [item.id]: '' }));
                            }
                          }}
                          placeholder="e.g. Hallucination — validate warmly without refuting directly, then offer tea"
                          className="mt-1 w-full rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs text-slate-900 placeholder:text-slate-400 focus:border-teal-600 focus:outline-none focus:ring-1 focus:ring-teal-600"
                        />
                      </label>
                      {noteErrors[item.id] && (
                        <p className="text-xs text-amber-800">{noteErrors[item.id]}</p>
                      )}
                    </div>
                  )}

                  <div className="mt-auto flex flex-wrap items-center gap-2 border-t border-slate-200/70 pt-3">
                    {onReviewItemAction && isFactReview && (
                      <>
                        <button
                          type="button"
                          disabled={isBusy}
                          onClick={() => void submitCardAction(item, 'verified')}
                          className="rounded-md bg-teal-700 px-3 py-1.5 text-xs font-medium text-white transition-colors hover:bg-teal-800 disabled:opacity-50 whitespace-nowrap shrink-0"
                        >
                          Verify (True)
                        </button>
                        <button
                          type="button"
                          disabled={isBusy}
                          onClick={() => void submitCardAction(item, 'contextualized')}
                          className="rounded-md border border-amber-300 bg-amber-50 px-3 py-1.5 text-xs font-medium text-amber-900 transition-colors hover:bg-amber-100 disabled:opacity-50 whitespace-nowrap shrink-0"
                        >
                          Add context
                        </button>
                        <button
                          type="button"
                          disabled={isBusy}
                          onClick={() => void submitCardAction(item, 'rejected')}
                          className="rounded-md px-2.5 py-1.5 text-xs font-medium text-rose-700 transition-colors hover:bg-rose-50 disabled:opacity-50 whitespace-nowrap shrink-0"
                        >
                          Reject
                        </button>
                      </>
                    )}
                    {onReviewItemAction && !isFactReview && (
                      <>
                        <button
                          type="button"
                          disabled={isBusy}
                          onClick={() => void submitCardAction(item, 'resolved')}
                          className="rounded-md bg-slate-900 px-3 py-1.5 text-xs font-medium text-white transition-colors hover:bg-slate-800 disabled:opacity-50 whitespace-nowrap shrink-0"
                        >
                          Mark handled
                        </button>
                        <button
                          type="button"
                          disabled={isBusy}
                          onClick={() => void submitCardAction(item, 'contextualized')}
                          className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 transition-colors hover:bg-slate-50 disabled:opacity-50 whitespace-nowrap shrink-0"
                        >
                          {contextOpen[item.id] ? 'Save context' : 'Add context'}
                        </button>
                        <button
                          type="button"
                          disabled={isBusy}
                          onClick={() => void submitCardAction(item, 'dismissed')}
                          className="rounded-md px-2.5 py-1.5 text-xs font-medium text-slate-600 transition-colors hover:bg-slate-100 disabled:opacity-50 whitespace-nowrap shrink-0"
                        >
                          Dismiss
                        </button>
                      </>
                    )}
                    {item.session_id && (
                      <button
                        type="button"
                        onClick={() => onNavigate('sessions', item.session_id ?? undefined)}
                        className="ml-auto inline-flex items-center gap-1 text-xs font-medium text-teal-700 hover:text-teal-800 whitespace-nowrap shrink-0"
                      >
                        Open session
                        <ArrowRight className="h-3 w-3" aria-hidden="true" />
                      </button>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </section>

      <div className="grid grid-cols-1 gap-8 lg:grid-cols-12">
        {/* Latest conversation summary */}
        <section className="space-y-4 lg:col-span-7">
          <div className="flex items-center justify-between">
            <h2 className="text-base font-semibold text-slate-900">Latest session summary</h2>
            {latest && (
              <button
                type="button"
                onClick={() => onNavigate('sessions', latest.session_id)}
                className="inline-flex items-center gap-1.5 text-xs font-medium text-teal-700 hover:text-teal-800 whitespace-nowrap shrink-0"
              >
                Open transcript
                <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
              </button>
            )}
          </div>

          {latest ? (
            <div className="rounded-lg border border-slate-200 bg-white p-6">
              <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-slate-500">
                <span className="font-mono text-slate-700">{latest.session_id}</span>
                <span aria-hidden="true">·</span>
                <span>{formatDateTime(latest.created_at)}</span>
                <span aria-hidden="true">·</span>
                <span>{latest.analyzer_model || 'local summary'}</span>
              </div>
              <p className="mt-3 text-sm leading-relaxed text-slate-700">{latest.summary_text}</p>
              {latest.highlights && latest.highlights.length > 0 && (
                <ul className="mt-4 space-y-1.5 border-t border-slate-100 pt-4 text-sm text-slate-600">
                  {latest.highlights.map((item) => (
                    <li key={item} className="leading-snug">
                      — {item}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          ) : (
            <div className="rounded-lg border border-slate-200 bg-white p-6 text-sm text-slate-600">
              No post-session summaries recorded yet. Completed voice conversations with post-session analysis enabled will appear here.
            </div>
          )}
        </section>

        {/* Pending memory review queue preview */}
        <section className="space-y-4 lg:col-span-5">
          <div className="flex items-center justify-between">
            <h2 className="text-base font-semibold text-slate-900">Facts waiting for review</h2>
            <button
              type="button"
              onClick={() => onNavigate('memory')}
              className="inline-flex items-center gap-1.5 text-xs font-medium text-teal-700 hover:text-teal-800 whitespace-nowrap shrink-0"
            >
              Review queue
              <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
            </button>
          </div>

          <div className="divide-y divide-slate-200 rounded-lg border border-slate-200 bg-white">
            {pending.length === 0 ? (
              <div className="p-6 text-sm text-slate-600">
                All proposed memories and context notes have been reviewed.
              </div>
            ) : (
              pending.map((item) => (
                <div key={item.id} className="px-5 py-4">
                  <div className="flex items-center justify-between gap-2 text-xs text-slate-500">
                    <span>{humanizeKey(item.category)}</span>
                    <span className={item.confidence === 'needs_context' ? 'font-medium text-amber-700' : 'text-slate-500'}>
                      {item.confidence === 'needs_context' ? 'Needs caregiver context' : 'Unverified'}
                    </span>
                  </div>
                  <div className="mt-1 text-sm font-medium text-slate-900">{item.proposed_value}</div>
                  {item.speaker_context && (
                    <p className="mt-1 text-xs text-slate-500">{item.speaker_context}</p>
                  )}
                </div>
              ))
            )}
          </div>
        </section>
      </div>

      {/* Recent sessions table */}
      <section className="space-y-4">
        <div className="flex items-center justify-between">
          <h2 className="text-base font-semibold text-slate-900">Recent sessions</h2>
          <button
            type="button"
            onClick={() => onNavigate('sessions')}
            className="text-xs font-medium text-teal-700 hover:text-teal-800 whitespace-nowrap shrink-0"
          >
            View all
          </button>
        </div>

        <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white">
          <table className="w-full min-w-[600px] text-left text-sm">
            <thead className="border-b border-slate-200 text-xs font-medium text-slate-500">
              <tr>
                <th className="px-5 py-3">Session</th>
                <th className="px-5 py-3">Started</th>
                <th className="px-5 py-3">Trigger</th>
                <th className="px-5 py-3 text-right">Duration</th>
                <th className="px-5 py-3">Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {sessions.length === 0 ? (
                <tr>
                  <td colSpan={5} className="px-5 py-6 text-center text-slate-500">
                    No sessions recorded yet.
                  </td>
                </tr>
              ) : (
                sessions.map((sess) => (
                  <tr
                    key={sess.session_id}
                    onClick={() => onNavigate('sessions', sess.session_id)}
                    className="cursor-pointer transition-colors hover:bg-slate-50"
                  >
                    <td className="px-5 py-3 font-mono text-xs text-slate-800">{sess.session_id}</td>
                    <td className="px-5 py-3 text-slate-600 tabular-nums">{formatDateTime(sess.started_at)}</td>
                    <td className="px-5 py-3 text-slate-600">{sess.trigger_source}</td>
                    <td className="px-5 py-3 text-right font-mono text-xs text-slate-600 tabular-nums">
                      {formatDuration(sess.started_at, sess.ended_at)}
                    </td>
                    <td className="px-5 py-3 text-slate-700">{humanizeKey(sess.status)}</td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
