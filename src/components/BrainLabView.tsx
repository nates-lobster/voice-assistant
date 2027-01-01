import { useMemo } from 'react';
import type { AssessmentRun, AssessmentScore, CoachGameScoreInput, CognitiveGameId } from '../types';
import { CoachGamesPanel } from './CoachGamesPanel';
import { AssessmentsView } from './AssessmentsView';

interface BrainLabViewProps {
  scores: AssessmentScore[];
  runs: AssessmentRun[];
  initialGame?: CognitiveGameId;
  onSaveScore: (payload: CoachGameScoreInput) => Promise<void>;
}

const BENCHMARK_CARDS: Array<{ id: CognitiveGameId; label: string; unit: string }> = [
  { id: 'dual_n_back', label: 'Dual N-Back Best', unit: '%' },
  { id: 'n_back', label: 'N-Back Best', unit: '%' },
  { id: 'number_span', label: 'Max Digit Span', unit: ' digits' },
  { id: 'stroop', label: 'Stroop Accuracy', unit: '%' },
  { id: 'trail_making', label: 'Fastest Trail', unit: 's' },
  { id: 'go_no_go', label: 'Go / No-Go Best', unit: '%' },
];

function bestMetricForProtocol(scores: AssessmentScore[], protocolId: CognitiveGameId): string {
  const matching = scores.filter((s) => s.protocol_id === protocolId);
  if (matching.length === 0) return '—';
  if (protocolId === 'trail_making') {
    const times = matching
      .map((s) => s.metrics.elapsed_s)
      .filter((v): v is number => typeof v === 'number' && Number.isFinite(v));
    if (times.length === 0) return '—';
    return `${Math.min(...times).toFixed(1)}`;
  }
  if (protocolId === 'number_span') {
    const spans = matching
      .map((s) => (typeof s.metrics.max_span === 'number' ? s.metrics.max_span : s.metrics.score))
      .filter((v): v is number => typeof v === 'number' && Number.isFinite(v));
    return spans.length ? String(Math.max(...spans)) : '—';
  }
  const accs = matching
    .map((s) => (typeof s.metrics.accuracy_pct === 'number' ? s.metrics.accuracy_pct : s.metrics.score))
    .filter((v): v is number => typeof v === 'number' && Number.isFinite(v));
  return accs.length ? String(Math.max(...accs)) : '—';
}

export function BrainLabView({ scores, runs, initialGame = 'dual_n_back', onSaveScore }: BrainLabViewProps) {
  const benchValues = useMemo(
    () =>
      BENCHMARK_CARDS.map((card) => ({
        ...card,
        value: bestMetricForProtocol(scores, card.id),
      })),
    [scores]
  );

  return (
    <div className="space-y-10">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight text-slate-900">Brain Training Lab</h1>
        <p className="mt-1 max-w-3xl text-sm text-slate-600">
          Direct cognitive drills for working memory, executive switching, interference control, and reaction speed. Every completed round logs structured metrics for longitudinal comparison.
        </p>
      </div>

      {/* Personal Best Benchmarks Strip */}
      <div className="grid grid-cols-2 border-y border-slate-200 bg-white sm:grid-cols-3 lg:grid-cols-6">
        {benchValues.map((item, idx) => (
          <div
            key={item.id}
            className={`px-4 py-4 ${idx > 0 ? 'border-t border-slate-200 lg:border-t-0 lg:border-l' : ''}`}
          >
            <div className="text-[11px] font-medium text-slate-500">{item.label}</div>
            <div className="mt-1.5 font-mono text-xl font-semibold tracking-tight text-slate-900 tabular-nums">
              {item.value === '—' ? '—' : `${item.value}${item.unit}`}
            </div>
          </div>
        ))}
      </div>

      {/* Interactive Drill Suite */}
      <CoachGamesPanel initialGame={initialGame} variant="light" onSaveScore={onSaveScore} />

      {/* Longitudinal Score Trends & History */}
      <div className="border-t border-slate-200 pt-8">
        <AssessmentsView scores={scores} runs={runs} />
      </div>
    </div>
  );
}
