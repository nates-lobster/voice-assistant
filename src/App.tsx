/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Activity,
  BookmarkCheck,
  Brain,
  Calendar,
  Images,
  LayoutDashboard,
  MessageSquareText,
  RefreshCw,
  UserCog,
} from 'lucide-react';
import type {
  AccountProfile,
  AssessmentRun,
  AssessmentScore,
  CalendarResponse,
  CareChecklist,
  CareTier,
  CoachGameScoreInput,
  CognitiveGameId,
  GalleryItem,
  KioskScene,
  LiveSnapshot,
  MemoryCandidate,
  OverviewPayload,
  PatientFact,
  ReviewItem,
  ScenePayload,
  ScheduledCheckin,
  SessionDetail,
  SessionRecord,
  SessionState,
  TranscriptTurn,
  ViewId,
} from './types';
import { bridgeApi, probeBridge, subscribeLiveEvents } from './lib/api';
import {
  PREVIEW_CALENDAR_CHECKINS,
  PREVIEW_CANDIDATES,
  PREVIEW_CHECKLISTS,
  PREVIEW_FACTS,
  PREVIEW_FREQUENCY_14D,
  PREVIEW_GALLERY,
  PREVIEW_LIVE,
  PREVIEW_REVIEW_ITEMS,
  PREVIEW_RUNS,
  PREVIEW_SCORES,
  PREVIEW_SESSIONS,
  PREVIEW_SESSION_DETAILS,
} from './lib/previewData';
import { OverviewView, type ReviewItemOutcome } from './components/OverviewView';
import { PersonalizationView } from './components/PersonalizationView';
import { CalendarView } from './components/CalendarView';
import { GalleryView } from './components/GalleryView';
import { SessionsView } from './components/SessionsView';
import { AssessmentsView } from './components/AssessmentsView';
import { BrainLabView } from './components/BrainLabView';
import { AccountSetupModal } from './components/AccountSetupModal';
import { TabletScreen } from './components/TabletScreen';

function todayIsoDate(): string {
  return new Date().toISOString().slice(0, 10);
}

const ACCOUNT_STORAGE_KEY = 'memory_assistant_account_v1';

const DEFAULT_ACCOUNT: AccountProfile = {
  display_name: '',
  primary_goal: '',
  care_tier: 'caretaker',
  onboarded: false,
};

function readLocalAccount(): AccountProfile | null {
  if (typeof window === 'undefined') return null;
  try {
    const raw = window.localStorage.getItem(ACCOUNT_STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<AccountProfile>;
    return {
      display_name: typeof parsed.display_name === 'string' ? parsed.display_name : '',
      primary_goal: typeof parsed.primary_goal === 'string' ? parsed.primary_goal : '',
      care_tier: 'caretaker',
      onboarded: Boolean(parsed.onboarded),
      updated_at: parsed.updated_at,
    };
  } catch {
    return null;
  }
}

function writeLocalAccount(account: AccountProfile): void {
  if (typeof window === 'undefined') return;
  try {
    window.localStorage.setItem(ACCOUNT_STORAGE_KEY, JSON.stringify(account));
  } catch {
    // Ignore storage quota issues.
  }
}

function filterTurnsAfterLoad<T extends { timestamp?: string }>(turns: T[], cutoff: number): T[] {
  if (!cutoff || !Array.isArray(turns)) return turns;
  return turns.filter((turn) => {
    const ts = Date.parse(turn.timestamp ?? '');
    return Number.isNaN(ts) || ts >= cutoff;
  });
}

function getInitialRoute(): { view: ViewId; kiosk: boolean } {
  if (typeof window === 'undefined') return { view: 'overview', kiosk: false };
  const params = new URLSearchParams(window.location.search);
  const viewParam = params.get('view');
  const kiosk = params.get('kiosk') === '1' || params.get('kiosk') === 'true';
  if (
    viewParam === 'tablet' ||
    viewParam === 'brain_lab' ||
    viewParam === 'calendar' ||
    viewParam === 'personalization' ||
    viewParam === 'memory' ||
    viewParam === 'gallery' ||
    viewParam === 'sessions' ||
    viewParam === 'assessments'
  ) {
    return {
      view: viewParam === 'memory' ? 'personalization' : viewParam,
      kiosk,
    };
  }
  return { view: 'overview', kiosk: false };
}

type NavItem = { id: ViewId; label: string; icon: typeof LayoutDashboard };

function getNavItemsForTier(tier: CareTier): NavItem[] {
  if (tier === 'coach') {
    return [
      { id: 'overview', label: 'Overview', icon: LayoutDashboard },
      { id: 'brain_lab', label: 'Brain Lab', icon: Brain },
      { id: 'personalization', label: 'Profile & Directives', icon: BookmarkCheck },
      { id: 'sessions', label: 'Sessions', icon: MessageSquareText },
    ];
  }
  if (tier === 'helper') {
    return [
      { id: 'overview', label: 'Overview', icon: LayoutDashboard },
      { id: 'calendar', label: 'Agenda & Checklists', icon: Calendar },
      { id: 'brain_lab', label: 'Focus Drills', icon: Brain },
      { id: 'personalization', label: 'Preferences & Notes', icon: BookmarkCheck },
      { id: 'sessions', label: 'Sessions', icon: MessageSquareText },
      { id: 'gallery', label: 'Library', icon: Images },
    ];
  }
  return [
    { id: 'overview', label: 'Overview', icon: LayoutDashboard },
    { id: 'calendar', label: 'Calendar & Checklists', icon: Calendar },
    { id: 'brain_lab', label: 'Brain Lab', icon: Brain },
    { id: 'personalization', label: 'Personalization', icon: BookmarkCheck },
    { id: 'assessments', label: 'Assessments', icon: Activity },
    { id: 'sessions', label: 'Sessions', icon: MessageSquareText },
    { id: 'gallery', label: 'Gallery', icon: Images },
  ];
}

const TIER_OPTIONS: Array<{ id: CareTier; label: string; hint: string; enabled: boolean }> = [
  { id: 'coach', label: 'Coach', hint: 'Paused while focusing on Caretaker mode', enabled: false },
  { id: 'helper', label: 'Helper', hint: 'Paused while focusing on Caretaker mode', enabled: false },
  { id: 'caretaker', label: 'Caretaker', hint: 'Full care console + Brain Lab & checklists', enabled: true },
];

export default function App() {
  const initial = getInitialRoute();
  const [view, setView] = useState<ViewId>(initial.view);
  const [kiosk] = useState<boolean>(initial.kiosk);

  const [mode, setMode] = useState<'loading' | 'live' | 'preview'>('loading');
  const [sseConnected, setSseConnected] = useState(false);

  const [careTier, setCareTier] = useState<CareTier>('caretaker');
  const [account, setAccount] = useState<AccountProfile>(DEFAULT_ACCOUNT);
  const [showAccountModal, setShowAccountModal] = useState(false);
  const [selectedGame, setSelectedGame] = useState<CognitiveGameId>('dual_n_back');

  const [live, setLive] = useState<LiveSnapshot>(PREVIEW_LIVE);
  // Turns older than this are never displayed (page load / new activity), even though
  // they stay in the model's context.
  const loadCutoffRef = useRef<number>(0);
  const [sessions, setSessions] = useState<SessionRecord[]>([]);
  const [selectedSessionId, setSelectedSessionId] = useState<string | null>(null);
  const [sessionDetail, setSessionDetail] = useState<SessionDetail | null>(null);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [candidates, setCandidates] = useState<MemoryCandidate[]>([]);
  const [facts, setFacts] = useState<PatientFact[]>([]);
  const [galleryItems, setGalleryItems] = useState<GalleryItem[]>([]);
  const [reviewItems, setReviewItems] = useState<ReviewItem[]>([]);
  const [scores, setScores] = useState<AssessmentScore[]>([]);
  const [runs, setRuns] = useState<AssessmentRun[]>([]);
  const [selectedDate, setSelectedDate] = useState<string>(todayIsoDate);
  const [calendar, setCalendar] = useState<CalendarResponse>({
    date: todayIsoDate(),
    scheduled_checkins: PREVIEW_CALENDAR_CHECKINS,
    scheduled_jobs: [],
    sessions_on_date: [],
    frequency_14d: PREVIEW_FREQUENCY_14D,
    total_sessions_7d: 14,
    preferred_timing: null,
    due_prompt_notes: PREVIEW_CALENDAR_CHECKINS,
  });
  const [checklists, setChecklists] = useState<CareChecklist[]>(PREVIEW_CHECKLISTS);
  const [refreshing, setRefreshing] = useState(false);

  const loadLiveData = useCallback(
    async (dateOverride?: string) => {
      const targetDate = dateOverride ?? selectedDate;
      const [ov, sessRes, candRes, factsRes, assessRes, galleryRes, reviewRes, calRes, chkRes, accRes] =
        await Promise.all([
          bridgeApi.getOverview(),
          bridgeApi.getSessions(),
          bridgeApi.getCandidates(),
          bridgeApi.getFacts(),
          bridgeApi.getAssessments(),
          bridgeApi.getGallery(),
          bridgeApi.getReviewItems('pending'),
          bridgeApi.getCalendar(targetDate),
          bridgeApi.getChecklists(true),
          bridgeApi.getAccount().catch(() => null),
        ]);
      setCareTier('caretaker');
      if (accRes) {
        setAccount({ ...accRes, care_tier: 'caretaker' });
      }
      setLive(ov.live);
      setSessions(sessRes.sessions);
      setCandidates(candRes.candidates);
      setFacts(factsRes.facts);
      setScores(assessRes.scores);
      setRuns(assessRes.runs);
      setGalleryItems(galleryRes.items);
      setReviewItems(reviewRes.items);
      setCalendar(calRes);
      setChecklists(chkRes.checklists);
      setSelectedSessionId((prev) => prev ?? sessRes.sessions[0]?.session_id ?? null);
      return accRes;
    },
    [selectedDate]
  );

  const loadPreviewData = useCallback(() => {
    const stored = readLocalAccount();
    const resolvedAccount = stored ?? DEFAULT_ACCOUNT;
    setAccount(resolvedAccount);
    setCareTier(resolvedAccount.care_tier);
    setLive({ ...PREVIEW_LIVE, care_tier: resolvedAccount.care_tier });
    setSessions(PREVIEW_SESSIONS);
    setCandidates(PREVIEW_CANDIDATES);
    setFacts(PREVIEW_FACTS);
    setGalleryItems(PREVIEW_GALLERY);
    setReviewItems(PREVIEW_REVIEW_ITEMS);
    setScores(PREVIEW_SCORES);
    setRuns(PREVIEW_RUNS);
    setCalendar({
      date: todayIsoDate(),
      scheduled_checkins: PREVIEW_CALENDAR_CHECKINS,
      scheduled_jobs: [],
      sessions_on_date: PREVIEW_SESSIONS.filter((s) => s.started_at.startsWith(todayIsoDate())),
      frequency_14d: PREVIEW_FREQUENCY_14D,
      total_sessions_7d: 14,
      preferred_timing: {
        pref_key: 'adaptive_proactive_timing',
        pref_value: { preferred_hour: 9 },
        rationale: 'Morning check-ins around 09:00 align with sunroom tea routine.',
        updated_at: '2026-12-28T09:00:00Z',
      },
      due_prompt_notes: PREVIEW_CALENDAR_CHECKINS.filter((c) => c.status === 'scheduled'),
    });
    setChecklists(PREVIEW_CHECKLISTS);
    setSelectedSessionId((prev) => prev ?? PREVIEW_SESSIONS[0]?.session_id ?? null);
    return resolvedAccount;
  }, []);

  useEffect(() => {
    let active = true;
    let unsubscribe: (() => void) | undefined;

    (async () => {
      const ok = await probeBridge();
      if (!active) return;
      if (ok) {
        try {
          const accRes = await loadLiveData();
          if (!active) return;
          setMode('live');
          if (accRes && !accRes.onboarded && !initial.kiosk && initial.view !== 'tablet') {
            setShowAccountModal(true);
          }
          unsubscribe = subscribeLiveEvents({
            onSnapshot: (snap) =>
              setLive((prev) => {
                // A fresh page load must not replay the previous conversation on screen.
                // The dialog stays in the LLM context; only the visible transcript resets.
                const first = prev.session_id === null && prev.recent_turns.length === 0;
                if (first) loadCutoffRef.current = Date.now();
                return {
                  ...snap,
                  recent_turns: filterTurnsAfterLoad(snap.recent_turns, loadCutoffRef.current),
                };
              }),
            onStatus: (payload) =>
              setLive((prev) => {
                const isNewSession =
                  (Boolean(payload.session_id) && payload.session_id !== prev.session_id) ||
                  ((prev.state === 'idle' || prev.state === 'ended') &&
                    payload.state !== 'idle' &&
                    payload.state !== 'ended');
                // The server owns the dialog: trust its rows whenever it sends them,
                // and always clear the screen when a conversation ends or restarts.
                const cleared =
                  payload.state === 'idle' || payload.state === 'ended' || isNewSession;
                const rawTurns = Array.isArray(payload.recent_turns)
                  ? payload.recent_turns
                  : cleared
                    ? []
                    : prev.recent_turns;
                // Never display turns that predate this page load / activity.
                const serverTurns = filterTurnsAfterLoad(rawTurns, loadCutoffRef.current);
                return {
                  ...prev,
                  state: payload.state,
                  message: payload.message,
                  session_id: payload.session_id,
                  audio_level: payload.state === 'responding' ? prev.audio_level : 0,
                  recent_turns: serverTurns,
                  scene:
                    payload.state === 'idle' || payload.state === 'ended'
                      ? 'idle'
                      : prev.scene === 'idle' || (payload.state === 'connecting' && prev.scene === 'assessment_neutral')
                        ? 'active'
                        : prev.scene,
                  updated_at: payload.updated_at,
                };
              }),
            onAudioLevel: (payload) =>
              setLive((prev) => ({
                ...prev,
                audio_level: prev.state === 'responding' ? payload.audio_level : 0,
              })),
            onTranscript: (turn) =>
              setLive((prev) => {
                const normalize = (s: string) =>
                  s.toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();
                // A new conversation always starts a new dialog.
                const base =
                  prev.session_id && turn.session_id && prev.session_id !== turn.session_id
                    ? { ...prev, recent_turns: [] as TranscriptTurn[] }
                    : prev;
                if (
                  turn.timestamp &&
                  Date.parse(turn.timestamp) < loadCutoffRef.current &&
                  !turn.streaming
                ) {
                  return base;
                }
                const last = base.recent_turns[base.recent_turns.length - 1];
                // Same dialog turn: streamed chunks update the last row in place instead
                // of appending one line per word. Turn ids make this exact; without ids
                // fall back to the streaming flag.
                const isStreamingUpdate =
                  last !== undefined &&
                  last.session_id === turn.session_id &&
                  last.role === turn.role &&
                  (last.turn_id != null && turn.turn_id != null
                    ? last.turn_id === turn.turn_id
                    : Boolean(last.streaming) || Boolean(turn.streaming));

                if (isStreamingUpdate) {
                  const updatedLast: TranscriptTurn = {
                    ...last,
                    text: turn.text,
                    timestamp: turn.timestamp,
                    streaming: Boolean(turn.streaming),
                    turn_id: turn.turn_id ?? last.turn_id ?? null,
                  };
                  return {
                    ...base,
                    session_id: turn.session_id,
                    recent_turns: [...base.recent_turns.slice(0, -1), updatedLast],
                    updated_at: turn.timestamp,
                  };
                }

                const isDup =
                  last !== undefined &&
                  last.session_id === turn.session_id &&
                  last.role === turn.role &&
                  (last.turn_id == null || turn.turn_id == null) &&
                  normalize(last.text) === normalize(turn.text);
                if (isDup) {
                  return base;
                }
                return {
                  ...base,
                  session_id: turn.session_id,
                  recent_turns: [...base.recent_turns.slice(-39), turn],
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
      const previewAccount = loadPreviewData();
      setMode('preview');
      if (!previewAccount.onboarded && !initial.kiosk && initial.view !== 'tablet') {
        setShowAccountModal(true);
      }
    })();

    return () => {
      active = false;
      if (unsubscribe) unsubscribe();
    };
  }, [initial.kiosk, initial.view, loadLiveData, loadPreviewData]);

  const navItems = useMemo(() => getNavItemsForTier(careTier), [careTier]);

  useEffect(() => {
    if (view === 'tablet') return;
    const normalized = view === 'memory' ? 'personalization' : view;
    if (!navItems.some((item) => item.id === normalized)) {
      setView('overview');
    }
  }, [navItems, view]);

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
    setView(nextView === 'memory' ? 'personalization' : nextView);
    if (sessionId) setSelectedSessionId(sessionId);
  };

  const handleLaunchGame = (game: CognitiveGameId) => {
    setSelectedGame(game);
    setView('brain_lab');
  };

  const handleSelectTier = async (nextTier: CareTier) => {
    setCareTier(nextTier);
    setAccount((prev) => {
      const updated: AccountProfile = { ...prev, care_tier: nextTier, onboarded: true };
      if (mode === 'preview') writeLocalAccount(updated);
      return updated;
    });
    setLive((prev) => ({ ...prev, care_tier: nextTier }));
    if (mode === 'live') {
      await bridgeApi.setTier(nextTier);
      await loadLiveData();
    }
  };

  const handleSaveAccount = async (nextAccount: AccountProfile) => {
    setCareTier(nextAccount.care_tier);
    setAccount(nextAccount);
    setLive((prev) => ({ ...prev, care_tier: nextAccount.care_tier }));
    if (mode === 'live') {
      await bridgeApi.setAccount(nextAccount);
      await loadLiveData();
    } else {
      writeLocalAccount(nextAccount);
    }
    setShowAccountModal(false);
  };

  const handleCloseAccountModal = () => {
    if (!account.onboarded) {
      const dismissed: AccountProfile = { ...account, care_tier: careTier, onboarded: true };
      setAccount(dismissed);
      if (mode === 'live') {
        void bridgeApi.setAccount(dismissed).catch(() => {});
      } else {
        writeLocalAccount(dismissed);
      }
    }
    setShowAccountModal(false);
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

  const handleSelectCalendarDate = async (nextDate: string) => {
    setSelectedDate(nextDate);
    if (mode === 'live') {
      const cal = await bridgeApi.getCalendar(nextDate);
      setCalendar(cal);
    } else {
      setCalendar((prev) => ({
        ...prev,
        date: nextDate,
        sessions_on_date: sessions.filter((s) => s.started_at.startsWith(nextDate)),
      }));
    }
  };

  const handleAddCheckin = async (payload: {
    title: string;
    scheduled_at: string;
    recurrence: string;
    prompt_note: string;
    category: string;
    priority: string;
  }) => {
    if (mode === 'live') {
      await bridgeApi.addCheckin(payload);
      await loadLiveData();
      return;
    }
    const now = new Date().toISOString();
    const created: ScheduledCheckin = {
      id: Date.now(),
      ...payload,
      status: 'scheduled',
      auto_adjusted: false,
      auto_reason: '',
      created_by: 'caregiver',
      created_at: now,
      updated_at: now,
    };
    setCalendar((prev) => ({
      ...prev,
      scheduled_checkins: [...prev.scheduled_checkins, created],
      due_prompt_notes: [...prev.due_prompt_notes, created],
    }));
  };

  const handleUpdateCheckin = async (
    checkinId: number,
    status: 'scheduled' | 'completed' | 'skipped'
  ) => {
    if (mode === 'live') {
      await bridgeApi.updateCheckin(checkinId, { status });
      await loadLiveData();
      return;
    }
    setCalendar((prev) => ({
      ...prev,
      scheduled_checkins: prev.scheduled_checkins.map((c) =>
        c.id === checkinId ? { ...c, status } : c
      ),
      due_prompt_notes: prev.due_prompt_notes.filter((c) => c.id !== checkinId),
    }));
  };

  const handleDeleteCheckin = async (checkinId: number) => {
    if (mode === 'live') {
      await bridgeApi.deleteCheckin(checkinId);
      await loadLiveData();
      return;
    }
    setCalendar((prev) => ({
      ...prev,
      scheduled_checkins: prev.scheduled_checkins.filter((c) => c.id !== checkinId),
      due_prompt_notes: prev.due_prompt_notes.filter((c) => c.id !== checkinId),
    }));
  };

  const handleAutoAdjustCalendar = async () => {
    if (mode === 'live') {
      const res = await bridgeApi.autoAdjustCalendar();
      await loadLiveData();
      return res;
    }
    setCalendar((prev) => ({
      ...prev,
      scheduled_checkins: prev.scheduled_checkins.map((c) =>
        c.recurrence === 'routine_auto' && c.status === 'scheduled'
          ? {
              ...c,
              auto_adjusted: true,
              auto_reason: 'Shifted toward preferred 09:00 routine engagement window.',
            }
          : c
      ),
    }));
    return { adjusted_count: 1, preferred_hour: 9, rationale: 'Adjusted toward 09:00 active window.' };
  };

  const handleSeedChecklists = async () => {
    if (mode === 'live') {
      const res = await bridgeApi.getChecklists(true);
      setChecklists(res.checklists);
      return;
    }
    setChecklists(PREVIEW_CHECKLISTS);
  };

  const handleUpsertChecklist = async (payload: {
    title: string;
    trigger_hint?: string;
    items: Array<{ id: string; label: string; checked: boolean }>;
    tier?: CareTier;
  }) => {
    if (mode === 'live') {
      await bridgeApi.upsertChecklist(payload);
      await loadLiveData();
      return;
    }
    setChecklists((prev) => [
      ...prev,
      {
        id: Date.now(),
        title: payload.title,
        trigger_hint: payload.trigger_hint ?? '',
        items: payload.items,
        tier: payload.tier ?? 'helper',
        enabled: true,
        last_completed_at: null,
      },
    ]);
  };

  const handleToggleChecklistItem = async (
    checklistId: number,
    itemId?: string,
    resetAll = false
  ) => {
    if (mode === 'live') {
      const res = await bridgeApi.toggleChecklistItem(checklistId, {
        item_id: itemId,
        reset_all: resetAll,
      });
      setChecklists((prev) => prev.map((c) => (c.id === checklistId ? res.checklist : c)));
      setLive((prev) => {
        if (prev.scene !== 'checklist') return prev;
        return { ...prev, scene_payload: { ...prev.scene_payload, checklist: res.checklist } };
      });
      return;
    }
    setChecklists((prev) =>
      prev.map((chk) => {
        if (chk.id !== checklistId) return chk;
        const nextItems = chk.items.map((it) =>
          resetAll
            ? { ...it, checked: false }
            : it.id === itemId
              ? { ...it, checked: !it.checked }
              : it
        );
        const updated = { ...chk, items: nextItems };
        setLive((livePrev) =>
          livePrev.scene === 'checklist' && livePrev.scene_payload?.checklist?.id === checklistId
            ? { ...livePrev, scene_payload: { ...livePrev.scene_payload, checklist: updated } }
            : livePrev
        );
        return updated;
      })
    );
  };

  const handleDeleteChecklist = async (checklistId: number) => {
    if (mode === 'live') {
      await bridgeApi.deleteChecklist(checklistId);
      await loadLiveData();
      return;
    }
    setChecklists((prev) => prev.filter((c) => c.id !== checklistId));
  };

  const handleShowChecklistOnTablet = (checklist: CareChecklist) => {
    const scenePayload: ScenePayload = { checklist };
    setLive((prev) => ({
      ...prev,
      state: prev.state === 'idle' || prev.state === 'ended' ? 'listening' : prev.state,
      scene: 'checklist',
      scene_payload: { ...(prev.scene_payload ?? {}), ...scenePayload },
      updated_at: new Date().toISOString(),
    }));
    if (mode === 'live') {
      void bridgeApi.setTabletScene('checklist', scenePayload).catch(() => {});
    }
    setView('tablet');
  };

  const handleTriggerCallPreview = (callMode: 'voice' | 'video', caller: string) => {
    const label = callMode === 'video' ? `${caller} (Video)` : caller;
    const scenePayload: ScenePayload = { caller: label };
    setLive((prev) => ({
      ...prev,
      state: 'listening',
      scene: 'incoming_call',
      scene_payload: { ...(prev.scene_payload ?? {}), ...scenePayload },
      updated_at: new Date().toISOString(),
    }));
    if (mode === 'live') {
      void bridgeApi.setTabletScene('incoming_call', scenePayload).catch(() => {});
    }
    setView('tablet');
  };

  const handleSaveGameScore = async (payload: CoachGameScoreInput) => {
    if (mode === 'live') {
      await bridgeApi.submitGameScore(payload);
      await loadLiveData();
      return;
    }
    const now = new Date().toISOString();
    const runId = `game-${Date.now()}`;
    setRuns((prev) => [
      {
        run_id: runId,
        session_id: live.session_id ?? 'demo',
        protocol_id: payload.game_type,
        protocol_version: '1.0',
        status: 'scored',
        started_at: now,
        ended_at: now,
        exchange_transcript: [],
        adherence_notes: 'Completed on tablet Coach game panel.',
      },
      ...prev,
    ]);
    setScores((prev) => [
      {
        id: Date.now(),
        run_id: runId,
        protocol_id: payload.game_type,
        protocol_version: '1.0',
        scored_at: now,
        analyzer_model: 'tablet-game-v1',
        metrics: payload.metrics,
        rationale: payload.rationale,
        summary_text: payload.summary_text,
      },
      ...prev,
    ]);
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
        source: careTier === 'caretaker' ? 'caregiver_dashboard' : 'user_dashboard',
        updated_at: now,
      };
      const exists = prev.some((f) => f.fact_key === factKey);
      return exists ? prev.map((f) => (f.fact_key === factKey ? entry : f)) : [...prev, entry];
    });
  };

  const handleDeleteFact = async (factKey: string) => {
    if (mode === 'live') {
      await bridgeApi.deleteFact(factKey);
      await loadLiveData();
      return;
    }
    setFacts((prev) => prev.filter((f) => f.fact_key !== factKey));
  };

  const handleReviewItemAction = async (
    itemId: number,
    status: ReviewItemOutcome,
    options?: { caregiver_note?: string; fact_value?: string; selected_option_label?: string }
  ) => {
    const note = options?.caregiver_note?.trim() ?? '';
    const selectedLabel = options?.selected_option_label?.trim() ?? '';
    if (mode === 'live') {
      await bridgeApi.actOnReviewItem(itemId, {
        status,
        caregiver_note: note,
        fact_value: options?.fact_value,
        selected_option_label: selectedLabel,
      });
      await loadLiveData();
      return;
    }
    const now = new Date().toISOString();
    const target = reviewItems.find((item) => item.id === itemId);
    setReviewItems((prev) =>
      prev.map((item) =>
        item.id === itemId
          ? {
              ...item,
              status,
              caregiver_note: note || item.caregiver_note,
              caregiver_response_label: selectedLabel || item.caregiver_response_label,
              reviewed_at: now,
            }
          : item
      )
    );
    if (target && status === 'verified') {
      const cleaned = target.detail
        .replace(/^Speaker (said|mentioned): "/i, '')
        .replace(/"$/, '')
        .trim();
      const factKey = `reviewed_${target.id}`;
      const factVal = options?.fact_value?.trim() || cleaned || target.title;
      setFacts((prev) => [
        ...prev.filter((f) => f.fact_key !== factKey),
        {
          fact_key: factKey,
          category: target.item_type === 'event_claim' ? 'family' : 'basic_facts',
          fact_value: note ? `${factVal} (${note})` : factVal,
          source: 'caregiver_verified',
          updated_at: now,
        },
      ]);
    } else if (target && status === 'contextualized') {
      setCandidates((prev) => [
        {
          id: 9000 + target.id,
          session_id: target.session_id,
          proposed_key: `context_${target.id}`,
          category: target.item_type === 'event_claim' ? 'unverified_belief' : 'caregiver_guidance',
          proposed_value: target.title,
          confidence: 'needs_context',
          speaker_context: target.detail,
          status: 'contextualized',
          caregiver_note: note || selectedLabel,
          created_at: now,
          reviewed_at: now,
        },
        ...prev,
      ]);
    }
  };

  const handleUploadGallery = async (
    file: File,
    meta: { kind: 'image' | 'video' | 'music'; title: string; description: string; tags: string }
  ) => {
    if (mode === 'live') {
      await bridgeApi.uploadGalleryItem(file, meta);
      await loadLiveData();
      return;
    }
    const tempItem: GalleryItem = {
      id: `preview-${Date.now()}`,
      kind: meta.kind,
      title: meta.title,
      description: meta.description,
      tags: meta.tags,
      mime_type: file.type || 'application/octet-stream',
      file_name: file.name,
      size_bytes: file.size,
      created_at: new Date().toISOString(),
      media_url: URL.createObjectURL(file),
    };
    setGalleryItems((prev) => [tempItem, ...prev]);
  };

  const handleDeleteGallery = async (itemId: string) => {
    if (mode === 'live') {
      await bridgeApi.deleteGalleryItem(itemId);
      await loadLiveData();
      return;
    }
    setGalleryItems((prev) => {
      const target = prev.find((i) => i.id === itemId);
      if (target?.media_url.startsWith('blob:')) {
        URL.revokeObjectURL(target.media_url);
      }
      return prev.filter((i) => i.id !== itemId);
    });
  };

  const handleShowGalleryOnTablet = (item: GalleryItem) => {
    let nextScene: KioskScene = 'images';
    let scenePayload: ScenePayload = {};

    if (item.kind === 'image') {
      const ordered = [item, ...galleryItems.filter((g) => g.kind === 'image' && g.id !== item.id)].slice(0, 6);
      nextScene = 'images';
      scenePayload = {
        images: {
          query: item.title,
          source: 'Caregiver Gallery',
          items: ordered.map((g) => ({
            id: g.id,
            title: g.title,
            image_url: g.media_url,
            full_url: g.media_url,
            source: 'Caregiver Gallery',
            caption: g.description,
          })),
        },
      };
    } else if (item.kind === 'video') {
      const ordered = [item, ...galleryItems.filter((g) => g.kind === 'video' && g.id !== item.id)].slice(0, 6);
      const videoItems = ordered.map((g) => ({
        id: g.id,
        title: g.title,
        source: 'Caregiver Gallery',
        local_url: g.media_url,
        description: g.description,
      }));
      nextScene = 'video';
      scenePayload = {
        video: {
          selected_id: item.id,
          selected: videoItems[0],
          items: videoItems,
        },
      };
    } else {
      const ordered = [item, ...galleryItems.filter((g) => g.kind === 'music' && g.id !== item.id)];
      const tracks = ordered.map((g) => ({
        id: g.id,
        title: g.title,
        artist: 'Caregiver Gallery',
        mood: 'calm',
        description: g.description || 'Uploaded by caregiver',
        duration_s: 240,
        audio_url: g.media_url,
      }));
      nextScene = 'media';
      scenePayload = {
        media: {
          playing: true,
          track_index: 0,
          track: tracks[0],
          tracks,
        },
      };
    }

    setLive((prev) => ({
      ...prev,
      state: prev.state === 'idle' || prev.state === 'ended' ? 'listening' : prev.state,
      scene: nextScene,
      scene_payload: { ...(prev.scene_payload?.weather ? { weather: prev.scene_payload.weather } : {}), ...scenePayload },
      updated_at: new Date().toISOString(),
    }));
    if (mode === 'live') {
      void bridgeApi.setTabletScene(nextScene, scenePayload).catch(() => {});
    }
    setView('tablet');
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
      const isWaking =
        (prev.state === 'idle' || prev.state === 'ended') &&
        nextState !== 'idle' &&
        nextState !== 'ended';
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
            ? {
                weather,
                phase_label: 'Trial 1 — Recall Words',
                await_manual_continue: true,
                instruction: 'Say every word you remember out loud, then tap Continue.',
              }
            : { weather };
      return {
        ...prev,
        state: nextState,
        message: message ?? '',
        audio_level: undefined,
        recent_turns: isWaking ? [] : prev.recent_turns,
        scene: resolvedScene,
        scene_payload: nextPayload,
        updated_at: new Date().toISOString(),
      };
    });
  };

  const handleTabletAction = (payload: {
    type: string;
    paused?: boolean;
    playing?: boolean;
    id?: string;
    label?: string;
    prompt_text?: string;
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
    } else if (payload.type === 'media_playing') {
      // Preview mode: media muting is a server concern, just mirror it in the UI.
      setLive((prev) => ({
        ...prev,
        notice: payload.playing
          ? 'Mic muted while media plays — tap to talk.'
          : '',
        updated_at: new Date().toISOString(),
      }));
    } else if (payload.type === 'end_session') {
      handleSimulateState('idle', 'idle', '');
    } else if (payload.type === 'assessment_continue') {
      handleSimulateState('responding', 'active', '');
    } else if (payload.type === 'assessment_next') {
      // "Next" only switches the hard-coded button to "Done"; the model stays quiet.
      setLive((prev) => ({
        ...prev,
        notice: 'Go ahead — take your time, then press Done.',
        updated_at: new Date().toISOString(),
      }));
    } else if (payload.type === 'choice_selected') {
      setLive((prev) => ({
        ...prev,
        state: 'responding',
        audio_level: undefined,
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
  const pendingReviewItems = reviewItems.filter((r) => r.status === 'pending');
  const urgentReviewCount = pendingReviewItems.filter(
    (r) => r.urgency === 'urgent' || r.urgency === 'high'
  ).length;
  const overviewPayload: OverviewPayload = {
    app_name: 'Memory Assistant',
    care_tier: careTier,
    db_connected: mode === 'live',
    live,
    counts: {
      sessions: sessions.length,
      pending_candidates: pendingCandidates.length,
      verified_facts: facts.length,
      assessment_scores: scores.length,
      pending_review_items: pendingReviewItems.length,
      urgent_review_items: urgentReviewCount,
      gallery_items: galleryItems.length,
      due_checkins: calendar.due_prompt_notes.length,
      checklists: checklists.length,
    },
    latest_summary: sessions.find((s) => s.summary)?.summary ?? null,
    pending_candidates: pendingCandidates.slice(0, 6),
    review_items: pendingReviewItems,
    due_checkins: calendar.due_prompt_notes,
    recent_sessions: sessions,
  };

  if (view === 'tablet') {
    return (
      <TabletScreen
        live={live}
        kiosk={kiosk}
        previewMode={mode === 'preview'}
        careTier={careTier}
        onExit={() => setView('overview')}
        onAction={handleTabletAction}
        onSimulateState={mode === 'preview' ? handleSimulateState : undefined}
        onToggleChecklistItem={handleToggleChecklistItem}
        onSaveGameScore={handleSaveGameScore}
      />
    );
  }

  return (
    <div className="flex min-h-screen flex-col bg-[#f8fafc] md:flex-row">
      {/* Sidebar navigation */}
      <aside className="flex w-full flex-col border-b border-slate-200 bg-white md:w-64 md:shrink-0 md:border-b-0 md:border-r">
        <div className="flex h-16 items-center px-6">
          <button
            type="button"
            onClick={() => setView('overview')}
            className="font-display text-base font-bold tracking-tight text-slate-900 whitespace-nowrap shrink-0"
          >
            Memory Assistant
          </button>
        </div>

        {/* 3-Tier Switcher */}
        <div className="px-4 pb-4">
          <div className="mb-1.5 text-[11px] font-semibold tracking-wider text-slate-400 uppercase">
            Companion Tier
          </div>
          <div className="grid grid-cols-3 gap-1 rounded-lg bg-slate-100 p-1" role="group" aria-label="Companion tier">
            {TIER_OPTIONS.map((t) => {
              const selected = careTier === t.id;
              return (
                <button
                  key={t.id}
                  type="button"
                  disabled={!t.enabled}
                  onClick={() => {
                    if (t.enabled) void handleSelectTier(t.id);
                  }}
                  title={t.hint}
                  className={`rounded-md px-2 py-1.5 text-xs font-medium transition-colors whitespace-nowrap ${
                    selected
                      ? 'bg-white text-teal-800 shadow-sm'
                      : !t.enabled
                        ? 'cursor-not-allowed text-slate-400 opacity-55'
                        : 'text-slate-600 hover:text-slate-900'
                  }`}
                >
                  {t.label}
                </button>
              );
            })}
          </div>
          <p className="mt-1.5 text-[11px] text-slate-400">
            Coach &amp; Helper tools included in Caretaker.
          </p>
        </div>

        <nav className="no-scrollbar flex gap-1 overflow-x-auto px-3 pb-3 md:flex-col md:overflow-visible md:pb-6" aria-label="Main navigation">
          {navItems.map(({ id, label, icon: Icon }) => {
            const active = view === id || (id === 'personalization' && view === 'memory');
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
          <div>
            {mode === 'live'
              ? sseConnected
                ? 'Synced with companion hub'
                : 'Reconnecting to companion hub…'
              : 'Preview workspace · Offline'}
          </div>
          <button
            type="button"
            onClick={() => setView('tablet')}
            className="mt-1.5 text-[11px] font-medium text-slate-400 underline-offset-2 hover:text-slate-600 hover:underline"
          >
            Hardware kiosk preview
          </button>
        </div>
      </aside>

      {/* Main workspace column */}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-16 items-center justify-between gap-6 border-b border-slate-200 bg-white px-6 lg:px-10">
          <div className="truncate text-sm text-slate-600">
            <span className="font-medium text-slate-900">
              {account.display_name ? account.display_name : 'Memory Assistant'}
            </span>
            <span className="mx-2 text-slate-300">·</span>
            <span>{careTier[0].toUpperCase()}{careTier.slice(1)} Plan</span>
            {account.primary_goal && (
              <>
                <span className="mx-2 hidden text-slate-300 sm:inline">·</span>
                <span className="hidden text-slate-500 sm:inline">{account.primary_goal}</span>
              </>
            )}
          </div>

          <div className="flex items-center gap-2.5 shrink-0">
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
              onClick={() => setShowAccountModal(true)}
              className="inline-flex items-center gap-1.5 rounded-md bg-teal-700 px-3.5 py-1.5 text-xs font-medium text-white transition-colors hover:bg-teal-800 whitespace-nowrap shrink-0"
            >
              <UserCog className="h-3.5 w-3.5" aria-hidden="true" />
              Account & Plan
            </button>
          </div>
        </header>

        <main className="mx-auto w-full max-w-6xl flex-1 px-6 py-8 lg:px-10 lg:py-10">
          {mode === 'loading' ? (
            <div className="py-12 text-sm text-slate-500">Connecting…</div>
          ) : view === 'overview' ? (
            <OverviewView
              overview={overviewPayload}
              careTier={careTier}
              scores={scores}
              checklists={checklists}
              onNavigate={handleNavigate}
              onLaunchGame={handleLaunchGame}
              onToggleChecklistItem={handleToggleChecklistItem}
              onReviewItemAction={handleReviewItemAction}
            />
          ) : view === 'brain_lab' ? (
            <BrainLabView
              scores={scores}
              runs={runs}
              initialGame={selectedGame}
              onSaveScore={handleSaveGameScore}
            />
          ) : view === 'calendar' ? (
            <CalendarView
              calendar={calendar}
              selectedDate={selectedDate}
              careTier={careTier}
              checklists={checklists}
              onSelectDate={(d) => void handleSelectCalendarDate(d)}
              onAddCheckin={handleAddCheckin}
              onUpdateCheckin={handleUpdateCheckin}
              onDeleteCheckin={handleDeleteCheckin}
              onAutoAdjust={handleAutoAdjustCalendar}
              onSeedChecklists={handleSeedChecklists}
              onUpsertChecklist={handleUpsertChecklist}
              onToggleChecklistItem={handleToggleChecklistItem}
              onDeleteChecklist={handleDeleteChecklist}
              onShowChecklistOnTablet={handleShowChecklistOnTablet}
              onTriggerCallPreview={handleTriggerCallPreview}
              onNavigate={handleNavigate}
            />
          ) : view === 'personalization' || view === 'memory' ? (
            <PersonalizationView
              careTier={careTier}
              candidates={candidates}
              facts={facts}
              onReview={handleReviewCandidate}
              onUpsertFact={handleUpsertFact}
              onDeleteFact={handleDeleteFact}
            />
          ) : view === 'gallery' ? (
            <GalleryView
              items={galleryItems}
              previewMode={mode === 'preview'}
              onUpload={handleUploadGallery}
              onDelete={handleDeleteGallery}
              onShowOnTablet={handleShowGalleryOnTablet}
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

      {showAccountModal && (
        <AccountSetupModal
          initialAccount={{ ...account, care_tier: careTier }}
          isFirstRun={!account.onboarded}
          onComplete={handleSaveAccount}
          onClose={handleCloseAccountModal}
        />
      )}
    </div>
  );
}
