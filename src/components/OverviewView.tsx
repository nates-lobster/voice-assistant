import { ArrowRight } from 'lucide-react';
import type { MemoryCandidate, OverviewPayload, SessionRecord, ViewId } from '../types';
import { formatDateTime, formatDuration, humanizeKey, stateLabel } from '../lib/format';

interface OverviewViewProps {
  overview: OverviewPayload;
  onNavigate: (view: ViewId, sessionId?: string) => void;
}

export function OverviewView({ overview, onNavigate }: OverviewViewProps) {
  const stats = [
    { label: 'Sessions logged', value: overview.counts.sessions },
    { label: 'Pending review', value: overview.counts.pending_candidates },
    { label: 'Verified profile facts', value: overview.counts.verified_facts },
    { label: 'Assessment scores', value: overview.counts.assessment_scores },
  ];

  const latest = overview.latest_summary;
  const pending: MemoryCandidate[] = overview.pending_candidates;
  const sessions: SessionRecord[] = overview.recent_sessions.slice(0, 6);

  return (
    <div className="space-y-10">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-slate-900">Caregiver Overview</h1>
          <p className="mt-1 text-sm text-slate-600">
            Non-diagnostic observational summaries, unverified memory notes, and longitudinal activity records.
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
            <div className="mt-2 font-mono text-2xl font-medium tracking-tight text-slate-900 tabular-nums">
              {stat.value}
            </div>
          </div>
        ))}
      </div>

      <div className="grid grid-cols-1 gap-8 lg:grid-cols-12">
        {/* Latest observational summary */}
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
            <h2 className="text-base font-semibold text-slate-900">Waiting for review</h2>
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
