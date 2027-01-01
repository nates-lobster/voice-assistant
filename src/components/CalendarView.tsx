import { useMemo, useState } from 'react';
import {
  Calendar as CalendarIcon,
  Check,
  ChevronLeft,
  ChevronRight,
  Clock,
  ListChecks,
  MonitorSmartphone,
  Phone,
  RotateCcw,
  Sparkles,
  Trash2,
  Video,
} from 'lucide-react';
import type {
  CalendarResponse,
  CareChecklist,
  CareTier,
  ScheduledCheckin,
  ViewId,
} from '../types';
import { formatDateTime, humanizeKey } from '../lib/format';

interface CalendarViewProps {
  calendar: CalendarResponse;
  selectedDate: string;
  careTier: CareTier;
  checklists: CareChecklist[];
  onSelectDate: (date: string) => void;
  onAddCheckin: (payload: {
    title: string;
    scheduled_at: string;
    recurrence: string;
    prompt_note: string;
    category: string;
    priority: string;
  }) => Promise<void>;
  onUpdateCheckin: (checkinId: number, status: 'scheduled' | 'completed' | 'skipped') => Promise<void>;
  onDeleteCheckin: (checkinId: number) => Promise<void>;
  onAutoAdjust: () => Promise<{ adjusted_count: number; preferred_hour?: number | null; rationale?: string }>;
  onSeedChecklists: () => Promise<void>;
  onUpsertChecklist: (payload: {
    title: string;
    trigger_hint?: string;
    items: Array<{ id: string; label: string; checked: boolean }>;
    tier?: CareTier;
  }) => Promise<void>;
  onToggleChecklistItem: (checklistId: number, itemId?: string, resetAll?: boolean) => Promise<void>;
  onDeleteChecklist: (checklistId: number) => Promise<void>;
  onShowChecklistOnTablet: (checklist: CareChecklist) => void;
  onTriggerCallPreview: (mode: 'voice' | 'video', caller: string) => void;
  onNavigate: (view: ViewId, sessionId?: string) => void;
}

function shiftDate(isoDate: string, deltaDays: number): string {
  const d = new Date(`${isoDate}T12:00:00Z`);
  d.setUTCDate(d.getUTCDate() + deltaDays);
  return d.toISOString().slice(0, 10);
}

function extractTimeLabel(isoStr: string): string {
  if (!isoStr) return 'Flexible';
  const d = new Date(isoStr);
  if (Number.isNaN(d.getTime())) return isoStr.slice(11, 16) || 'Scheduled';
  return d.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
}

interface TimelineEntry {
  id: string;
  sortKey: string;
  timeLabel: string;
  kind: 'planned_checkin' | 'scheduled_job' | 'actual_session';
  title: string;
  subtitle: string;
  note?: string;
  statusLabel: string;
  autoReason?: string;
  checkin?: ScheduledCheckin;
  sessionId?: string;
}

export function CalendarView({
  calendar,
  selectedDate,
  careTier,
  checklists,
  onSelectDate,
  onAddCheckin,
  onUpdateCheckin,
  onDeleteCheckin,
  onAutoAdjust,
  onSeedChecklists,
  onUpsertChecklist,
  onToggleChecklistItem,
  onDeleteChecklist,
  onShowChecklistOnTablet,
  onTriggerCallPreview,
  onNavigate,
}: CalendarViewProps) {
  const [title, setTitle] = useState('');
  const [category, setCategory] = useState<'checkin' | 'question' | 'concern' | 'instruction' | 'call'>('checkin');
  const [timeStr, setTimeStr] = useState('14:00');
  const [recurrence, setRecurrence] = useState<'once' | 'daily' | 'routine_auto' | 'weekly'>('routine_auto');
  const [priority, setPriority] = useState<'urgent' | 'high' | 'medium' | 'low'>('medium');
  const [promptNote, setPromptNote] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [adjusting, setAdjusting] = useState(false);
  const [feedback, setFeedback] = useState('');
  const [callerName, setCallerName] = useState('Maya (Family)');

  const [newChecklistTitle, setNewChecklistTitle] = useState('');
  const [newChecklistTrigger, setNewChecklistTrigger] = useState('');
  const [newChecklistItemsText, setNewChecklistItemsText] = useState('');
  const [savingChecklist, setSavingChecklist] = useState(false);

  const timelineEntries: TimelineEntry[] = useMemo(() => {
    const rows: TimelineEntry[] = [];

    for (const chk of calendar.scheduled_checkins) {
      const sortHour = chk.scheduled_at.includes('T')
        ? chk.scheduled_at.split('T')[1].slice(0, 5)
        : '09:00';
      rows.push({
        id: `chk-${chk.id}`,
        sortKey: sortHour,
        timeLabel: extractTimeLabel(chk.scheduled_at),
        kind: 'planned_checkin',
        title: chk.title,
        subtitle: `${humanizeKey(chk.category)} · ${humanizeKey(chk.recurrence)} · ${humanizeKey(chk.priority)} priority`,
        note: chk.prompt_note,
        statusLabel: humanizeKey(chk.status),
        autoReason: chk.auto_adjusted ? chk.auto_reason : undefined,
        checkin: chk,
      });
    }

    for (const job of calendar.scheduled_jobs) {
      const sortHour = job.run_at.includes('T') ? job.run_at.split('T')[1].slice(0, 5) : '12:00';
      rows.push({
        id: `job-${job.job_id}`,
        sortKey: sortHour,
        timeLabel: extractTimeLabel(job.run_at),
        kind: 'scheduled_job',
        title: `${humanizeKey(job.task_type)}${job.protocol_id ? ` (${humanizeKey(job.protocol_id)})` : ''}`,
        subtitle: 'Proactive system schedule rule',
        statusLabel: humanizeKey(job.status),
      });
    }

    for (const sess of calendar.sessions_on_date) {
      const sortHour = sess.started_at.includes('T')
        ? sess.started_at.split('T')[1].slice(0, 5)
        : '15:00';
      rows.push({
        id: `sess-${sess.session_id}`,
        sortKey: sortHour,
        timeLabel: extractTimeLabel(sess.started_at),
        kind: 'actual_session',
        title: `Voice conversation (${sess.session_id})`,
        subtitle: `Trigger: ${sess.trigger_source}`,
        note: sess.summary?.summary_text,
        statusLabel: humanizeKey(sess.status),
        sessionId: sess.session_id,
      });
    }

    return rows.sort((a, b) => a.sortKey.localeCompare(b.sortKey));
  }, [calendar]);

  const maxFreq = Math.max(
    1,
    ...calendar.frequency_14d.map((d) => d.sessions + d.checkins_scheduled)
  );

  async function handleCreateCheckin(e: React.FormEvent) {
    e.preventDefault();
    if (!title.trim()) return;
    setSubmitting(true);
    setFeedback('');
    try {
      const scheduledAt = `${selectedDate}T${timeStr || '14:00'}:00`;
      await onAddCheckin({
        title: title.trim(),
        scheduled_at: scheduledAt,
        recurrence,
        prompt_note: promptNote.trim(),
        category,
        priority,
      });
      setTitle('');
      setPromptNote('');
      setFeedback('Added to calendar and queued for the companion.');
    } finally {
      setSubmitting(false);
    }
  }

  async function handleAutoAdjust() {
    setAdjusting(true);
    setFeedback('');
    try {
      const res = await onAutoAdjust();
      if (res.adjusted_count > 0) {
        setFeedback(
          `Adjusted ${res.adjusted_count} recurring check-in${res.adjusted_count === 1 ? '' : 's'} toward preferred routine hour (${String(res.preferred_hour ?? 9).padStart(2, '0')}:00).`
        );
      } else {
        setFeedback(res.rationale || 'Existing check-ins already align well with recent routine activity.');
      }
    } finally {
      setAdjusting(false);
    }
  }

  async function handleCreateChecklist(e: React.FormEvent) {
    e.preventDefault();
    const lines = newChecklistItemsText
      .split('\n')
      .map((l) => l.trim())
      .filter(Boolean);
    if (!newChecklistTitle.trim() || lines.length === 0) return;
    setSavingChecklist(true);
    try {
      await onUpsertChecklist({
        title: newChecklistTitle.trim(),
        trigger_hint: newChecklistTrigger.trim(),
        items: lines.map((label, idx) => ({
          id: `item_${Date.now()}_${idx}`,
          label,
          checked: false,
        })),
        tier: careTier,
      });
      setNewChecklistTitle('');
      setNewChecklistTrigger('');
      setNewChecklistItemsText('');
      setFeedback('Saved checklist for companion and tablet view.');
    } finally {
      setSavingChecklist(false);
    }
  }

  return (
    <div className="space-y-10">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-slate-900">
            {careTier === 'helper' ? 'Agenda & Routine Checklists' : 'Calendar, Checklists & Check-In Manager'}
          </h1>
          <p className="mt-1 max-w-3xl text-sm text-slate-600">
            {careTier === 'helper'
              ? 'Manage your daily reminders, interactive checklists, and routine schedule.'
              : 'Review scheduled check-ins alongside actual conversations, manage interactive daily checklists, adjust proactive timing around daily routines, and leave questions, concerns, or instructions for the companion.'}
          </p>
        </div>

        <button
          type="button"
          onClick={() => void handleAutoAdjust()}
          disabled={adjusting}
          className="inline-flex items-center gap-1.5 rounded-md border border-teal-300 bg-teal-50 px-3.5 py-2 text-xs font-medium text-teal-900 transition-colors hover:bg-teal-100 disabled:opacity-50 whitespace-nowrap shrink-0"
        >
          <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
          {adjusting ? 'Adjusting…' : 'Auto-Adjust to Routine'}
        </button>
      </div>

      {feedback && (
        <div
          role="status"
          className="rounded-md border border-teal-200 bg-teal-50 px-4 py-2.5 text-sm text-teal-900"
        >
          {feedback}
        </div>
      )}

      {/* 14-Day Interaction Frequency Chart */}
      <section className="rounded-lg border border-slate-200 bg-white p-6">
        <div className="flex flex-wrap items-baseline justify-between gap-4">
          <div>
            <h2 className="text-base font-semibold text-slate-900">14-Day Interaction Frequency</h2>
            <p className="text-xs text-slate-500">
              Completed sessions (teal) and scheduled check-ins (slate) · Click any day to inspect its timeline
            </p>
          </div>
          <div className="flex items-center gap-4 text-xs text-slate-600">
            <span>
              Last 7 days:{' '}
              <strong className="font-mono text-slate-900 tabular-nums">
                {calendar.total_sessions_7d}
              </strong>{' '}
              sessions
            </span>
            {calendar.preferred_timing?.rationale && (
              <span className="hidden text-slate-500 sm:inline">
                · {calendar.preferred_timing.rationale}
              </span>
            )}
          </div>
        </div>

        <div className="mt-5 grid grid-cols-14 items-end gap-1.5 pt-2" role="list" aria-label="14 day frequency">
          {calendar.frequency_14d.map((bucket) => {
            const total = bucket.sessions + bucket.checkins_scheduled;
            const sessPct = Math.round((bucket.sessions / maxFreq) * 100);
            const schedPct = Math.round((bucket.checkins_scheduled / maxFreq) * 100);
            const isSelected = bucket.date === selectedDate;
            const dayNum = bucket.date.slice(8, 10);
            return (
              <button
                key={bucket.date}
                type="button"
                onClick={() => onSelectDate(bucket.date)}
                title={`${bucket.date}: ${bucket.sessions} sessions, ${bucket.checkins_scheduled} scheduled`}
                className={`group flex flex-col items-center gap-1.5 rounded-md p-1 transition-colors ${
                  isSelected ? 'bg-teal-50 ring-1 ring-teal-500/40' : 'hover:bg-slate-50'
                }`}
              >
                <span className="font-mono text-[10px] text-slate-500 tabular-nums">{total}</span>
                <div className="flex h-20 w-full items-end justify-center gap-0.5 px-0.5">
                  <div
                    className="w-2.5 rounded-t-sm bg-teal-600 transition-all"
                    style={{ height: `${Math.max(bucket.sessions > 0 ? 12 : 4, sessPct)}%` }}
                  />
                  <div
                    className="w-2 rounded-t-sm bg-slate-300 transition-all"
                    style={{
                      height: `${Math.max(bucket.checkins_scheduled > 0 ? 12 : 0, schedPct)}%`,
                    }}
                  />
                </div>
                <span
                  className={`font-mono text-[11px] tabular-nums ${
                    isSelected ? 'font-semibold text-teal-800' : 'text-slate-500'
                  }`}
                >
                  {dayNum}
                </span>
              </button>
            );
          })}
        </div>
      </section>

      <div className="grid grid-cols-1 gap-8 lg:grid-cols-12">
        {/* Daily Timeline */}
        <section className="space-y-4 lg:col-span-7">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2">
              <CalendarIcon className="h-4 w-4 text-slate-500" aria-hidden="true" />
              <h2 className="text-base font-semibold text-slate-900">Daily Timeline</h2>
            </div>

            <div className="flex items-center gap-1.5">
              <button
                type="button"
                onClick={() => onSelectDate(shiftDate(selectedDate, -1))}
                aria-label="Previous day"
                className="rounded-md border border-slate-200 bg-white p-1.5 text-slate-600 hover:bg-slate-50"
              >
                <ChevronLeft className="h-4 w-4" />
              </button>
              <input
                type="date"
                value={selectedDate}
                onChange={(e) => onSelectDate(e.target.value)}
                aria-label="Select timeline date"
                className="rounded-md border border-slate-300 bg-white px-2.5 py-1 font-mono text-xs text-slate-800"
              />
              <button
                type="button"
                onClick={() => onSelectDate(shiftDate(selectedDate, 1))}
                aria-label="Next day"
                className="rounded-md border border-slate-200 bg-white p-1.5 text-slate-600 hover:bg-slate-50"
              >
                <ChevronRight className="h-4 w-4" />
              </button>
            </div>
          </div>

          <div className="divide-y divide-slate-200 rounded-lg border border-slate-200 bg-white">
            {timelineEntries.length === 0 ? (
              <div className="px-6 py-10 text-center text-sm text-slate-500">
                No check-ins or conversations recorded for {selectedDate}. Use the composer to add a scheduled prompt or question.
              </div>
            ) : (
              timelineEntries.map((entry) => (
                <div key={entry.id} className="flex flex-col gap-2.5 px-5 py-4 sm:flex-row sm:items-start">
                  <div className="flex w-24 shrink-0 items-center gap-1.5 font-mono text-xs text-slate-600 tabular-nums">
                    <Clock className="h-3.5 w-3.5 text-slate-400" aria-hidden="true" />
                    <span>{entry.timeLabel}</span>
                  </div>

                  <div className="min-w-0 flex-1 space-y-1">
                    <div className="flex flex-wrap items-baseline justify-between gap-2">
                      <span className="text-sm font-semibold text-slate-900">{entry.title}</span>
                      <span
                        className={`text-xs font-medium ${
                          entry.kind === 'actual_session'
                            ? 'text-teal-700'
                            : entry.statusLabel === 'Completed'
                              ? 'text-emerald-700'
                              : 'text-slate-500'
                        }`}
                      >
                        {entry.kind === 'actual_session' ? 'Actual interaction' : entry.statusLabel}
                      </span>
                    </div>

                    <div className="text-xs text-slate-500">{entry.subtitle}</div>

                    {entry.note && (
                      <p className="text-sm leading-relaxed text-slate-700">{entry.note}</p>
                    )}

                    {entry.autoReason && (
                      <p className="text-xs text-teal-800">Auto-adjusted: {entry.autoReason}</p>
                    )}

                    {entry.checkin && (
                      <div className="flex flex-wrap items-center gap-2 pt-1.5">
                        {entry.checkin.status !== 'completed' && (
                          <button
                            type="button"
                            onClick={() => void onUpdateCheckin(entry.checkin!.id, 'completed')}
                            className="inline-flex items-center gap-1 rounded border border-slate-200 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50"
                          >
                            <Check className="h-3 w-3" aria-hidden="true" />
                            Complete
                          </button>
                        )}
                        {entry.checkin.status === 'scheduled' && (
                          <button
                            type="button"
                            onClick={() => void onUpdateCheckin(entry.checkin!.id, 'skipped')}
                            className="rounded border border-slate-200 px-2.5 py-1 text-xs font-medium text-slate-600 hover:bg-slate-50"
                          >
                            Skip
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={() => void onDeleteCheckin(entry.checkin!.id)}
                          aria-label={`Delete ${entry.title}`}
                          className="ml-auto inline-flex items-center gap-1 text-xs text-rose-700 hover:text-rose-800"
                        >
                          <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                          Remove
                        </button>
                      </div>
                    )}

                    {entry.sessionId && (
                      <div className="pt-1">
                        <button
                          type="button"
                          onClick={() => onNavigate('sessions', entry.sessionId)}
                          className="text-xs font-medium text-teal-700 hover:text-teal-800"
                        >
                          Open transcript →
                        </button>
                      </div>
                    )}
                  </div>
                </div>
              ))
            )}
          </div>
        </section>

        {/* Right Column: Add Check-In / Instruction + Voice & Video Call */}
        <div className="space-y-6 lg:col-span-5">
          <section className="rounded-lg border border-slate-200 bg-white p-5">
            <h2 className="text-base font-semibold text-slate-900">
              Leave a Question, Concern, or Check-In
            </h2>
            <p className="mt-1 text-xs text-slate-500">
              Scheduled items and notes are injected into the companion’s upcoming conversation context.
            </p>

            <form onSubmit={(e) => void handleCreateCheckin(e)} className="mt-4 space-y-3">
              <div>
                <label className="block text-xs font-medium text-slate-700">
                  Title
                  <input
                    type="text"
                    value={title}
                    onChange={(e) => setTitle(e.target.value)}
                    placeholder="e.g. Ask about afternoon walk or hydration"
                    className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm text-slate-900 focus:border-teal-600 focus:outline-none focus:ring-1 focus:ring-teal-600"
                    required
                  />
                </label>
              </div>

              <div className="grid grid-cols-2 gap-3">
                <label className="block text-xs font-medium text-slate-700">
                  Type
                  <select
                    value={category}
                    onChange={(e) => setCategory(e.target.value as typeof category)}
                    className="mt-1 w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900"
                  >
                    <option value="checkin">Proactive Check-In</option>
                    <option value="question">Question for Companion</option>
                    <option value="concern">Caregiver Concern</option>
                    <option value="instruction">Instruction</option>
                    <option value="call">Voice / Video Call</option>
                  </select>
                </label>

                <label className="block text-xs font-medium text-slate-700">
                  Time ({selectedDate})
                  <input
                    type="time"
                    value={timeStr}
                    onChange={(e) => setTimeStr(e.target.value)}
                    className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 font-mono text-sm text-slate-900"
                  />
                </label>
              </div>

              <div className="grid grid-cols-2 gap-3">
                <label className="block text-xs font-medium text-slate-700">
                  Schedule Mode
                  <select
                    value={recurrence}
                    onChange={(e) => setRecurrence(e.target.value as typeof recurrence)}
                    className="mt-1 w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900"
                  >
                    <option value="routine_auto">Routine Auto-Adjust</option>
                    <option value="daily">Daily Fixed</option>
                    <option value="once">One Time</option>
                    <option value="weekly">Weekly</option>
                  </select>
                </label>

                <label className="block text-xs font-medium text-slate-700">
                  Priority
                  <select
                    value={priority}
                    onChange={(e) => setPriority(e.target.value as typeof priority)}
                    className="mt-1 w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900"
                  >
                    <option value="medium">Medium</option>
                    <option value="high">High</option>
                    <option value="urgent">Urgent</option>
                    <option value="low">Low</option>
                  </select>
                </label>
              </div>

              <label className="block text-xs font-medium text-slate-700">
                Instruction or Prompt Note for Companion
                <textarea
                  rows={3}
                  value={promptNote}
                  onChange={(e) => setPromptNote(e.target.value)}
                  placeholder="e.g. Mention warmly that Sarah is bringing daffodils tomorrow and ask how her knees feel after breakfast."
                  className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-teal-600 focus:outline-none focus:ring-1 focus:ring-teal-600"
                />
              </label>

              <button
                type="submit"
                disabled={submitting || !title.trim()}
                className="w-full rounded-md bg-teal-700 px-4 py-2 text-xs font-medium text-white transition-colors hover:bg-teal-800 disabled:opacity-50"
              >
                {submitting ? 'Saving…' : 'Schedule for Companion'}
              </button>
            </form>
          </section>

          {/* Voice & Video Call Slots (Caretaker only) */}
          {careTier === 'caretaker' && (
            <section className="rounded-lg border border-slate-200 bg-white p-5 space-y-3">
              <h2 className="text-base font-semibold text-slate-900">Voice &amp; Video Calls</h2>
              <p className="text-xs text-slate-500">
                Send an incoming call card directly to the display screen for gentle two-way check-ins.
              </p>
              <input
                type="text"
                value={callerName}
                onChange={(e) => setCallerName(e.target.value)}
                aria-label="Caller name"
                placeholder="Caller display name"
                className="w-full rounded-md border border-slate-300 px-3 py-2 text-sm text-slate-900"
              />
              <div className="grid grid-cols-2 gap-2.5">
                <button
                  type="button"
                  onClick={() => onTriggerCallPreview('voice', callerName.trim() || 'Caregiver')}
                  className="inline-flex items-center justify-center gap-1.5 rounded-md border border-slate-300 bg-white px-3 py-2 text-xs font-medium text-slate-800 hover:bg-slate-50 whitespace-nowrap shrink-0"
                >
                  <Phone className="h-3.5 w-3.5 text-teal-700" aria-hidden="true" />
                  Voice Call Slot
                </button>
                <button
                  type="button"
                  onClick={() => onTriggerCallPreview('video', callerName.trim() || 'Caregiver')}
                  className="inline-flex items-center justify-center gap-1.5 rounded-md bg-slate-900 px-3 py-2 text-xs font-medium text-white hover:bg-slate-800 whitespace-nowrap shrink-0"
                >
                  <Video className="h-3.5 w-3.5" aria-hidden="true" />
                  Video Call Slot
                </button>
              </div>
            </section>
          )}
        </div>
      </div>

      {/* Interactive Routine Checklists (available in Helper & Caretaker modes) */}
      {(careTier === 'helper' || careTier === 'caretaker') && (
      <section className="space-y-4 border-t border-slate-200 pt-8">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <ListChecks className="h-4 w-4 text-teal-700" aria-hidden="true" />
            <div>
              <h2 className="text-base font-semibold text-slate-900">
                Interactive Routine Checklists
              </h2>
              <p className="text-xs text-slate-500">
                Voice-activated and checkable from your workspace (e.g. “Leaving the House”).
              </p>
            </div>
          </div>
          {checklists.length === 0 && (
            <button
              type="button"
              onClick={() => void onSeedChecklists()}
              className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
            >
              Load Sample Checklists
            </button>
          )}
        </div>

        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          {checklists.map((chk) => {
            const doneCount = chk.items.filter((i) => i.checked).length;
            return (
              <div key={chk.id} className="rounded-lg border border-slate-200 bg-white p-5 space-y-3">
                <div className="flex items-start justify-between gap-3">
                  <div>
                    <h3 className="text-sm font-semibold text-slate-900">{chk.title}</h3>
                    <div className="mt-0.5 text-xs text-slate-500">
                      <span className="font-mono tabular-nums">
                        {doneCount}/{chk.items.length}
                      </span>{' '}
                      checked
                      {chk.trigger_hint ? ` · Hint: "${chk.trigger_hint}"` : ''}
                      {chk.last_completed_at ? ` · Last completed ${formatDateTime(chk.last_completed_at)}` : ''}
                    </div>
                  </div>
                  <div className="flex items-center gap-1.5 shrink-0">
                    <button
                      type="button"
                      onClick={() => onShowChecklistOnTablet(chk)}
                      className="inline-flex items-center gap-1 rounded-md border border-teal-300 bg-teal-50 px-2.5 py-1 text-xs font-medium text-teal-900 hover:bg-teal-100 whitespace-nowrap"
                    >
                      <MonitorSmartphone className="h-3.5 w-3.5" aria-hidden="true" />
                      Show on Tablet
                    </button>
                    <button
                      type="button"
                      onClick={() => void onToggleChecklistItem(chk.id, undefined, true)}
                      title="Reset items"
                      className="rounded-md border border-slate-200 p-1.5 text-slate-600 hover:bg-slate-50"
                    >
                      <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
                    </button>
                    <button
                      type="button"
                      onClick={() => void onDeleteChecklist(chk.id)}
                      title="Delete checklist"
                      className="rounded-md border border-slate-200 p-1.5 text-rose-700 hover:bg-rose-50"
                    >
                      <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                    </button>
                  </div>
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
                        onChange={() => void onToggleChecklistItem(chk.id, item.id, false)}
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

        <form
          onSubmit={(e) => void handleCreateChecklist(e)}
          className="grid grid-cols-1 gap-3 rounded-lg border border-slate-200 bg-white p-5 sm:grid-cols-12"
        >
          <input
            type="text"
            value={newChecklistTitle}
            onChange={(e) => setNewChecklistTitle(e.target.value)}
            placeholder="New checklist title (e.g. Bedtime Wind-Down)"
            aria-label="New checklist title"
            className="rounded-md border border-slate-300 px-3 py-2 text-sm text-slate-900 sm:col-span-4"
          />
          <input
            type="text"
            value={newChecklistTrigger}
            onChange={(e) => setNewChecklistTrigger(e.target.value)}
            placeholder="When to suggest (e.g. before leaving)"
            aria-label="Checklist trigger hint"
            className="rounded-md border border-slate-300 px-3 py-2 text-sm text-slate-900 sm:col-span-3"
          />
          <textarea
            rows={2}
            value={newChecklistItemsText}
            onChange={(e) => setNewChecklistItemsText(e.target.value)}
            placeholder="One item per line (Keys, Wallet, Stove off)"
            aria-label="Checklist items"
            className="rounded-md border border-slate-300 px-3 py-2 text-sm text-slate-900 sm:col-span-3"
          />
          <button
            type="submit"
            disabled={savingChecklist || !newChecklistTitle.trim() || !newChecklistItemsText.trim()}
            className="rounded-md bg-slate-900 px-4 py-2 text-xs font-medium text-white hover:bg-slate-800 disabled:opacity-50 sm:col-span-2"
          >
            Add Checklist
          </button>
        </form>
      </section>
      )}
    </div>
  );
}
