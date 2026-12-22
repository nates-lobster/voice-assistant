import { useMemo, useState } from 'react';
import type { AssessmentRun, AssessmentScore } from '../types';
import { formatDateTime, formatShortDate, humanizeKey } from '../lib/format';

interface AssessmentsViewProps {
  scores: AssessmentScore[];
  runs: AssessmentRun[];
}

function extractPrimaryMetric(score: AssessmentScore): { value: number; max: number | null; label: string } | null {
  const m = score.metrics;
  for (const key of ['immediate_free_recall_count', 'score', 'total_score', 'correct_count']) {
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

export function AssessmentsView({ scores, runs }: AssessmentsViewProps) {
  const protocols = useMemo(
    () => Array.from(new Set(scores.map((s) => s.protocol_id))),
    [scores]
  );
  const [selectedProtocol, setSelectedProtocol] = useState<string>(protocols[0] ?? '');
  const [expandedRunId, setExpandedRunId] = useState<string | null>(null);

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

  // SVG chart dimensions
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
            Post-session rubric scores computed outside the live voice loop from saved exchange transcripts. For longitudinal observation only — not clinical diagnosis.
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
            No scored assessment runs recorded yet. Enable assessments and post-session analysis to populate longitudinal trends.
          </div>
        ) : (
          <div className="mt-4 overflow-x-auto">
            <svg
              viewBox={`0 0 ${width} ${height}`}
              className="h-56 w-full min-w-[460px]"
              role="img"
              aria-label={`Longitudinal chart for ${humanizeKey(activeProtocol)}`}
            >
              {/* Horizontal reference lines */}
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

      {/* Score history table with expandable exchange transcript */}
      <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white">
        <table className="w-full min-w-[640px] text-left text-sm">
          <thead className="border-b border-slate-200 text-xs font-medium text-slate-500">
            <tr>
              <th className="px-5 py-3">Date</th>
              <th className="px-5 py-3">Run</th>
              <th className="px-5 py-3 text-right">Result</th>
              <th className="px-5 py-3">Summary</th>
              <th className="px-5 py-3 text-right">Transcript</th>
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
                  return (
                    <tr key={sc.id} className="align-top">
                      <td className="px-5 py-3 text-slate-600 tabular-nums whitespace-nowrap">
                        {formatDateTime(sc.scored_at)}
                      </td>
                      <td className="px-5 py-3 font-mono text-xs text-slate-700 whitespace-nowrap">
                        {sc.run_id}
                      </td>
                      <td className="px-5 py-3 text-right font-mono text-xs font-medium text-slate-900 tabular-nums whitespace-nowrap">
                        {metric ? (metric.max !== null ? `${metric.value} / ${metric.max}` : metric.value) : '—'}
                      </td>
                      <td className="px-5 py-3 text-slate-700">
                        <div>{sc.summary_text || 'Rubric applied post-session.'}</div>
                        {expanded && run && (
                          <div className="mt-3 space-y-2 rounded-md border border-slate-200 bg-slate-50 p-3 text-xs">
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
                      </td>
                      <td className="px-5 py-3 text-right">
                        {run ? (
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
