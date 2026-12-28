import { useState } from 'react';
import type { MemoryCandidate, PatientFact } from '../types';
import { candidateStatusLabel, formatDateTime, humanizeKey } from '../lib/format';

type StatusFilter = 'all' | 'pending' | 'contextualized' | 'approved' | 'rejected';

interface MemoryReviewViewProps {
  candidates: MemoryCandidate[];
  facts: PatientFact[];
  onReview: (
    candidateId: number,
    decision: 'approved' | 'rejected' | 'contextualized',
    caregiverNote: string,
    promoteToFact: boolean
  ) => Promise<void>;
  onUpsertFact: (factKey: string, category: string, factValue: string) => Promise<void>;
}

const FILTER_TABS: Array<{ id: StatusFilter; label: string }> = [
  { id: 'pending', label: 'Pending' },
  { id: 'contextualized', label: 'Context Added' },
  { id: 'approved', label: 'Approved' },
  { id: 'rejected', label: 'Rejected' },
  { id: 'all', label: 'All' },
];

export function MemoryReviewView({
  candidates,
  facts,
  onReview,
  onUpsertFact,
}: MemoryReviewViewProps) {
  const [filter, setFilter] = useState<StatusFilter>('pending');
  const [notes, setNotes] = useState<Record<number, string>>({});
  const [busyId, setBusyId] = useState<number | null>(null);
  const [feedback, setFeedback] = useState<string>('');

  const [factKey, setFactKey] = useState('');
  const [factCategory, setFactCategory] = useState('preferences');
  const [factValue, setFactValue] = useState('');
  const [savingFact, setSavingFact] = useState(false);

  const visible =
    filter === 'all' ? candidates : candidates.filter((item) => item.status === filter);

  async function handleAction(
    item: MemoryCandidate,
    decision: 'approved' | 'rejected' | 'contextualized',
    promote: boolean
  ) {
    setBusyId(item.id);
    setFeedback('');
    const note = (notes[item.id] ?? item.caregiver_note ?? '').trim();
    try {
      await onReview(item.id, decision, note, promote);
      setFeedback(
        decision === 'approved' && promote
          ? `Approved and promoted "${item.proposed_key}" into verified profile facts.`
          : decision === 'contextualized'
          ? `Saved empathetic caregiver context for "${item.proposed_key}" (kept out of verified facts).`
          : `Marked "${item.proposed_key}" as ${decision}.`
      );
    } finally {
      setBusyId(null);
    }
  }

  async function handleAddFact(e: React.FormEvent) {
    e.preventDefault();
    if (!factKey.trim() || !factValue.trim()) return;
    setSavingFact(true);
    setFeedback('');
    try {
      await onUpsertFact(factKey.trim(), factCategory.trim() || 'personal', factValue.trim());
      setFactKey('');
      setFactValue('');
      setFeedback('Saved verified profile fact.');
    } finally {
      setSavingFact(false);
    }
  }

  return (
    <div className="space-y-10">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight text-slate-900">Memory Review</h1>
        <p className="mt-1 max-w-3xl text-sm text-slate-600">
          Verified profile facts stay read-only during live voice conversations. Review new mentions below to promote confirmed preferences, add empathetic guidance for memory mix-ups or beliefs without altering verified facts, or reject misheard speech.
        </p>
      </div>

      {feedback && (
        <div
          role="status"
          className="rounded-md border border-teal-200 bg-teal-50 px-4 py-2.5 text-sm text-teal-900"
        >
          {feedback}
        </div>
      )}

      {/* Interactive segmented filter bar */}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="inline-flex flex-wrap items-center gap-1 rounded-lg bg-slate-100 p-1">
          {FILTER_TABS.map((tab) => (
            <button
              key={tab.id}
              type="button"
              onClick={() => setFilter(tab.id)}
              className={`rounded-md px-3 py-1.5 text-xs font-medium transition-colors whitespace-nowrap shrink-0 ${
                filter === tab.id
                  ? 'bg-white text-slate-900 shadow-sm'
                  : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              {tab.label}
            </button>
          ))}
        </div>
        <div className="font-mono text-xs text-slate-500 tabular-nums">
          {visible.length} item{visible.length === 1 ? '' : 's'}
        </div>
      </div>

      {/* Candidate review list */}
      <div className="divide-y divide-slate-200 rounded-lg border border-slate-200 bg-white">
        {visible.length === 0 ? (
          <div className="px-6 py-10 text-center text-sm text-slate-500">
            No memory candidates match the selected filter.
          </div>
        ) : (
          visible.map((item) => {
            const draftNote = notes[item.id] ?? item.caregiver_note ?? '';
            const isBusy = busyId === item.id;
            const statusClass =
              item.status === 'approved'
                ? 'text-emerald-700'
                : item.status === 'contextualized'
                ? 'text-amber-700'
                : item.status === 'rejected'
                ? 'text-rose-700'
                : 'text-slate-600';

            return (
              <div key={item.id} className="space-y-4 px-6 py-5">
                <div className="flex flex-col gap-2 sm:flex-row sm:items-start sm:justify-between">
                  <div className="space-y-1">
                    <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-slate-500">
                      <span className="font-mono text-slate-700">{item.proposed_key}</span>
                      <span aria-hidden="true">·</span>
                      <span>{humanizeKey(item.category)}</span>
                      <span aria-hidden="true">·</span>
                      <span className={item.confidence === 'needs_context' ? 'font-medium text-amber-700' : ''}>
                        {item.confidence === 'needs_context' ? 'Needs context' : humanizeKey(item.confidence)}
                      </span>
                      <span aria-hidden="true">·</span>
                      <span>{formatDateTime(item.created_at)}</span>
                    </div>
                    <p className="text-sm font-medium text-slate-900">{item.proposed_value}</p>
                    {item.speaker_context && (
                      <p className="text-sm text-slate-600">{item.speaker_context}</p>
                    )}
                  </div>
                  <div className={`text-xs font-medium whitespace-nowrap shrink-0 ${statusClass}`}>
                    {candidateStatusLabel(item.status)}
                  </div>
                </div>

                <div className="space-y-3">
                  <label className="block">
                    <span className="text-xs font-medium text-slate-600">
                      Caregiver guidance note (visible to the assistant on future conversations)
                    </span>
                    <input
                      type="text"
                      value={draftNote}
                      onChange={(e) => setNotes((prev) => ({ ...prev, [item.id]: e.target.value }))}
                      placeholder="e.g. Validate warmly without correcting abruptly, or note who confirmed this preference"
                      className="mt-1.5 w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-teal-600 focus:outline-none focus:ring-1 focus:ring-teal-600"
                    />
                  </label>

                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      disabled={isBusy}
                      onClick={() => void handleAction(item, 'approved', true)}
                      className="rounded-md bg-teal-700 px-3.5 py-2 text-xs font-medium text-white transition-colors hover:bg-teal-800 disabled:opacity-50 whitespace-nowrap shrink-0"
                    >
                      Approve & Promote
                    </button>
                    <button
                      type="button"
                      disabled={isBusy}
                      onClick={() => void handleAction(item, 'contextualized', false)}
                      className="rounded-md border border-slate-300 bg-white px-3.5 py-2 text-xs font-medium text-slate-800 transition-colors hover:bg-slate-50 disabled:opacity-50 whitespace-nowrap shrink-0"
                    >
                      Save Context Note
                    </button>
                    <button
                      type="button"
                      disabled={isBusy}
                      onClick={() => void handleAction(item, 'rejected', false)}
                      className="rounded-md px-3 py-2 text-xs font-medium text-rose-700 transition-colors hover:bg-rose-50 disabled:opacity-50 whitespace-nowrap shrink-0"
                    >
                      Reject
                    </button>
                  </div>
                </div>
              </div>
            );
          })
        )}
      </div>

      {/* Verified profile facts (caregiver-only admin section) */}
      <section className="space-y-4">
        <div>
          <h2 className="text-base font-semibold text-slate-900">Verified profile facts</h2>
          <p className="mt-1 text-xs text-slate-500">
            These entries are read-only to the live voice model and can only be updated here or via the caregiver CLI.
          </p>
        </div>

        <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white">
          <table className="w-full min-w-[600px] text-left text-sm">
            <thead className="border-b border-slate-200 text-xs font-medium text-slate-500">
              <tr>
                <th className="px-5 py-3">Key</th>
                <th className="px-5 py-3">Category</th>
                <th className="px-5 py-3">Value</th>
                <th className="px-5 py-3">Source</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {facts.length === 0 ? (
                <tr>
                  <td colSpan={4} className="px-5 py-6 text-center text-slate-500">
                    No verified facts stored yet.
                  </td>
                </tr>
              ) : (
                facts.map((fact) => (
                  <tr key={fact.fact_key}>
                    <td className="px-5 py-3 font-mono text-xs text-slate-800">{fact.fact_key}</td>
                    <td className="px-5 py-3 text-slate-600">{humanizeKey(fact.category)}</td>
                    <td className="px-5 py-3 text-slate-900">{fact.fact_value}</td>
                    <td className="px-5 py-3 text-xs text-slate-500">{humanizeKey(fact.source)}</td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>

        <form
          onSubmit={(e) => void handleAddFact(e)}
          className="grid grid-cols-1 gap-3 rounded-lg border border-slate-200 bg-white p-5 sm:grid-cols-12"
        >
          <input
            type="text"
            value={factKey}
            onChange={(e) => setFactKey(e.target.value)}
            placeholder="Fact key (e.g. favorite_song)"
            aria-label="Fact key"
            className="rounded-md border border-slate-300 px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-teal-600 focus:outline-none focus:ring-1 focus:ring-teal-600 sm:col-span-3"
          />
          <select
            value={factCategory}
            onChange={(e) => setFactCategory(e.target.value)}
            aria-label="Fact category"
            className="rounded-md border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-teal-600 focus:outline-none focus:ring-1 focus:ring-teal-600 sm:col-span-2"
          >
            <option value="identity">Identity</option>
            <option value="family">Family</option>
            <option value="preferences">Preferences</option>
            <option value="routine">Routine</option>
            <option value="personal">Personal</option>
          </select>
          <input
            type="text"
            value={factValue}
            onChange={(e) => setFactValue(e.target.value)}
            placeholder="Verified fact value"
            aria-label="Verified fact value"
            className="rounded-md border border-slate-300 px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-teal-600 focus:outline-none focus:ring-1 focus:ring-teal-600 sm:col-span-5"
          />
          <button
            type="submit"
            disabled={savingFact || !factKey.trim() || !factValue.trim()}
            className="rounded-md bg-slate-900 px-4 py-2 text-xs font-medium text-white transition-colors hover:bg-slate-800 disabled:opacity-50 whitespace-nowrap shrink-0 sm:col-span-2"
          >
            Save Fact
          </button>
        </form>
      </section>
    </div>
  );
}
