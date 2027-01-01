import { useState } from 'react';
import { Brain, Check, ListChecks, ShieldCheck, X } from 'lucide-react';
import type { AccountProfile, CareTier } from '../types';

interface AccountSetupModalProps {
  initialAccount: AccountProfile;
  isFirstRun: boolean;
  onComplete: (account: AccountProfile) => Promise<void>;
  onClose: () => void;
}

const PLAN_DETAILS: Array<{
  id: CareTier;
  name: string;
  tagline: string;
  icon: typeof Brain;
  voiceTone: string;
  memoryAuthority: string;
  included: string[];
}> = [
  {
    id: 'coach',
    name: 'Coach',
    tagline: 'Sharp accountability & cognitive performance',
    icon: Brain,
    voiceTone: 'Brutally honest, direct, witty friend — calls out slips and excuses without coddling.',
    memoryAuthority: 'Ultimate user authority: voice saves, updates, and deletes goals/notes live.',
    included: [
      'Brain Training Lab (Dual N-Back, 1–3 Back, Stroop, Trail-Making A/B, Go/No-Go, Number Span)',
      'Personal-best benchmarks & performance trends',
      'Direct profile & directives editor (no review queues or caregiver alerts)',
    ],
  },
  {
    id: 'helper',
    name: 'Helper',
    tagline: 'Daily organization & frictionless structure',
    icon: ListChecks,
    voiceTone: 'Crisp, practical personal assistant — clear reminders without nagging or lecturing.',
    memoryAuthority: 'Ultimate user authority: voice updates preferences and checklists immediately.',
    included: [
      'Interactive routine checklists (Leaving the House, Morning Routine, custom)',
      'Daily agenda, timers & focus drills',
      'Direct preferences & saved media library (no dementia alerts or approval queues)',
    ],
  },
  {
    id: 'caretaker',
    name: 'Caretaker',
    tagline: 'Family care console with memory guardrails',
    icon: ShieldCheck,
    voiceTone: 'Unhurried, warm, patient companion — never argues over delusions or disorientation.',
    memoryAuthority: 'Caregiver authority lock: voice cannot overwrite verified facts without approval.',
    included: [
      'Urgent-first review triage (facts, visitor/event claims, behavioral observations)',
      'Personalization knowledge base, hallucination guidance & review queue',
      'Proactive check-in calendar, CVLT assessment scorecard, family gallery & call slots',
    ],
  },
];

export function AccountSetupModal({
  initialAccount,
  isFirstRun,
  onComplete,
  onClose,
}: AccountSetupModalProps) {
  const [displayName, setDisplayName] = useState(initialAccount.display_name || '');
  const [primaryGoal, setPrimaryGoal] = useState(initialAccount.primary_goal || '');
  const [selectedTier, setSelectedTier] = useState<CareTier>('caretaker');
  const [saving, setSaving] = useState(false);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setSaving(true);
    try {
      await onComplete({
        display_name: displayName.trim() || (selectedTier === 'caretaker' ? 'Family Caregiver' : 'Alex'),
        primary_goal: primaryGoal.trim(),
        care_tier: selectedTier,
        onboarded: true,
      });
    } finally {
      setSaving(false);
    }
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Workspace plan and account setup"
      className="fixed inset-0 z-50 flex items-center justify-center no-scrollbar overflow-y-auto bg-slate-900/50 p-4 backdrop-blur-xs"
    >
      <div className="my-8 w-full max-w-4xl rounded-xl border border-slate-200 bg-white p-6 shadow-xl sm:p-8">
        <div className="flex items-start justify-between gap-4 border-b border-slate-100 pb-5">
          <div>
            <div className="text-xs font-semibold tracking-wider text-teal-700 uppercase">
              {isFirstRun ? 'Create Your Workspace' : 'Account & Plan Settings'}
            </div>
            <h2 className="mt-1 font-display text-2xl font-bold tracking-tight text-slate-900">
              Choose how your assistant operates
            </h2>
            <p className="mt-1 text-sm text-slate-600">
              Your plan shapes both voice personality and the tools shown in your workspace. You can switch plans anytime.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close setup"
            className="rounded-md p-2 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <form onSubmit={(e) => void handleSubmit(e)} className="mt-6 space-y-6">
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <label className="block">
              <span className="text-xs font-semibold text-slate-700">Your Name (or Speaker Name)</span>
              <input
                type="text"
                value={displayName}
                onChange={(e) => setDisplayName(e.target.value)}
                placeholder={selectedTier === 'caretaker' ? 'e.g. Maya (caring for Elena)' : 'e.g. Jordan'}
                className="mt-1.5 w-full rounded-md border border-slate-300 px-3.5 py-2 text-sm text-slate-900 focus:border-teal-600 focus:outline-none focus:ring-1 focus:ring-teal-600"
              />
            </label>
            <label className="block">
              <span className="text-xs font-semibold text-slate-700">Primary Goal (Optional)</span>
              <input
                type="text"
                value={primaryGoal}
                onChange={(e) => setPrimaryGoal(e.target.value)}
                placeholder={
                  selectedTier === 'coach'
                    ? 'e.g. Hit Dual 3-Back & beat 20s Trail-Making'
                    : selectedTier === 'helper'
                      ? 'e.g. Stay on top of morning & leaving routines'
                      : 'e.g. Track daily check-ins & gentle orientation'
                }
                className="mt-1.5 w-full rounded-md border border-slate-300 px-3.5 py-2 text-sm text-slate-900 focus:border-teal-600 focus:outline-none focus:ring-1 focus:ring-teal-600"
              />
            </label>
          </div>

          <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
            {PLAN_DETAILS.map((plan) => {
              const Icon = plan.icon;
              const isPaused = plan.id !== 'caretaker';
              const active = selectedTier === plan.id;
              return (
                <button
                  key={plan.id}
                  type="button"
                  disabled={isPaused}
                  onClick={() => {
                    if (!isPaused) setSelectedTier(plan.id);
                  }}
                  title={isPaused ? `${plan.name} mode is paused while focusing on Caretaker` : plan.tagline}
                  className={`flex flex-col rounded-lg border p-5 text-left transition-all ${
                    active
                      ? 'border-teal-700 bg-teal-50/40 ring-1 ring-teal-700'
                      : isPaused
                        ? 'cursor-not-allowed border-slate-200 bg-slate-50/70 opacity-55'
                        : 'border-slate-200 bg-white hover:border-slate-300 hover:bg-slate-50/60'
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <Icon className={`h-4 w-4 ${active ? 'text-teal-700' : 'text-slate-500'}`} />
                      <span className="font-display text-base font-bold text-slate-900">{plan.name}</span>
                    </div>
                    {active ? (
                      <Check className="h-4 w-4 text-teal-700" aria-hidden="true" />
                    ) : isPaused ? (
                      <span className="text-[11px] font-medium tracking-wider text-slate-400 uppercase">
                        Paused
                      </span>
                    ) : null}
                  </div>
                  <p className="mt-1 text-xs font-medium text-slate-600">{plan.tagline}</p>

                  <div className="mt-4 space-y-2 border-t border-slate-200/80 pt-3 text-xs text-slate-700">
                    <div>
                      <span className="font-semibold text-slate-900">Voice style:</span> {plan.voiceTone}
                    </div>
                    <div>
                      <span className="font-semibold text-slate-900">Memory authority:</span>{' '}
                      {plan.memoryAuthority}
                    </div>
                    <ul className="space-y-1 pt-1 text-slate-600">
                      {plan.included.map((feat) => (
                        <li key={feat} className="leading-snug">
                          · {feat}
                        </li>
                      ))}
                    </ul>
                  </div>
                </button>
              );
            })}
          </div>

          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 pt-5">
            <button
              type="button"
              onClick={onClose}
              className="text-xs font-medium text-slate-500 hover:text-slate-800"
            >
              {isFirstRun ? 'Skip for now & explore' : 'Cancel'}
            </button>
            <button
              type="submit"
              disabled={saving}
              className="rounded-md bg-teal-700 px-5 py-2.5 text-sm font-semibold text-white transition-colors hover:bg-teal-800 disabled:opacity-50"
            >
              {saving ? 'Saving workspace…' : `Continue in ${selectedTier[0].toUpperCase()}${selectedTier.slice(1)} Mode`}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
