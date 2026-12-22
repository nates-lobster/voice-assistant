import { useMemo, useState } from 'react';
import { Search } from 'lucide-react';
import type { SessionDetail, SessionRecord } from '../types';
import { formatDateTime, formatDuration, humanizeKey } from '../lib/format';

interface SessionsViewProps {
  sessions: SessionRecord[];
  selectedSessionId: string | null;
  detail: SessionDetail | null;
  loadingDetail: boolean;
  onSelectSession: (sessionId: string) => void;
}

export function SessionsView({
  sessions,
  selectedSessionId,
  detail,
  loadingDetail,
  onSelectSession,
}: SessionsViewProps) {
  const [query, setQuery] = useState('');

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return sessions;
    return sessions.filter(
      (s) =>
        s.session_id.toLowerCase().includes(q) ||
        s.trigger_source.toLowerCase().includes(q) ||
        (s.summary?.summary_text ?? '').toLowerCase().includes(q)
    );
  }, [sessions, query]);

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight text-slate-900">Sessions & Transcripts</h1>
        <p className="mt-1 text-sm text-slate-600">
          Review observational summaries, logged check-ins, and full conversation transcripts stored locally.
        </p>
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        {/* Session list column */}
        <div className="space-y-3 lg:col-span-4">
          <div className="relative">
            <Search
              className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400"
              aria-hidden="true"
            />
            <input
              type="search"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search sessions or summaries"
              className="w-full rounded-md border border-slate-300 bg-white py-2 pl-9 pr-3 text-sm text-slate-900 placeholder:text-slate-400 focus:border-teal-600 focus:outline-none focus:ring-1 focus:ring-teal-600"
            />
          </div>

          <div className="divide-y divide-slate-200 overflow-hidden rounded-lg border border-slate-200 bg-white">
            {filtered.length === 0 ? (
              <div className="px-4 py-8 text-center text-sm text-slate-500">
                No sessions match your search.
              </div>
            ) : (
              filtered.map((sess) => {
                const active = sess.session_id === selectedSessionId;
                return (
                  <button
                    key={sess.session_id}
                    type="button"
                    onClick={() => onSelectSession(sess.session_id)}
                    className={`w-full px-4 py-3.5 text-left transition-colors ${
                      active ? 'bg-teal-50/70' : 'hover:bg-slate-50'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2 text-xs">
                      <span className="font-mono font-medium text-slate-900">{sess.session_id}</span>
                      <span className="font-mono text-slate-500 tabular-nums">
                        {formatDuration(sess.started_at, sess.ended_at)}
                      </span>
                    </div>
                    <div className="mt-1 text-xs text-slate-500">
                      {formatDateTime(sess.started_at)} · {sess.trigger_source}
                    </div>
                    {sess.summary && (
                      <p className="mt-1.5 line-clamp-2 text-xs text-slate-600">
                        {sess.summary.summary_text}
                      </p>
                    )}
                  </button>
                );
              })
            )}
          </div>
        </div>

        {/* Detail reader column */}
        <div className="lg:col-span-8">
          {loadingDetail ? (
            <div className="rounded-lg border border-slate-200 bg-white p-8 text-sm text-slate-500">
              Loading session transcript…
            </div>
          ) : !detail ? (
            <div className="rounded-lg border border-slate-200 bg-white p-8 text-sm text-slate-500">
              Select a session on the left to inspect its summary and transcript.
            </div>
          ) : (
            <div className="space-y-6 rounded-lg border border-slate-200 bg-white p-6">
              <div className="border-b border-slate-200 pb-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h2 className="font-mono text-base font-medium text-slate-900">
                    {detail.session.session_id}
                  </h2>
                  <span className="text-xs font-medium text-slate-600">
                    {humanizeKey(detail.session.status)}
                  </span>
                </div>
                <div className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-slate-500">
                  <span>{formatDateTime(detail.session.started_at)}</span>
                  <span aria-hidden="true">·</span>
                  <span>{detail.session.trigger_source}</span>
                  <span aria-hidden="true">·</span>
                  <span>{formatDuration(detail.session.started_at, detail.session.ended_at)}</span>
                </div>
              </div>

              {detail.summary && (
                <div className="space-y-2 border-b border-slate-100 pb-5">
                  <h3 className="text-sm font-semibold text-slate-900">Post-session summary</h3>
                  <p className="text-sm leading-relaxed text-slate-700">{detail.summary.summary_text}</p>
                </div>
              )}

              {detail.checkins.length > 0 && (
                <div className="space-y-2 border-b border-slate-100 pb-5">
                  <h3 className="text-sm font-semibold text-slate-900">Logged check-ins</h3>
                  <div className="divide-y divide-slate-100">
                    {detail.checkins.map((ci) => (
                      <div key={ci.id} className="py-2.5 text-sm">
                        <div className="text-xs text-slate-500">
                          {humanizeKey(ci.category)} · {ci.question_label}
                        </div>
                        <div className="mt-0.5 text-slate-900">{ci.response_text}</div>
                        {ci.notes && <div className="mt-0.5 text-xs text-slate-500">{ci.notes}</div>}
                      </div>
                    ))}
                  </div>
                </div>
              )}

              <div className="space-y-3">
                <h3 className="text-sm font-semibold text-slate-900">Transcript</h3>
                {detail.turns.length === 0 ? (
                  <p className="text-sm text-slate-500">No transcript turns recorded for this session.</p>
                ) : (
                  <div className="space-y-3">
                    {detail.turns.map((turn, idx) => {
                      const isUser = turn.role.toLowerCase() === 'user';
                      return (
                        <div
                          key={`${turn.timestamp}-${idx}`}
                          className={`rounded-md px-4 py-3 ${
                            isUser ? 'bg-slate-50' : 'bg-white border border-slate-200'
                          }`}
                        >
                          <div className="flex items-center justify-between gap-2 text-xs text-slate-500">
                            <span className="font-medium text-slate-700">
                              {isUser ? 'Speaker' : 'Assistant'}
                            </span>
                            <span className="font-mono tabular-nums">{formatDateTime(turn.timestamp)}</span>
                          </div>
                          <p className="mt-1 text-sm leading-relaxed text-slate-800">{turn.text}</p>
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
