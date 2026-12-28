/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import { useCallback, useEffect, useState } from 'react';
import {
  Activity,
  BookmarkCheck,
  LayoutDashboard,
  MessageSquareText,
  MonitorSmartphone,
  RefreshCw,
} from 'lucide-react';
import type {
  AssessmentRun,
  AssessmentScore,
  KioskScene,
  LiveSnapshot,
  MemoryCandidate,
  OverviewPayload,
  PatientFact,
  ScenePayload,
  SessionDetail,
  SessionRecord,
  SessionState,
  ViewId,
} from './types';
import { bridgeApi, probeBridge, subscribeLiveEvents } from './lib/api';
import {
  PREVIEW_CANDIDATES,
  PREVIEW_FACTS,
  PREVIEW_LIVE,
  PREVIEW_RUNS,
  PREVIEW_SCORES,
  PREVIEW_SESSIONS,
  PREVIEW_SESSION_DETAILS,
} from './lib/previewData';
import { OverviewView } from './components/OverviewView';
import { MemoryReviewView } from './components/MemoryReviewView';
import { SessionsView } from './components/SessionsView';
import { AssessmentsView } from './components/AssessmentsView';
import { TabletScreen } from './components/TabletScreen';

function getInitialRoute(): { view: ViewId; kiosk: boolean } {
  if (typeof window === 'undefined') return { view: 'overview', kiosk: false };
  const params = new URLSearchParams(window.location.search);
  const viewParam = params.get('view');
  const kiosk = params.get('kiosk') === '1' || params.get('kiosk') === 'true';
  if (viewParam === 'tablet' || viewParam === 'memory' || viewParam === 'sessions' || viewParam === 'assessments') {
    return { view: viewParam, kiosk };
  }
  return { view: 'overview', kiosk: false };
}

const NAV_ITEMS: Array<{ id: ViewId; label: string; icon: typeof LayoutDashboard }> = [
  { id: 'overview', label: 'Overview', icon: LayoutDashboard },
  { id: 'memory', label: 'Memory Review', icon: BookmarkCheck },
  { id: 'sessions', label: 'Sessions', icon: MessageSquareText },
  { id: 'assessments', label: 'Assessments', icon: Activity },
  { id: 'tablet', label: 'Tablet Screen', icon: MonitorSmartphone },
];

export default function App() {
  const initial = getInitialRoute();
  const [view, setView] = useState<ViewId>(initial.view);
  const [kiosk] = useState<boolean>(initial.kiosk);

  const [mode, setMode] = useState<'loading' | 'live' | 'preview'>('loading');
  const [sseConnected, setSseConnected] = useState(false);

  const [appName, setAppName] = useState('Care Assistant');
  const [live, setLive] = useState<LiveSnapshot>(PREVIEW_LIVE);
  const [sessions, setSessions] = useState<SessionRecord[]>([]);
  const [selectedSessionId, setSelectedSessionId] = useState<string | null>(null);
  const [sessionDetail, setSessionDetail] = useState<SessionDetail | null>(null);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [candidates, setCandidates] = useState<MemoryCandidate[]>([]);
  const [facts, setFacts] = useState<PatientFact[]>([]);
  const [scores, setScores] = useState<AssessmentScore[]>([]);
  const [runs, setRuns] = useState<AssessmentRun[]>([]);
  const [refreshing, setRefreshing] = useState(false);

  const loadLiveData = useCallback(async () => {
    const [ov, sessRes, candRes, factsRes, assessRes] = await Promise.all([
      bridgeApi.getOverview(),
      bridgeApi.getSessions(),
      bridgeApi.getCandidates(),
      bridgeApi.getFacts(),
      bridgeApi.getAssessments(),
    ]);
    setAppName(ov.app_name || 'Care Assistant');
    setLive(ov.live);
    setSessions(sessRes.sessions);
    setCandidates(candRes.candidates);
    setFacts(factsRes.facts);
    setScores(assessRes.scores);
    setRuns(assessRes.runs);
    setSelectedSessionId((prev) => prev ?? sessRes.sessions[0]?.session_id ?? null);
  }, []);

  const loadPreviewData = useCallback(() => {
    setAppName('Care Assistant');
    setLive(PREVIEW_LIVE);
    setSessions(PREVIEW_SESSIONS);
    setCandidates(PREVIEW_CANDIDATES);
    setFacts(PREVIEW_FACTS);
    setScores(PREVIEW_SCORES);
    setRuns(PREVIEW_RUNS);
    setSelectedSessionId((prev) => prev ?? PREVIEW_SESSIONS[0]?.session_id ?? null);
  }, []);

  useEffect(() => {
    let active = true;
    let unsubscribe: (() => void) | undefined;

    (async () => {
      const ok = await probeBridge();
      if (!active) return;
      if (ok) {
        try {
          await loadLiveData();
          if (!active) return;
          setMode('live');
          unsubscribe = subscribeLiveEvents({
            onSnapshot: (snap) => setLive(snap),
            onStatus: (payload) =>
              setLive((prev) => ({
                ...prev,
                state: payload.state,
                message: payload.message,
                session_id: payload.session_id,
                scene:
                  payload.state === 'idle' || payload.state === 'ended'
                    ? 'idle'
                    : prev.scene === 'idle' || (payload.state === 'connecting' && prev.scene === 'assessment_neutral')
                      ? 'active'
                      : prev.scene,
                updated_at: payload.updated_at,
              })),
            onTranscript: (turn) =>
              setLive((prev) => {
                const normalize = (s: string) =>
                  s.toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();
                const last = prev.recent_turns[prev.recent_turns.length - 1];
                const isDup =
                  last !== undefined &&
                  last.session_id === turn.session_id &&
                  last.role === turn.role &&
                  normalize(last.text) === normalize(turn.text);
                if (isDup) {
                  return prev;
                }
                return {
                  ...prev,
                  session_id: turn.session_id,
                  recent_turns: [...prev.recent_turns.slice(-39), turn],
                  updated_at: turn.timestamp,
                };
              }),
            onNotice: (payload) =>
              setLive((prev) => ({ ...prev, notice: payload.message, updated_at: payload.updated_at })),
            onScene: (payload) =>
              setLive((prev) => ({
                ...prev,
                scene: payload.scene,
                scene_payload: payload.scene_payload ?? {},
                updated_at: payload.updated_at,
              })),
            onVisualPrompt: (payload) =>
              setLive((prev) => ({
                ...prev,
                visual_prompt: payload.visual_prompt,
                updated_at: payload.updated_at,
              })),
            onDataUpdated: () => {
              void loadLiveData();
            },
            onConnectionChange: (connected) => setSseConnected(connected),
          });
          return;
        } catch {
          // Fall back to clearly labeled preview data if bridge stops responding.
        }
      }
      loadPreviewData();
      setMode('preview');
    })();

    return () => {
      active = false;
      if (unsubscribe) unsubscribe();
    };
  }, [loadLiveData, loadPreviewData]);

  useEffect(() => {
    if (!selectedSessionId) {
      setSessionDetail(null);
      return;
    }
    if (mode === 'preview') {
      setSessionDetail(PREVIEW_SESSION_DETAILS[selectedSessionId] ?? null);
      return;
    }
    if (mode !== 'live') return;

    let cancelled = false;
    setLoadingDetail(true);
    bridgeApi
      .getSessionDetail(selectedSessionId)
      .then((detail) => {
        if (!cancelled) setSessionDetail(detail);
      })
      .catch(() => {
        if (!cancelled) setSessionDetail(null);
      })
      .finally(() => {
        if (!cancelled) setLoadingDetail(false);
      });
    return () => {
      cancelled = true;
    };
  }, [mode, selectedSessionId]);

  const handleNavigate = (nextView: ViewId, sessionId?: string) => {
    setView(nextView);
    if (sessionId) setSelectedSessionId(sessionId);
  };

  const handleRefresh = async () => {
    if (mode !== 'live') return;
    setRefreshing(true);
    try {
      await loadLiveData();
    } finally {
      setRefreshing(false);
    }
  };

  const handleReviewCandidate = async (
    candidateId: number,
    decision: 'approved' | 'rejected' | 'contextualized',
    caregiverNote: string,
    promoteToFact: boolean
  ) => {
    if (mode === 'live') {
      await bridgeApi.reviewCandidate(candidateId, {
        decision,
        caregiver_note: caregiverNote,
        promote_to_fact: promoteToFact,
      });
      await loadLiveData();
      return;
    }

    const now = new Date().toISOString();
    const target = candidates.find((c) => c.id === candidateId);
    setCandidates((prev) =>
      prev.map((c) =>
        c.id === candidateId
          ? { ...c, status: decision, caregiver_note: caregiverNote, reviewed_at: now }
          : c
      )
    );
    if (target && decision === 'approved' && promoteToFact) {
      setFacts((prev) => {
        const nextFact: PatientFact = {
          fact_key: target.proposed_key,
          category: target.category,
          fact_value: target.proposed_value,
          source: 'caregiver_approved',
          updated_at: now,
        };
        const exists = prev.some((f) => f.fact_key === target.proposed_key);
        return exists
          ? prev.map((f) => (f.fact_key === target.proposed_key ? nextFact : f))
          : [...prev, nextFact];
      });
    }
  };

  const handleUpsertFact = async (factKey: string, category: string, factValue: string) => {
    if (mode === 'live') {
      await bridgeApi.upsertFact({ fact_key: factKey, category, fact_value: factValue });
      await loadLiveData();
      return;
    }
    const now = new Date().toISOString();
    setFacts((prev) => {
      const entry: PatientFact = {
        fact_key: factKey,
        category,
        fact_value: factValue,
        source: 'caregiver_dashboard',
        updated_at: now,
      };
      const exists = prev.some((f) => f.fact_key === factKey);
      return exists ? prev.map((f) => (f.fact_key === factKey ? entry : f)) : [...prev, entry];
    });
  };

  const handleSimulateState = (
    nextState: SessionState,
    nextScene?: KioskScene,
    message?: string,
    customPayload?: ScenePayload
  ) => {
    setLive((prev) => {
      const resolvedScene: KioskScene =
        nextScene ?? (nextState === 'idle' || nextState === 'ended' ? 'idle' : 'active');
      const weather = prev.scene_payload?.weather ?? 'Portland · 61°F · H:67° L:50°';
      const nextPayload = customPayload
        ? { weather, ...customPayload }
        : resolvedScene === 'choices'
          ? {
              weather,
              prompt: 'Would you like to try a short word game?',
              options: [
                { id: 'yes', label: 'Yes' },
                { id: 'later', label: 'Maybe later' },
              ],
            }
          : resolvedScene === 'assessment_neutral'
            ? { weather, label: 'Take your time' }
            : { weather };
      return {
        ...prev,
        state: nextState,
        message: message ?? '',
        scene: resolvedScene,
        scene_payload: nextPayload,
        updated_at: new Date().toISOString(),
      };
    });
  };

  const handleTabletAction = (payload: {
    type: string;
    paused?: boolean;
    id?: string;
    label?: string;
  }) => {
    if (mode === 'live') {
      void bridgeApi.sendAction(payload).catch(() => {});
      return;
    }
    if (payload.type === 'start_session') {
      handleSimulateState('connecting', 'active', '');
      window.setTimeout(() => handleSimulateState('listening', 'active', ''), 2200);
    } else if (payload.type === 'pause_audio') {
      handleSimulateState(payload.paused ? 'paused' : 'listening', 'active', '');
    } else if (payload.type === 'end_session') {
      handleSimulateState('idle', 'idle', '');
    } else if (payload.type === 'choice_selected') {
      setLive((prev) => ({
        ...prev,
        state: 'responding',
        scene: 'active',
        recent_turns: [
          ...prev.recent_turns.slice(-17),
          {
            session_id: prev.session_id ?? 'demo',
            role: 'user',
            text: payload.label || payload.id || 'Selected an option',
            timestamp: new Date().toISOString(),
          },
        ],
        updated_at: new Date().toISOString(),
      }));
    }
  };

  const pendingCandidates = candidates.filter((c) => c.status === 'pending');
  const overviewPayload: OverviewPayload = {
    app_name: appName,
    db_connected: mode === 'live',
    live,
    counts: {
      sessions: sessions.length,
      pending_candidates: pendingCandidates.length,
      verified_facts: facts.length,
      assessment_scores: scores.length,
    },
    latest_summary: sessions.find((s) => s.summary)?.summary ?? null,
    pending_candidates: pendingCandidates.slice(0, 6),
    recent_sessions: sessions,
  };

  if (view === 'tablet') {
    return (
      <TabletScreen
        live={live}
        kiosk={kiosk}
        previewMode={mode === 'preview'}
        onExit={() => setView('overview')}
        onAction={handleTabletAction}
        onSimulateState={mode === 'preview' ? handleSimulateState : undefined}
      />
    );
  }

  return (
    <div className="flex min-h-screen flex-col bg-[#f8fafc] md:flex-row">
      {/* Sidebar navigation */}
      <aside className="flex w-full flex-col border-b border-slate-200 bg-white md:w-60 md:shrink-0 md:border-b-0 md:border-r">
        <div className="flex h-16 items-center px-6">
          <button
            type="button"
            onClick={() => setView('overview')}
            className="font-display text-base font-bold tracking-tight text-slate-900 whitespace-nowrap shrink-0"
          >
            Care Assistant
          </button>
        </div>

        <nav className="flex gap-1 overflow-x-auto px-3 pb-3 md:flex-col md:overflow-visible md:pb-6" aria-label="Main navigation">
          {NAV_ITEMS.map(({ id, label, icon: Icon }) => {
            const active = view === id;
            return (
              <button
                key={id}
                type="button"
                onClick={() => setView(id)}
                className={`flex items-center gap-2.5 rounded-md px-3 py-2 text-left text-sm font-medium transition-colors whitespace-nowrap shrink-0 ${
                  active
                    ? 'bg-teal-50 text-teal-800'
                    : 'text-slate-600 hover:bg-slate-50 hover:text-slate-900'
                }`}
              >
                <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
                <span>{label}</span>
              </button>
            );
          })}
        </nav>

        <div className="mt-auto hidden border-t border-slate-100 px-6 py-4 text-xs text-slate-500 md:block">
          {mode === 'live'
            ? sseConnected
              ? 'Connected to local bridge'
              : 'Reconnecting to local bridge…'
            : 'Preview data · Offline mode'}
        </div>
      </aside>

      {/* Main workspace column */}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-16 items-center justify-between gap-6 border-b border-slate-200 bg-white px-6 lg:px-10">
          <div className="truncate text-sm text-slate-500">
            {mode === 'preview' ? 'Preview dataset · Connect local bridge for live SQLite records' : `${appName} · Local SQLite`}
          </div>

          <div className="flex items-center gap-3 shrink-0">
            {mode === 'live' && (
              <button
                type="button"
                onClick={() => void handleRefresh()}
                disabled={refreshing}
                className="inline-flex items-center gap-1.5 rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 transition-colors hover:bg-slate-50 disabled:opacity-50 whitespace-nowrap shrink-0"
              >
                <RefreshCw className={`h-3.5 w-3.5 ${refreshing ? 'animate-spin' : ''}`} aria-hidden="true" />
                Refresh
              </button>
            )}
            <button
              type="button"
              onClick={() => setView('tablet')}
              className="rounded-md bg-teal-700 px-3.5 py-1.5 text-xs font-medium text-white transition-colors hover:bg-teal-800 whitespace-nowrap shrink-0"
            >
              Open Tablet View
            </button>
          </div>
        </header>

        <main className="mx-auto w-full max-w-6xl flex-1 px-6 py-8 lg:px-10 lg:py-10">
          {mode === 'loading' ? (
            <div className="py-12 text-sm text-slate-500">Connecting…</div>
          ) : view === 'overview' ? (
            <OverviewView overview={overviewPayload} onNavigate={handleNavigate} />
          ) : view === 'memory' ? (
            <MemoryReviewView
              candidates={candidates}
              facts={facts}
              onReview={handleReviewCandidate}
              onUpsertFact={handleUpsertFact}
            />
          ) : view === 'sessions' ? (
            <SessionsView
              sessions={sessions}
              selectedSessionId={selectedSessionId}
              detail={sessionDetail}
              loadingDetail={loadingDetail}
              onSelectSession={setSelectedSessionId}
            />
          ) : (
            <AssessmentsView scores={scores} runs={runs} />
          )}
        </main>
      </div>
    </div>
  );
}
