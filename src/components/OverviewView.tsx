import { useState } from 'react';
import {
  AlertTriangle,
  ArrowRight,
  Brain,
  CalendarClock,
  CheckCircle2,
  Info,
  ListChecks,
  MessageSquareWarning,
  Play,
} from 'lucide-react';
import type {
  AssessmentScore,
  CareChecklist,
  CareTier,
  CognitiveGameId,
  MemoryCandidate,
  OverviewPayload,
  ReviewCustomOption,
  ReviewItem,
  SessionRecord,
  ViewId,
} from '../types';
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
  careTier: CareTier;
  scores?: AssessmentScore[];
  checklists?: CareChecklist[];
  onNavigate: (view: ViewId, sessionId?: string) => void;
  onLaunchGame?: (game: CognitiveGameId) => void;
  onToggleChecklistItem?: (checklistId: number, itemId?: string, resetAll?: boolean) => Promise<void>;
  onReviewItemAction?: (
    itemId: number,
    status: ReviewItemOutcome,
    options?: { caregiver_note?: string; fact_value?: string; selected_option_label?: string }
  ) => Promise<void>;
}

const URGENCY_RANK: Record<string, number> = {
  urgent: 0,
  high: 1,
  medium: 2,
  low: 3,
};

const COACH_QUICK_DRILLS: Array<{ id: CognitiveGameId; title: string; subtitle: string }> = [
  { id: 'dual_n_back', title: 'Dual N-Back', subtitle: 'Simultaneous spatial + letter memory' },
  { id: 'stroop', title: 'Stroop Interference', subtitle: 'Ink vs word color reaction cost' },
  { id: 'trail_making', title: 'Trail-Making A / B', subtitle: 'Alternating speed & set shifting' },
  { id: 'go_no_go', title: 'Go / No-Go Sprint', subtitle: 'Impulse control & RT (ms)' },
  { id: 'n_back', title: '1–3 Back Focus', subtitle: 'Continuous stream pattern match' },
  { id: 'number_span', title: 'Number Span', subtitle: 'Forward & backward digit ladder' },
];

function bestScoreLabel(scores: AssessmentScore[], pid: CognitiveGameId, suffix: string): string {
  const rows = scores.filter((s) => s.protocol_id === pid);
  if (!rows.length) return '—';
  if (pid === 'trail_making') {
    const times = rows
      .map((r) => r.metrics.elapsed_s)
      .filter((v): v is number => typeof v === 'number' && Number.isFinite(v));
    return times.length ? `${Math.min(...times).toFixed(1)}s` : '—';
  }
  const vals = rows
    .map((r) =>
      typeof r.metrics.accuracy_pct === 'number'
        ? r.metrics.accuracy_pct
        : typeof r.metrics.max_span === 'number'
          ? r.metrics.max_span
          : r.metrics.score
    )
    .filter((v): v is number => typeof v === 'number' && Number.isFinite(v));
  return vals.length ? `${Math.max(...vals)}${suffix}` : '—';
}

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

function inferItemType(item: ReviewItem): 'fact_candidate' | 'event_claim' | 'observation_concern' | 'follow_up' {
  if (
    item.item_type === 'fact_candidate' ||
    item.item_type === 'event_claim' ||
    item.item_type === 'observation_concern' ||
    item.item_type === 'follow_up'
  ) {
    return item.item_type;
  }
  if (item.kind === 'fact_review') {
    return item.source === 'event_claim_review' ? 'event_claim' : 'fact_candidate';
  }
  if (item.kind === 'concern') return 'observation_concern';
  return 'follow_up';
}

function itemTypeLabel(itemType: string): string {
  switch (itemType) {
    case 'event_claim':
      return 'Event Claim';
    case 'observation_concern':
      return 'Observation / Concern';
    case 'fact_candidate':
      return 'Fact Candidate';
    default:
      return 'Follow-Up';
  }
}

function resolveDefaultOptions(item: ReviewItem, itemType: string): ReviewCustomOption[] {
  if (item.custom_options && item.custom_options.length > 0) {
    return item.custom_options;
  }
  if (itemType === 'event_claim') {
    return [
      { id: 'event_true', label: 'Confirm Event Happened', action_status: 'verified', style: 'primary' },
      {
        id: 'event_hallucination',
        label: 'Flag as Hallucination & Add Context',
        action_status: 'contextualized',
        style: 'amber',
        prefill_note: 'Hallucination / false memory — validate gently without arguing, then redirect warmly.',
      },
    ];
  }
  if (itemType === 'fact_candidate') {
    return [
      { id: 'verify', label: 'Verify (True)', action_status: 'verified', style: 'primary' },
      { id: 'context', label: 'Add Context', action_status: 'contextualized', style: 'amber' },
      { id: 'reject', label: 'Reject', action_status: 'rejected', style: 'danger' },
    ];
  }
  return [
    { id: 'handled', label: 'Mark Handled', action_status: 'resolved', style: 'primary' },
    { id: 'context', label: 'Add Context', action_status: 'contextualized', style: 'neutral' },
    { id: 'dismiss', label: 'Dismiss', action_status: 'dismissed', style: 'neutral' },
  ];
}

function optionButtonClass(style?: string): string {
  switch (style) {
    case 'primary':
      return 'rounded-md bg-teal-700 px-3 py-1.5 text-xs font-medium text-white transition-colors hover:bg-teal-800 disabled:opacity-50 whitespace-nowrap shrink-0';
    case 'amber':
      return 'rounded-md border border-amber-300 bg-amber-50 px-3 py-1.5 text-xs font-medium text-amber-900 transition-colors hover:bg-amber-100 disabled:opacity-50 whitespace-nowrap shrink-0';
    case 'danger':
      return 'rounded-md px-2.5 py-1.5 text-xs font-medium text-rose-700 transition-colors hover:bg-rose-50 disabled:opacity-50 whitespace-nowrap shrink-0';
    default:
      return 'rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 transition-colors hover:bg-slate-50 disabled:opacity-50 whitespace-nowrap shrink-0';
  }
}

export function OverviewView({
  overview,
  careTier,
  scores = [],
  checklists = [],
  onNavigate,
  onLaunchGame,
  onToggleChecklistItem,
  onReviewItemAction,
}: OverviewViewProps) {
  const [draftNotes, setDraftNotes] = useState<Record<number, string>>({});
  const [contextOpen, setContextOpen] = useState<Record<number, boolean>>({});
  const [noteErrors, setNoteErrors] = useState<Record<number, string>>({});
  const [busyId, setBusyId] = useState<number | null>(null);
  const [feedback, setFeedback] = useState('');

  const latest = overview.latest_summary;
  const sessions: SessionRecord[] = overview.recent_sessions.slice(0, 6);
  const dueCheckins = overview.due_checkins ?? [];

  // ================= COACH TIER OVERVIEW =================
  if (careTier === 'coach') {
    const coachStats = [
      { label: 'Cognitive drills logged', value: String(scores.length) },
      { label: 'Dual N-Back best', value: bestScoreLabel(scores, 'dual_n_back', '%') },
      { label: 'Stroop best', value: bestScoreLabel(scores, 'stroop', '%') },
      { label: 'Fastest Trail-Making', value: bestScoreLabel(scores, 'trail_making', '') },
    ];

    return (
      <div className="space-y-10">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
          <div>
            <h1 className="text-2xl font-semibold tracking-tight text-slate-900">
              Coach Performance Overview
            </h1>
            <p className="mt-1 text-sm text-slate-600">
              Direct cognitive drills, personal-best telemetry, and unfiltered feedback. Your profile updates directly by voice.
            </p>
          </div>
          <button
            type="button"
            onClick={() => onNavigate('brain_lab')}
            className="inline-flex items-center gap-1.5 rounded-md bg-teal-700 px-4 py-2 text-xs font-semibold text-white transition-colors hover:bg-teal-800 whitespace-nowrap shrink-0"
          >
            <Brain className="h-3.5 w-3.5" aria-hidden="true" />
            Open Brain Lab
          </button>
        </div>

        <div className="grid grid-cols-2 border-y border-slate-200 bg-white lg:grid-cols-4">
          {coachStats.map((stat, idx) => (
            <div
              key={stat.label}
              className={`px-5 py-5 ${idx > 0 ? 'border-t border-slate-200 lg:border-t-0 lg:border-l' : ''}`}
            >
              <div className="text-xs font-medium text-slate-500">{stat.label}</div>
              <div className="mt-2 font-mono text-2xl font-medium tracking-tight text-slate-900 tabular-nums">
                {stat.value}
              </div>
            </div>
          ))}
        </div>

        <section className="space-y-4">
          <div className="flex items-center justify-between">
            <h2 className="text-base font-semibold text-slate-900">Quick-Launch Cognitive Drills</h2>
            <button
              type="button"
              onClick={() => onNavigate('brain_lab')}
              className="inline-flex items-center gap-1 text-xs font-medium text-teal-700 hover:text-teal-800"
            >
              View full lab &amp; trends
              <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
            </button>
          </div>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {COACH_QUICK_DRILLS.map((drill) => (
              <button
                key={drill.id}
                type="button"
                onClick={() => {
                  if (onLaunchGame) onLaunchGame(drill.id);
                  else onNavigate('brain_lab');
                }}
                className="flex items-center justify-between gap-3 rounded-lg border border-slate-200 bg-white p-4 text-left transition-colors hover:border-teal-600/50 hover:bg-slate-50/70"
              >
                <div>
                  <div className="text-sm font-semibold text-slate-900">{drill.title}</div>
                  <div className="mt-0.5 text-xs text-slate-500">{drill.subtitle}</div>
                </div>
                <Play className="h-4 w-4 shrink-0 text-teal-700" aria-hidden="true" />
              </button>
            ))}
          </div>
        </section>

        <section className="space-y-4">
          <div className="flex items-center justify-between">
            <h2 className="text-base font-semibold text-slate-900">Recent Coach Sessions</h2>
            <button
              type="button"
              onClick={() => onNavigate('sessions')}
              className="text-xs font-medium text-teal-700 hover:text-teal-800"
            >
              View all transcripts
            </button>
          </div>
          {latest && (
            <div className="rounded-lg border border-slate-200 bg-white p-5">
              <div className="flex flex-wrap items-center gap-x-2 text-xs text-slate-500">
                <span className="font-mono text-slate-700">{latest.session_id}</span>
                <span>·</span>
                <span>{formatDateTime(latest.created_at)}</span>
              </div>
              <p className="mt-2 text-sm leading-relaxed text-slate-700">{latest.summary_text}</p>
            </div>
          )}
          <div className="no-scrollbar overflow-x-auto rounded-lg border border-slate-200 bg-white">
            <table className="w-full min-w-[540px] text-left text-sm">
              <thead className="border-b border-slate-200 text-xs font-medium text-slate-500">
                <tr>
                  <th className="px-5 py-3">Session</th>
                  <th className="px-5 py-3">Started</th>
                  <th className="px-5 py-3 text-right">Duration</th>
                  <th className="px-5 py-3">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {sessions.length === 0 ? (
                  <tr>
                    <td colSpan={4} className="px-5 py-6 text-center text-slate-500">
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

  // ================= HELPER TIER OVERVIEW =================
  if (careTier === 'helper') {
    const helperStats = [
      { label: 'Active checklists', value: checklists.length },
      { label: 'Reminders scheduled', value: overview.counts.due_checkins ?? dueCheckins.length },
      { label: 'Saved preferences', value: overview.counts.verified_facts },
      { label: 'Sessions logged', value: overview.counts.sessions },
    ];

    return (
      <div className="space-y-10">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
          <div>
            <h1 className="text-2xl font-semibold tracking-tight text-slate-900">
              Daily Organization Overview
            </h1>
            <p className="mt-1 text-sm text-slate-600">
              Active checklists, upcoming reminders, and direct self-managed preferences with zero nagging.
            </p>
          </div>
          <button
            type="button"
            onClick={() => onNavigate('calendar')}
            className="inline-flex items-center gap-1.5 rounded-md bg-teal-700 px-4 py-2 text-xs font-semibold text-white transition-colors hover:bg-teal-800 whitespace-nowrap shrink-0"
          >
            <ListChecks className="h-3.5 w-3.5" aria-hidden="true" />
            Manage Agenda &amp; Checklists
          </button>
        </div>

        <div className="grid grid-cols-2 border-y border-slate-200 bg-white lg:grid-cols-4">
          {helperStats.map((stat, idx) => (
            <div
              key={stat.label}
              className={`px-5 py-5 ${idx > 0 ? 'border-t border-slate-200 lg:border-t-0 lg:border-l' : ''}`}
            >
              <div className="text-xs font-medium text-slate-500">{stat.label}</div>
              <div className="mt-2 font-mono text-2xl font-medium tracking-tight text-slate-900 tabular-nums">
                {stat.value}
              </div>
            </div>
          ))}
        </div>

        {/* Interactive Today's Checklists */}
        <section className="space-y-4">
          <div className="flex items-center justify-between">
            <h2 className="text-base font-semibold text-slate-900">Today’s Checklists</h2>
            <button
              type="button"
              onClick={() => onNavigate('calendar')}
              className="inline-flex items-center gap-1 text-xs font-medium text-teal-700 hover:text-teal-800"
            >
              Edit checklists
              <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
            </button>
          </div>
          {checklists.length === 0 ? (
            <div className="rounded-lg border border-slate-200 bg-white p-5 text-sm text-slate-600">
              No checklists yet. Create one in Agenda &amp; Checklists.
            </div>
          ) : (
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
              {checklists.map((chk) => {
                const done = chk.items.filter((i) => i.checked).length;
                return (
                  <div key={chk.id} className="rounded-lg border border-slate-200 bg-white p-5 space-y-3">
                    <div className="flex items-baseline justify-between gap-2">
                      <h3 className="text-sm font-semibold text-slate-900">{chk.title}</h3>
                      <span className="font-mono text-xs text-slate-500 tabular-nums">
                        {done}/{chk.items.length}
                      </span>
                    </div>
                    <div className="divide-y divide-slate-100 border-t border-slate-100">
                      {chk.items.map((item) => (
                        <label
                          key={item.id}
                          className="flex cursor-pointer items-center gap-3 py-2 text-sm text-slate-800"
                        >
                          <input
                            type="checkbox"
                            checked={item.checked}
                            onChange={() => void onToggleChecklistItem?.(chk.id, item.id, false)}
                            className="h-4 w-4 rounded border-slate-300 text-teal-700 focus:ring-teal-600"
                          />
                          <span className={item.checked ? 'text-slate-400 line-through' : ''}>
                            {item.label}
                          </span>
                        </label>
                      ))}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </section>

        {dueCheckins.length > 0 && (
          <section className="space-y-3">
            <div className="flex items-center justify-between">
              <h2 className="text-base font-semibold text-slate-900">Upcoming Personal Reminders</h2>
              <button
                type="button"
                onClick={() => onNavigate('calendar')}
                className="text-xs font-medium text-teal-700 hover:text-teal-800"
              >
                Open agenda
              </button>
            </div>
            <div className="divide-y divide-slate-200 rounded-lg border border-slate-200 bg-white">
              {dueCheckins.slice(0, 4).map((chk) => (
                <div key={chk.id} className="flex flex-col gap-1 px-5 py-3.5 sm:flex-row sm:items-center sm:justify-between">
                  <div>
                    <div className="text-sm font-medium text-slate-900">{chk.title}</div>
                    {chk.prompt_note && <div className="text-xs text-slate-600">{chk.prompt_note}</div>}
                  </div>
                  <div className="font-mono text-xs text-slate-500 tabular-nums shrink-0">
                    {formatDateTime(chk.scheduled_at)}
                  </div>
                </div>
              ))}
            </div>
          </section>
        )}

        <section className="space-y-4">
          <div className="flex items-center justify-between">
            <h2 className="text-base font-semibold text-slate-900">Recent Sessions</h2>
            <button
              type="button"
              onClick={() => onNavigate('sessions')}
              className="text-xs font-medium text-teal-700 hover:text-teal-800"
            >
              View all
            </button>
          </div>
          <div className="no-scrollbar overflow-x-auto rounded-lg border border-slate-200 bg-white">
            <table className="w-full min-w-[540px] text-left text-sm">
              <thead className="border-b border-slate-200 text-xs font-medium text-slate-500">
                <tr>
                  <th className="px-5 py-3">Session</th>
                  <th className="px-5 py-3">Started</th>
                  <th className="px-5 py-3 text-right">Duration</th>
                  <th className="px-5 py-3">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {sessions.length === 0 ? (
                  <tr>
                    <td colSpan={4} className="px-5 py-6 text-center text-slate-500">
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

  // ================= CARETAKER TIER OVERVIEW =================
  const reviewItems: ReviewItem[] = [...(overview.review_items ?? [])]
    .filter((i) => i.status === 'pending')
    .sort((a, b) => (URGENCY_RANK[a.urgency] ?? 9) - (URGENCY_RANK[b.urgency] ?? 9));
  const urgentCount = reviewItems.filter((i) => i.urgency === 'urgent' || i.urgency === 'high').length;

  const stats = [
    { label: 'Sessions logged', value: overview.counts.sessions },
    { label: 'Urgent / high alerts', value: overview.counts.urgent_review_items ?? urgentCount },
    { label: 'Personalization queue', value: overview.counts.pending_candidates },
    { label: 'Scheduled check-ins due', value: overview.counts.due_checkins ?? dueCheckins.length },
  ];

  const pending: MemoryCandidate[] = overview.pending_candidates;

  async function submitDynamicOption(item: ReviewItem, option: ReviewCustomOption) {
    if (!onReviewItemAction) return;
    const status = (option.action_status as ReviewItemOutcome) || 'acknowledged';
    const currentNote = (draftNotes[item.id] ?? item.caregiver_note ?? '').trim();

    if (option.prefill_note && !currentNote && !contextOpen[item.id]) {
      setDraftNotes((prev) => ({ ...prev, [item.id]: option.prefill_note ?? '' }));
      setContextOpen((prev) => ({ ...prev, [item.id]: true }));
      setNoteErrors((prev) => ({ ...prev, [item.id]: '' }));
      return;
    }

    if (status === 'contextualized' && !currentNote && !option.label) {
      setContextOpen((prev) => ({ ...prev, [item.id]: true }));
      setNoteErrors((prev) => ({
        ...prev,
        [item.id]: 'Add a brief guidance note so the companion knows how to respond warmly.',
      }));
      return;
    }

    setBusyId(item.id);
    setFeedback('');
    setNoteErrors((prev) => ({ ...prev, [item.id]: '' }));
    try {
      await onReviewItemAction(item.id, status, {
        caregiver_note: currentNote || option.prefill_note || '',
        selected_option_label: option.label,
      });
      if (status === 'verified') {
        setFeedback(`Verified "${item.title}" (${option.label}) and saved to Personalization.`);
      } else if (status === 'contextualized') {
        setFeedback(`Saved companion guidance for "${item.title}" (${option.label}).`);
      } else if (status === 'rejected') {
        setFeedback(`Rejected "${item.title}" (marked misheard or inaccurate).`);
      } else {
        setFeedback(`Recorded "${option.label}" for "${item.title}".`);
      }
    } finally {
      setBusyId(null);
    }
  }

  return (
    <div className="space-y-10">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-slate-900">
            Caregiver Overview
          </h1>
          <p className="mt-1 text-sm text-slate-600">
            Prioritized alerts, personalization guardrails, daily routine checklists, Brain Lab drills, and proactive check-ins.
          </p>
        </div>
        <div className="text-xs text-slate-500">
          <span>Companion status: </span>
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

      {/* Dynamic Review Containers (urgent first) */}
      <section className="space-y-4">
        <div className="flex items-center justify-between">
          <h2 className="text-base font-semibold text-slate-900">Dynamic Caregiver Review</h2>
          <span className="text-xs text-slate-500">Sorted urgent first</span>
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
              const itemType = inferItemType(item);
              const options = resolveDefaultOptions(item, itemType);
              const showInput =
                itemType === 'fact_candidate' ||
                itemType === 'event_claim' ||
                Boolean(contextOpen[item.id]);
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
                        <span className="font-normal text-slate-600">{itemTypeLabel(itemType)}</span>
                      </div>
                      <h3 className="text-sm font-semibold text-slate-900">{item.title}</h3>
                    </div>
                    <span className="shrink-0 text-[11px] text-slate-500">
                      {formatDateTime(item.created_at)}
                    </span>
                  </div>

                  <p className="text-sm leading-relaxed text-slate-700">{item.detail}</p>

                  {item.follow_up_question && (
                    <p className="rounded-md border border-slate-200/80 bg-white/80 px-3 py-2 text-xs font-medium leading-relaxed text-slate-800">
                      {item.follow_up_question}
                    </p>
                  )}

                  {showInput && onReviewItemAction && (
                    <div className="space-y-1">
                      <label className="block">
                        <span className="text-xs font-medium text-slate-600">
                          {itemType === 'event_claim'
                            ? 'Event verification / hallucination response guidance'
                            : 'Companion guidance note'}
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
                          placeholder="e.g. Hallucination — validate warmly without arguing, then offer tea"
                          className="mt-1 w-full rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs text-slate-900 placeholder:text-slate-400 focus:border-teal-600 focus:outline-none focus:ring-1 focus:ring-teal-600"
                        />
                      </label>
                      {noteErrors[item.id] && (
                        <p className="text-xs text-amber-800">{noteErrors[item.id]}</p>
                      )}
                    </div>
                  )}

                  <div className="mt-auto flex flex-wrap items-center gap-2 border-t border-slate-200/70 pt-3">
                    {onReviewItemAction &&
                      options.map((opt) => (
                        <button
                          key={opt.id}
                          type="button"
                          disabled={isBusy}
                          onClick={() => void submitDynamicOption(item, opt)}
                          className={optionButtonClass(opt.style)}
                        >
                          {opt.label}
                        </button>
                      ))}
                    {onReviewItemAction && !showInput && (
                      <button
                        type="button"
                        onClick={() => setContextOpen((prev) => ({ ...prev, [item.id]: true }))}
                        className="rounded-md px-2 py-1 text-xs text-slate-600 hover:bg-slate-100 whitespace-nowrap shrink-0"
                      >
                        Add note
                      </button>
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

      {/* Upcoming Calendar Check-Ins & Caregiver Instructions */}
      {dueCheckins.length > 0 && (
        <section className="space-y-3">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <CalendarClock className="h-4 w-4 text-teal-700" aria-hidden="true" />
              <h2 className="text-base font-semibold text-slate-900">
                Active Calendar Check-Ins &amp; Companion Instructions
              </h2>
            </div>
            <button
              type="button"
              onClick={() => onNavigate('calendar')}
              className="inline-flex items-center gap-1 text-xs font-medium text-teal-700 hover:text-teal-800"
            >
              Manage calendar
              <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
            </button>
          </div>
          <div className="divide-y divide-slate-200 rounded-lg border border-slate-200 bg-white">
            {dueCheckins.slice(0, 4).map((chk) => (
              <div key={chk.id} className="flex flex-col gap-1 px-5 py-3.5 sm:flex-row sm:items-center sm:justify-between">
                <div>
                  <div className="text-sm font-medium text-slate-900">{chk.title}</div>
                  {chk.prompt_note && (
                    <div className="text-xs text-slate-600">{chk.prompt_note}</div>
                  )}
                </div>
                <div className="font-mono text-xs text-slate-500 tabular-nums shrink-0">
                  {humanizeKey(chk.category)} · {formatDateTime(chk.scheduled_at)}
                </div>
              </div>
            ))}
          </div>
        </section>
      )}

      {/* Daily Routine Checklists (from Helper) */}
      <section className="space-y-4">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <ListChecks className="h-4 w-4 text-teal-700" aria-hidden="true" />
            <h2 className="text-base font-semibold text-slate-900">Today’s Routine Checklists</h2>
          </div>
          <button
            type="button"
            onClick={() => onNavigate('calendar')}
            className="inline-flex items-center gap-1 text-xs font-medium text-teal-700 hover:text-teal-800 whitespace-nowrap shrink-0"
          >
            Manage checklists
            <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
          </button>
        </div>
        {checklists.length === 0 ? (
          <div className="rounded-lg border border-slate-200 bg-white p-5 text-sm text-slate-600">
            No routine checklists set yet. Create one in Calendar &amp; Checklists.
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            {checklists.map((chk) => {
              const done = chk.items.filter((i) => i.checked).length;
              return (
                <div key={chk.id} className="rounded-lg border border-slate-200 bg-white p-5 space-y-3">
                  <div className="flex items-baseline justify-between gap-2">
                    <h3 className="text-sm font-semibold text-slate-900">{chk.title}</h3>
                    <span className="font-mono text-xs text-slate-500 tabular-nums">
                      {done}/{chk.items.length}
                    </span>
                  </div>
                  <div className="divide-y divide-slate-100 border-t border-slate-100">
                    {chk.items.map((item) => (
                      <label
                        key={item.id}
                        className="flex cursor-pointer items-center gap-3 py-2 text-sm text-slate-800"
                      >
                        <input
                          type="checkbox"
                          checked={item.checked}
                          onChange={() => void onToggleChecklistItem?.(chk.id, item.id, false)}
                          className="h-4 w-4 rounded border-slate-300 text-teal-700 focus:ring-teal-600"
                        />
                        <span className={item.checked ? 'text-slate-400 line-through' : ''}>
                          {item.label}
                        </span>
                      </label>
                    ))}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </section>

      {/* Cognitive Drills & Brain Lab (from Coach) */}
      <section className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <Brain className="h-4 w-4 text-teal-700" aria-hidden="true" />
            <h2 className="text-base font-semibold text-slate-900">Brain Lab &amp; Cognitive Drills</h2>
          </div>
          <div className="flex items-center gap-4 text-xs text-slate-500">
            <span>
              Dual N-Back best:{' '}
              <strong className="font-mono text-slate-900 tabular-nums">
                {bestScoreLabel(scores, 'dual_n_back', '%')}
              </strong>
            </span>
            <span>
              Stroop best:{' '}
              <strong className="font-mono text-slate-900 tabular-nums">
                {bestScoreLabel(scores, 'stroop', '%')}
              </strong>
            </span>
            <button
              type="button"
              onClick={() => onNavigate('brain_lab')}
              className="inline-flex items-center gap-1 text-xs font-medium text-teal-700 hover:text-teal-800 whitespace-nowrap shrink-0"
            >
              Open Brain Lab
              <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
            </button>
          </div>
        </div>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {COACH_QUICK_DRILLS.map((drill) => (
            <button
              key={drill.id}
              type="button"
              onClick={() => {
                if (onLaunchGame) onLaunchGame(drill.id);
                else onNavigate('brain_lab');
              }}
              className="flex items-center justify-between gap-3 rounded-lg border border-slate-200 bg-white p-4 text-left transition-colors hover:border-teal-600/50 hover:bg-slate-50/70"
            >
              <div>
                <div className="text-sm font-semibold text-slate-900">{drill.title}</div>
                <div className="mt-0.5 text-xs text-slate-500">{drill.subtitle}</div>
              </div>
              <Play className="h-4 w-4 shrink-0 text-teal-700" aria-hidden="true" />
            </button>
          ))}
        </div>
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

        {/* Pending Personalization review queue preview */}
        <section className="space-y-4 lg:col-span-5">
          <div className="flex items-center justify-between">
            <h2 className="text-base font-semibold text-slate-900">Personalization review queue</h2>
            <button
              type="button"
              onClick={() => onNavigate('personalization')}
              className="inline-flex items-center gap-1.5 text-xs font-medium text-teal-700 hover:text-teal-800 whitespace-nowrap shrink-0"
            >
              Open Personalization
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

        <div className="no-scrollbar overflow-x-auto rounded-lg border border-slate-200 bg-white">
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
