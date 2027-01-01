import { useMemo, useState } from 'react';
import type { AssessmentRun, AssessmentScore } from '../types';
import { formatDateTime, formatShortDate, humanizeKey } from '../lib/format';

interface AssessmentsViewProps {
  scores: AssessmentScore[];
  runs: AssessmentRun[];
}

function numMetric(m: Record<string, unknown>, key: string): number | null {
  const v = m[key];
  return typeof v === 'number' && Number.isFinite(v) ? v : null;
}

function firstNumMetric(m: Record<string, unknown>, keys: string[]): number | null {
  for (const key of keys) {
    const v = m[key];
    if (typeof v === 'number' && Number.isFinite(v)) return v;
  }
  return null;
}

function extractPrimaryMetric(score: AssessmentScore): { value: number; max: number | null; label: string } | null {
  const m = score.metrics;
  const cvltTotal = firstNumMetric(m, ['trials_1_5_total', 'trials_1_to_5_total']);
  if (cvltTotal !== null) {
    return { value: cvltTotal, max: 80, label: 'Trials 1–5 Total' };
  }
  if (score.protocol_id === 'trail_making' && typeof m.elapsed_s === 'number' && Number.isFinite(m.elapsed_s)) {
    return { value: m.elapsed_s, max: null, label: 'Completion (sec)' };
  }
  if (typeof m.accuracy_pct === 'number' && Number.isFinite(m.accuracy_pct) && score.protocol_id !== 'number_span') {
    return { value: m.accuracy_pct, max: 100, label: 'Accuracy (%)' };
  }
  for (const key of ['immediate_free_recall_count', 'max_span', 'score', 'total_score', 'correct_count']) {
    const raw = m[key];
    if (typeof raw === 'number' && Number.isFinite(raw)) {
      const target =
        typeof m.target_count === 'number' && m.target_count > 0
          ? m.target_count
          : typeof m.max_score === 'number' && m.max_score > 0
            ? m.max_score
            : null;
      return { value: raw, max: target, label: humanizeKey(key) };
    }
  }
  for (const [k, v] of Object.entries(m)) {
    if (typeof v === 'number' && Number.isFinite(v)) {
      return { value: v, max: null, label: humanizeKey(k) };
    }
  }
  return null;
}

function isCvltScore(score: AssessmentScore | undefined): boolean {
  if (!score) return false;
  return (
    score.protocol_id.includes('cvlt') ||
    typeof score.metrics.trials_1_5_total === 'number' ||
    typeof score.metrics.trials_1_to_5_total === 'number'
  );
}

export function AssessmentsView({ scores, runs }: AssessmentsViewProps) {
  const protocols = useMemo(
    () => Array.from(new Set(scores.map((s) => s.protocol_id))),
    [scores]
  );
  const [selectedProtocol, setSelectedProtocol] = useState<string>(protocols[0] ?? '');
  const [expandedRunId, setExpandedRunId] = useState<string | null>(null);
  const [selectedCvltRunId, setSelectedCvltRunId] = useState<string | null>(null);

  const activeProtocol = protocols.includes(selectedProtocol) ? selectedProtocol : protocols[0] ?? '';

  const filteredScores = useMemo(
    () =>
      scores
        .filter((s) => !activeProtocol || s.protocol_id === activeProtocol)
        .slice()
        .sort((a, b) => new Date(a.scored_at).getTime() - new Date(b.scored_at).getTime()),
    [scores, activeProtocol]
  );

  const chartPoints = useMemo(() => {
    return filteredScores
      .map((s) => {
        const metric = extractPrimaryMetric(s);
        return metric ? { score: s, ...metric } : null;
      })
      .filter((x): x is NonNullable<typeof x> => x !== null);
  }, [filteredScores]);

  const runById = useMemo(() => {
    const map = new Map<string, AssessmentRun>();
    for (const run of runs) map.set(run.run_id, run);
    return map;
  }, [runs]);

  const activeCvltScore = useMemo(() => {
    const cvltList = filteredScores.filter((s) => isCvltScore(s));
    if (cvltList.length === 0) return null;
    if (selectedCvltRunId) {
      const match = cvltList.find((s) => s.run_id === selectedCvltRunId);
      if (match) return match;
    }
    return cvltList[cvltList.length - 1];
  }, [filteredScores, selectedCvltRunId]);

  const width = 680;
  const height = 220;
  const padX = 46;
  const padY = 26;
  const innerW = width - padX * 2;
  const innerH = height - padY * 2;

  const maxVal = Math.max(
    1,
    ...chartPoints.map((p) => (p.max !== null ? p.max : p.value))
  );

  const coords = chartPoints.map((pt, i) => {
    const x =
      chartPoints.length === 1
        ? padX + innerW / 2
        : padX + (i / (chartPoints.length - 1)) * innerW;
    const y = padY + innerH - (pt.value / maxVal) * innerH;
    return { x, y, pt };
  });

  const linePath = coords.map((c, i) => `${i === 0 ? 'M' : 'L'} ${c.x.toFixed(1)} ${c.y.toFixed(1)}`).join(' ');
  const areaPath =
    coords.length > 1
      ? `${linePath} L ${coords[coords.length - 1].x.toFixed(1)} ${(padY + innerH).toFixed(1)} L ${coords[0].x.toFixed(1)} ${(padY + innerH).toFixed(1)} Z`
      : '';

  return (
    <div className="space-y-8">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-slate-900">Assessment Trends</h1>
          <p className="mt-1 max-w-2xl text-sm text-slate-600">
            Structured verbal learning metrics (CVLT-style trials, recall consistency, delays, recognition) and Coach brain game scores stored outside the live voice loop. Longitudinal observation only — not clinical diagnosis.
          </p>
        </div>

        {protocols.length > 0 && (
          <select
            value={activeProtocol}
            onChange={(e) => setSelectedProtocol(e.target.value)}
            aria-label="Assessment protocol"
            className="rounded-md border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-teal-600 focus:outline-none focus:ring-1 focus:ring-teal-600"
          >
            {protocols.map((pid) => (
              <option key={pid} value={pid}>
                {humanizeKey(pid)}
              </option>
            ))}
          </select>
        )}
      </div>

      {/* Longitudinal trend SVG chart */}
      <section className="rounded-lg border border-slate-200 bg-white p-6">
        <div className="flex items-baseline justify-between gap-4">
          <h2 className="text-base font-semibold text-slate-900">
            {activeProtocol ? humanizeKey(activeProtocol) : 'No protocol selected'}
          </h2>
          {chartPoints.length > 0 && (
            <span className="text-xs text-slate-500">
              {chartPoints[0].label} over {chartPoints.length} run{chartPoints.length === 1 ? '' : 's'}
            </span>
          )}
        </div>

        {coords.length === 0 ? (
          <div className="py-12 text-center text-sm text-slate-500">
            No scored assessment runs recorded yet. Complete a CVLT assessment or Coach brain game to populate trends.
          </div>
        ) : (
          <div className="mt-4 no-scrollbar overflow-x-auto">
            <svg
              viewBox={`0 0 ${width} ${height}`}
              className="h-56 w-full min-w-[460px]"
              role="img"
              aria-label={`Longitudinal chart for ${humanizeKey(activeProtocol)}`}
            >
              {[0, 0.5, 1].map((ratio) => {
                const y = padY + innerH - ratio * innerH;
                const val = Math.round(ratio * maxVal * 10) / 10;
                return (
                  <g key={ratio}>
                    <line
                      x1={padX}
                      x2={width - padX}
                      y1={y}
                      y2={y}
                      stroke="#e2e8f0"
                      strokeWidth="1"
                    />
                    <text
                      x={padX - 10}
                      y={y + 4}
                      textAnchor="end"
                      fill="#64748b"
                      fontSize="11"
                      fontFamily="JetBrains Mono, monospace"
                    >
                      {val}
                    </text>
                  </g>
                );
              })}

              {areaPath && <path d={areaPath} fill="#0f766e" fillOpacity="0.08" />}
              {linePath && (
                <path
                  d={linePath}
                  fill="none"
                  stroke="#0f766e"
                  strokeWidth="2.5"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                />
              )}

              {coords.map(({ x, y, pt }) => (
                <g key={pt.score.id}>
                  <circle cx={x} cy={y} r="5" fill="#ffffff" stroke="#0f766e" strokeWidth="2.5" />
                  <text
                    x={x}
                    y={y - 12}
                    textAnchor="middle"
                    fill="#0f172a"
                    fontSize="11"
                    fontFamily="JetBrains Mono, monospace"
                  >
                    {pt.max !== null ? `${pt.value}/${pt.max}` : pt.value}
                  </text>
                  <text
                    x={x}
                    y={height - 6}
                    textAnchor="middle"
                    fill="#64748b"
                    fontSize="11"
                    fontFamily="Plus Jakarta Sans, sans-serif"
                  >
                    {formatShortDate(pt.score.scored_at)}
                  </text>
                </g>
              ))}
            </svg>
          </div>
        )}
      </section>

      {/* Structured CVLT Scorecard */}
      {activeCvltScore && (
        <section className="rounded-lg border border-slate-200 bg-white p-6 space-y-6">
          <div className="flex flex-wrap items-baseline justify-between gap-3 border-b border-slate-100 pb-4">
            <div>
              <h2 className="text-base font-semibold text-slate-900">
                CVLT-Style Memory Scorecard
              </h2>
              <p className="mt-0.5 text-xs text-slate-500">
                Run <span className="font-mono text-slate-700">{activeCvltScore.run_id}</span> ·{' '}
                {formatDateTime(activeCvltScore.scored_at)}
              </p>
            </div>
            <div className="font-mono text-xs text-slate-600 tabular-nums">
              {activeCvltScore.analyzer_model || 'cvlt-scorer'}
            </div>
          </div>

          <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
            {/* Trials 1-5 Learning Curve */}
            <div className="space-y-3 lg:col-span-5">
              <div className="flex items-baseline justify-between">
                <h3 className="text-xs font-semibold tracking-wide text-slate-500 uppercase">
                  Trials 1–5 Learning Curve
                </h3>
                <span className="font-mono text-xs text-slate-700 tabular-nums">
                  {firstNumMetric(activeCvltScore.metrics, ['trials_1_5_total', 'trials_1_to_5_total']) ?? '—'} / 80
                </span>
              </div>
              <div className="grid grid-cols-5 items-end gap-2 rounded-md border border-slate-100 bg-slate-50/70 px-4 pt-5 pb-3 h-40">
                {[1, 2, 3, 4, 5].map((t) => {
                  const val = numMetric(activeCvltScore.metrics, `trial_${t}_count`) ?? 0;
                  const pct = Math.min(100, Math.round((val / 16) * 100));
                  return (
                    <div key={t} className="flex h-full flex-col items-center justify-end gap-1.5">
                      <span className="font-mono text-xs font-medium text-slate-800 tabular-nums">
                        {val}
                      </span>
                      <div className="w-full max-w-[34px] rounded-t-sm bg-teal-600" style={{ height: `${Math.max(8, pct)}%` }} />
                      <span className="font-mono text-[11px] text-slate-500">T{t}</span>
                    </div>
                  );
                })}
              </div>
            </div>

            {/* Key CVLT Indices */}
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:col-span-7">
              {[
                {
                  label: 'Learning Slope',
                  value: activeCvltScore.metrics.learning_slope ?? '—',
                  suffix: ' words (T5−T1)',
                },
                {
                  label: 'List B (Interference)',
                  value:
                    firstNumMetric(activeCvltScore.metrics, ['list_b_interference_count', 'list_b_count']) ?? '—',
                  suffix: '/16',
                },
                {
                  label: 'Short Delay (Free / Cued)',
                  value: `${activeCvltScore.metrics.short_delay_free_count ?? '—'} / ${activeCvltScore.metrics.short_delay_cued_count ?? '—'}`,
                  suffix: '',
                },
                {
                  label: 'Long Delay (Free / Cued)',
                  value: `${activeCvltScore.metrics.long_delay_free_count ?? '—'} / ${activeCvltScore.metrics.long_delay_cued_count ?? '—'}`,
                  suffix: '',
                },
                {
                  label: 'Long-Delay Retention',
                  value:
                    firstNumMetric(activeCvltScore.metrics, ['long_delay_retention_pct', 'retention_pct']) ?? '—',
                  suffix: '%',
                },
                {
                  label: 'Recall Consistency',
                  value: activeCvltScore.metrics.recall_consistency_pct ?? '—',
                  suffix: '%',
                },
                {
                  label: 'Semantic / Serial Clustering',
                  value: `${activeCvltScore.metrics.semantic_clustering_pairs ?? 0} / ${activeCvltScore.metrics.serial_clustering_pairs ?? 0}`,
                  suffix: ' pairs',
                },
                {
                  label: 'Perseverations & Intrusions',
                  value: `${activeCvltScore.metrics.perseverations_count ?? 0} P · ${activeCvltScore.metrics.intrusions_total ?? activeCvltScore.metrics.cross_list_intrusions_count ?? activeCvltScore.metrics.intrusions_count ?? 0} I`,
                  suffix: '',
                },
                {
                  label: 'Recognition (Hits / FP / d)',
                  value: `${activeCvltScore.metrics.recognition_hits ?? '—'} / ${activeCvltScore.metrics.recognition_false_positives ?? 0} / ${activeCvltScore.metrics.recognition_discriminability ?? '—'}`,
                  suffix: '',
                },
              ].map((cell) => (
                <div key={cell.label} className="rounded-md border border-slate-200 px-3.5 py-2.5">
                  <div className="text-[11px] font-medium text-slate-500">{cell.label}</div>
                  <div className="mt-1 font-mono text-sm font-semibold text-slate-900 tabular-nums">
                    {String(cell.value)}
                    {cell.value !== '—' ? cell.suffix : ''}
                  </div>
                </div>
              ))}
            </div>
          </div>

          {firstNumMetric(activeCvltScore.metrics, ['primacy_total', 'primacy_count']) !== null && (
            <div className="flex flex-wrap items-center gap-x-6 gap-y-1 border-t border-slate-100 pt-3 text-xs text-slate-600">
              <span>Serial position distribution (Trials 1–5):</span>
              <span className="font-mono tabular-nums">
                Primacy: {String(firstNumMetric(activeCvltScore.metrics, ['primacy_total', 'primacy_count']) ?? 0)}
              </span>
              <span className="font-mono tabular-nums">
                Middle: {String(firstNumMetric(activeCvltScore.metrics, ['middle_total', 'middle_count']) ?? 0)}
              </span>
              <span className="font-mono tabular-nums">
                Recency: {String(firstNumMetric(activeCvltScore.metrics, ['recency_total', 'recency_count']) ?? 0)}
              </span>
            </div>
          )}
        </section>
      )}

      {/* Score history table with expandable phase breakdown & transcript */}
      <div className="no-scrollbar overflow-x-auto rounded-lg border border-slate-200 bg-white">
        <table className="w-full min-w-[640px] text-left text-sm">
          <thead className="border-b border-slate-200 text-xs font-medium text-slate-500">
            <tr>
              <th className="px-5 py-3">Date</th>
              <th className="px-5 py-3">Run</th>
              <th className="px-5 py-3 text-right">Result</th>
              <th className="px-5 py-3">Summary</th>
              <th className="px-5 py-3 text-right">Inspect</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {filteredScores.length === 0 ? (
              <tr>
                <td colSpan={5} className="px-5 py-6 text-center text-slate-500">
                  No scored entries yet.
                </td>
              </tr>
            ) : (
              filteredScores
                .slice()
                .reverse()
                .map((sc) => {
                  const metric = extractPrimaryMetric(sc);
                  const run = runById.get(sc.run_id);
                  const expanded = expandedRunId === sc.run_id;
                  const rawBreakdown = sc.rationale?.phase_breakdown;
                  const breakdownEntries: Array<{
                    phase_id: string;
                    label: string;
                    recalled: string[];
                    perseverations?: number;
                    intrusions?: string[];
                  }> = Array.isArray(rawBreakdown)
                    ? rawBreakdown.map((entry) => {
                        const row = entry as Record<string, unknown>;
                        const pid = String(row.phase_id ?? 'phase');
                        return {
                          phase_id: pid,
                          label: String(row.label ?? humanizeKey(pid)),
                          recalled: Array.isArray(row.recalled_words)
                            ? row.recalled_words.map(String)
                            : Array.isArray(row.recalled)
                              ? row.recalled.map(String)
                              : [],
                          perseverations: typeof row.perseverations === 'number' ? row.perseverations : undefined,
                          intrusions: Array.isArray(row.intrusions) ? row.intrusions.map(String) : undefined,
                        };
                      })
                    : rawBreakdown && typeof rawBreakdown === 'object'
                      ? Object.entries(rawBreakdown as Record<string, Record<string, unknown>>).map(
                          ([phaseId, info]) => ({
                            phase_id: phaseId,
                            label: humanizeKey(phaseId),
                            recalled: Array.isArray(info?.recalled_words)
                              ? info.recalled_words.map(String)
                              : Array.isArray(info?.recalled)
                                ? info.recalled.map(String)
                                : [],
                          })
                        )
                      : [];

                  return (
                    <tr key={sc.id} className="align-top">
                      <td className="px-5 py-3 text-slate-600 tabular-nums whitespace-nowrap">
                        {formatDateTime(sc.scored_at)}
                      </td>
                      <td className="px-5 py-3 font-mono text-xs text-slate-700 whitespace-nowrap">
                        {isCvltScore(sc) ? (
                          <button
                            type="button"
                            onClick={() => setSelectedCvltRunId(sc.run_id)}
                            className="underline decoration-slate-300 hover:text-teal-700"
                          >
                            {sc.run_id}
                          </button>
                        ) : (
                          sc.run_id
                        )}
                      </td>
                      <td className="px-5 py-3 text-right font-mono text-xs font-medium text-slate-900 tabular-nums whitespace-nowrap">
                        {metric ? (metric.max !== null ? `${metric.value} / ${metric.max}` : metric.value) : '—'}
                      </td>
                      <td className="px-5 py-3 text-slate-700">
                        <div>{sc.summary_text || 'Rubric applied post-session.'}</div>
                        {expanded && (
                          <div className="mt-3 space-y-3 rounded-md border border-slate-200 bg-slate-50 p-3 text-xs">
                            {breakdownEntries.length > 0 && (
                              <div className="space-y-1.5">
                                <div className="font-semibold text-slate-700">Phase Breakdown</div>
                                {breakdownEntries.map((entry) => (
                                  <div key={entry.phase_id} className="text-slate-700">
                                    <span className="font-mono font-medium">{entry.label}:</span>{' '}
                                    {entry.recalled.length > 0
                                      ? entry.recalled.join(', ')
                                      : 'No target words matched'}
                                    {entry.intrusions && entry.intrusions.length > 0
                                      ? ` · Intrusions: ${entry.intrusions.join(', ')}`
                                      : ''}
                                    {entry.perseverations ? ` · Perseverations: ${entry.perseverations}` : ''}
                                  </div>
                                ))}
                              </div>
                            )}

                            {run && (
                              <div className="space-y-1.5 border-t border-slate-200 pt-2">
                                {run.adherence_notes && (
                                  <div className="text-slate-600">Delivery note: {run.adherence_notes}</div>
                                )}
                                {run.exchange_transcript.length === 0 ? (
                                  <div className="text-slate-500">No exchange turns captured.</div>
                                ) : (
                                  run.exchange_transcript.map((turn, idx) => (
                                    <div key={idx} className="text-slate-800">
                                      <span className="font-semibold">
                                        {turn.role === 'user' ? 'Speaker' : 'Assistant'}:
                                      </span>{' '}
                                      {turn.text}
                                    </div>
                                  ))
                                )}
                              </div>
                            )}
                          </div>
                        )}
                      </td>
                      <td className="px-5 py-3 text-right">
                        {run || breakdownEntries.length > 0 ? (
                          <button
                            type="button"
                            onClick={() => setExpandedRunId(expanded ? null : sc.run_id)}
                            className="text-xs font-medium text-teal-700 hover:text-teal-800 whitespace-nowrap shrink-0"
                          >
                            {expanded ? 'Hide' : 'Inspect'}
                          </button>
                        ) : (
                          <span className="text-xs text-slate-400">—</span>
                        )}
                      </td>
                    </tr>
                  );
                })
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
