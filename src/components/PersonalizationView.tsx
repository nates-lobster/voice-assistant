import { useMemo, useState } from 'react';
import { Trash2 } from 'lucide-react';
import type { CareTier, MemoryCandidate, PatientFact } from '../types';
import { candidateStatusLabel, formatDateTime, humanizeKey } from '../lib/format';

type StatusFilter = 'all' | 'pending' | 'contextualized' | 'approved' | 'rejected';

interface PersonalizationViewProps {
  careTier: CareTier;
  candidates: MemoryCandidate[];
  facts: PatientFact[];
  onReview: (
    candidateId: number,
    decision: 'approved' | 'rejected' | 'contextualized',
    caregiverNote: string,
    promoteToFact: boolean
  ) => Promise<void>;
  onUpsertFact: (factKey: string, category: string, factValue: string) => Promise<void>;
  onDeleteFact?: (factKey: string) => Promise<void>;
}

interface ProfileGroup {
  id: string;
  label: string;
  description: string;
  matchCategories: string[];
  caretakerOnly?: boolean;
}

const PROFILE_GROUPS: ProfileGroup[] = [
  {
    id: 'basic_facts',
    label: 'Basic Facts',
    description: 'Preferred name, home details, background, and everyday anchors.',
    matchCategories: ['basic_facts', 'identity'],
  },
  {
    id: 'medical_info',
    label: 'Medical Info',
    description: 'Non-diagnostic caregiver reference notes (hearing, reading glasses, comfort needs).',
    matchCategories: ['medical_info', 'medical'],
    caretakerOnly: true,
  },
  {
    id: 'personality',
    label: 'Personality, Goals & Interests',
    description: 'Preferences, personal training goals, hobbies, music, and foods.',
    matchCategories: ['personality', 'preferences', 'preference', 'goals'],
  },
  {
    id: 'routines',
    label: 'Routines',
    description: 'Daily rhythms, preferred chat windows, workout or meal habits.',
    matchCategories: ['routines', 'routine'],
  },
  {
    id: 'family',
    label: 'Family & Social',
    description: 'Family members, friends, regular visitors, and pets.',
    matchCategories: ['family', 'personal', 'social'],
  },
  {
    id: 'caregiver_guidance',
    label: 'Caregiver Guidance',
    description: 'Helpful context for sensitive topics, recurring beliefs, or calm redirection.',
    matchCategories: ['caregiver_guidance', 'unverified_belief'],
    caretakerOnly: true,
  },
];

const FILTER_TABS: Array<{ id: StatusFilter; label: string }> = [
  { id: 'pending', label: 'Pending' },
  { id: 'contextualized', label: 'Context Added' },
  { id: 'approved', label: 'Verified' },
  { id: 'rejected', label: 'Rejected' },
  { id: 'all', label: 'All' },
];

export function PersonalizationView({
  careTier,
  candidates,
  facts,
  onReview,
  onUpsertFact,
  onDeleteFact,
}: PersonalizationViewProps) {
  const isCaretaker = careTier === 'caretaker';
  const activeProfileGroups = useMemo(
    () => PROFILE_GROUPS.filter((g) => isCaretaker || !g.caretakerOnly),
    [isCaretaker]
  );

  const [filter, setFilter] = useState<StatusFilter>('pending');
  const [notes, setNotes] = useState<Record<number, string>>({});
  const [busyId, setBusyId] = useState<number | null>(null);
  const [feedback, setFeedback] = useState<string>('');
  const [activeGroup, setActiveGroup] = useState<string>('all');

  const [factKey, setFactKey] = useState('');
  const [factCategory, setFactCategory] = useState('basic_facts');
  const [factValue, setFactValue] = useState('');
  const [savingFact, setSavingFact] = useState(false);

  const visibleCandidates =
    filter === 'all' ? candidates : candidates.filter((item) => item.status === filter);

  const groupedFacts = useMemo(() => {
    const matchedKeys = new Set<string>();
    const sections = activeProfileGroups.map((group) => {
      const rows = facts.filter((f) => {
        const cat = f.category.trim().toLowerCase();
        if (group.matchCategories.includes(cat)) {
          matchedKeys.add(f.fact_key);
          return true;
        }
        return false;
      });
      return { ...group, rows };
    });
    const leftover = facts.filter((f) => !matchedKeys.has(f.fact_key));
    if (leftover.length > 0 && isCaretaker) {
      sections.push({
        id: 'other',
        label: 'Additional Notes',
        description: 'Custom profile entries.',
        matchCategories: [],
        rows: leftover,
      });
    }
    return sections;
  }, [facts, activeProfileGroups, isCaretaker]);

  const displayedGroups =
    activeGroup === 'all'
      ? groupedFacts.filter((g) => g.rows.length > 0 || activeProfileGroups.some((pg) => pg.id === g.id))
      : groupedFacts.filter((g) => g.id === activeGroup);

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
          ? `Verified "${item.proposed_key}" and added to Personalization.`
          : decision === 'contextualized'
            ? `Saved companion guidance for "${item.proposed_key}" (kept out of verified facts).`
            : `Rejected "${item.proposed_key}" (marked misheard or irrelevant).`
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
      await onUpsertFact(factKey.trim(), factCategory.trim() || 'basic_facts', factValue.trim());
      setFactKey('');
      setFactValue('');
      setFeedback('Saved profile entry.');
    } finally {
      setSavingFact(false);
    }
  }

  const pageTitle =
    careTier === 'coach'
      ? 'Profile & Directives'
      : careTier === 'helper'
        ? 'Preferences & Notes'
        : 'Personalization';
  const pageSubtitle = isCaretaker
    ? 'Organize verified profile details across Basic Facts, Medical Info, Personality, Routines, Family, and Caregiver Guidance. Live voice models only read confirmed details and queue unverified mentions below.'
    : 'You hold full authority here. Everything you add here or update during voice chat saves directly with zero review gatekeeping.';

  return (
    <div className="space-y-10">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight text-slate-900">{pageTitle}</h1>
        <p className="mt-1 max-w-3xl text-sm text-slate-600">{pageSubtitle}</p>
      </div>

      {feedback && (
        <div
          role="status"
          className="rounded-md border border-teal-200 bg-teal-50 px-4 py-2.5 text-sm text-teal-900"
        >
          {feedback}
        </div>
      )}

      {/* Categorized Personalization Profile */}
      <section className="space-y-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-base font-semibold text-slate-900">
              {isCaretaker ? 'Profile Knowledge Base' : 'Your Saved Profile'}
            </h2>
            <p className="text-xs text-slate-500">
              {facts.length} entr{facts.length === 1 ? 'y' : 'ies'} organized by group
            </p>
          </div>
          <div className="inline-flex flex-wrap items-center gap-1 rounded-lg bg-slate-100 p-1">
            <button
              type="button"
              onClick={() => setActiveGroup('all')}
              className={`rounded-md px-2.5 py-1 text-xs font-medium transition-colors whitespace-nowrap shrink-0 ${
                activeGroup === 'all'
                  ? 'bg-white text-slate-900 shadow-sm'
                  : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              All Groups
            </button>
            {activeProfileGroups.map((g) => (
              <button
                key={g.id}
                type="button"
                onClick={() => setActiveGroup(g.id)}
                className={`rounded-md px-2.5 py-1 text-xs font-medium transition-colors whitespace-nowrap shrink-0 ${
                  activeGroup === g.id
                    ? 'bg-white text-slate-900 shadow-sm'
                    : 'text-slate-600 hover:text-slate-900'
                }`}
              >
                {g.label}
              </button>
            ))}
          </div>
        </div>

        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          {displayedGroups.map((group) => (
            <div
              key={group.id}
              className="flex flex-col rounded-lg border border-slate-200 bg-white"
            >
              <div className="flex items-baseline justify-between gap-3 border-b border-slate-100 px-5 py-4">
                <div>
                  <h3 className="text-sm font-semibold text-slate-900">{group.label}</h3>
                  <p className="mt-0.5 text-xs text-slate-500">{group.description}</p>
                </div>
                <span className="font-mono text-xs text-slate-500 tabular-nums shrink-0">
                  {group.rows.length}
                </span>
              </div>

              {group.rows.length === 0 ? (
                <div className="px-5 py-6 text-xs text-slate-400">
                  No entries in {group.label.toLowerCase()} yet.
                </div>
              ) : (
                <div className="divide-y divide-slate-100">
                  {group.rows.map((fact) => (
                    <div key={fact.fact_key} className="flex items-start justify-between gap-3 px-5 py-3.5">
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-2 text-xs text-slate-500">
                          <span className="font-mono text-slate-700">{fact.fact_key}</span>
                          <span>·</span>
                          <span>{humanizeKey(fact.source)}</span>
                        </div>
                        <p className="mt-1 text-sm text-slate-900">{fact.fact_value}</p>
                      </div>
                      {!isCaretaker && onDeleteFact && (
                        <button
                          type="button"
                          onClick={() => void onDeleteFact(fact.fact_key)}
                          aria-label={`Delete ${fact.fact_key}`}
                          className="rounded p-1.5 text-slate-400 hover:bg-rose-50 hover:text-rose-700"
                        >
                          <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                        </button>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </div>
          ))}
        </div>

        {/* Add or Update Profile Entry */}
        <form
          onSubmit={(e) => void handleAddFact(e)}
          className="grid grid-cols-1 gap-3 rounded-lg border border-slate-200 bg-white p-5 sm:grid-cols-12"
        >
          <input
            type="text"
            value={factKey}
            onChange={(e) => setFactKey(e.target.value)}
            placeholder="Key (e.g. favorite_song, training_goal)"
            aria-label="Detail key"
            className="rounded-md border border-slate-300 px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-teal-600 focus:outline-none focus:ring-1 focus:ring-teal-600 sm:col-span-3"
          />
          <select
            value={factCategory}
            onChange={(e) => setFactCategory(e.target.value)}
            aria-label="Personalization category"
            className="rounded-md border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-teal-600 focus:outline-none focus:ring-1 focus:ring-teal-600 sm:col-span-3"
          >
            <option value="basic_facts">Basic Facts</option>
            {isCaretaker && <option value="medical_info">Medical Info (Non-diagnostic)</option>}
            <option value="personality">Personality, Goals &amp; Interests</option>
            <option value="routines">Routines</option>
            <option value="family">Family &amp; Social</option>
            {isCaretaker && <option value="caregiver_guidance">Caregiver Guidance</option>}
          </select>
          <input
            type="text"
            value={factValue}
            onChange={(e) => setFactValue(e.target.value)}
            placeholder={isCaretaker ? 'Detail value or companion guidance' : 'Preference, goal, or note'}
            aria-label="Detail value"
            className="rounded-md border border-slate-300 px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-teal-600 focus:outline-none focus:ring-1 focus:ring-teal-600 sm:col-span-4"
          />
          <button
            type="submit"
            disabled={savingFact || !factKey.trim() || !factValue.trim()}
            className="rounded-md bg-slate-900 px-4 py-2 text-xs font-medium text-white transition-colors hover:bg-slate-800 disabled:opacity-50 whitespace-nowrap shrink-0 sm:col-span-2"
          >
            Save Detail
          </button>
        </form>
      </section>

      {/* Memory Review Queue — strictly Caretaker tier only */}
      {isCaretaker && (
        <section className="space-y-4 border-t border-slate-200 pt-8">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div>
              <h2 className="text-base font-semibold text-slate-900">Memory Review Queue</h2>
              <p className="mt-0.5 text-xs text-slate-500">
                Confirm new facts, add empathetic context for beliefs or events, or reject misheard speech.
              </p>
            </div>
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
          </div>

          <div className="divide-y divide-slate-200 rounded-lg border border-slate-200 bg-white">
            {visibleCandidates.length === 0 ? (
              <div className="px-6 py-10 text-center text-sm text-slate-500">
                No memory candidates match the selected filter.
              </div>
            ) : (
              visibleCandidates.map((item) => {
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
                          Caregiver guidance note (visible to the companion on future conversations)
                        </span>
                        <input
                          type="text"
                          value={draftNote}
                          onChange={(e) => setNotes((prev) => ({ ...prev, [item.id]: e.target.value }))}
                          placeholder="e.g. Hallucination — validate calmly without refuting, then redirect warmly"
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
                          Verify (True)
                        </button>
                        <button
                          type="button"
                          disabled={isBusy}
                          onClick={() => void handleAction(item, 'contextualized', false)}
                          className="rounded-md border border-slate-300 bg-white px-3.5 py-2 text-xs font-medium text-slate-800 transition-colors hover:bg-slate-50 disabled:opacity-50 whitespace-nowrap shrink-0"
                        >
                          Add Context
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
        </section>
      )}
    </div>
  );
}
