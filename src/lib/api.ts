import type {
  AccountProfile,
  AssessmentRun,
  AssessmentScore,
  CalendarResponse,
  CareChecklist,
  CareTier,
  CoachGameScoreInput,
  GalleryItem,
  LiveSnapshot,
  MemoryCandidate,
  OverviewPayload,
  PatientFact,
  ReviewItem,
  ScenePayload,
  ScheduledCheckin,
  SessionDetail,
  SessionRecord,
  TranscriptTurn,
  VisualPrompt,
} from '../types';

async function fetchJson<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    ...init,
    headers: {
      'Content-Type': 'application/json',
      ...(init?.headers ?? {}),
    },
  });
  if (!res.ok) {
    throw new Error(`HTTP ${res.status}`);
  }
  return (await res.json()) as T;
}

export async function probeBridge(): Promise<boolean> {
  try {
    const res = await fetch('/api/health', { cache: 'no-store' });
    if (!res.ok) return false;
    const data = (await res.json()) as { ok?: boolean };
    return Boolean(data.ok);
  } catch {
    return false;
  }
}

export const bridgeApi = {
  getOverview: () => fetchJson<OverviewPayload>('/api/overview'),
  getState: () => fetchJson<LiveSnapshot>('/api/state'),
  getTier: () => fetchJson<{ care_tier: CareTier }>('/api/settings/tier'),
  setTier: (careTier: CareTier) =>
    fetchJson<{ ok: boolean; care_tier: CareTier }>('/api/settings/tier', {
      method: 'POST',
      body: JSON.stringify({ care_tier: careTier }),
    }),
  getAccount: () => fetchJson<AccountProfile>('/api/settings/account'),
  setAccount: (payload: {
    display_name: string;
    primary_goal: string;
    care_tier: CareTier;
    onboarded: boolean;
  }) =>
    fetchJson<{ ok: boolean; account: AccountProfile }>('/api/settings/account', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  getSessions: () => fetchJson<{ sessions: SessionRecord[] }>('/api/sessions'),
  getSessionDetail: (sessionId: string) =>
    fetchJson<SessionDetail>(`/api/sessions/${encodeURIComponent(sessionId)}`),
  getCandidates: (status?: string) =>
    fetchJson<{ candidates: MemoryCandidate[] }>(
      status ? `/api/memory/candidates?status=${encodeURIComponent(status)}` : '/api/memory/candidates'
    ),
  reviewCandidate: (
    candidateId: number,
    payload: { decision: 'approved' | 'rejected' | 'contextualized'; caregiver_note: string; promote_to_fact: boolean }
  ) =>
    fetchJson<{ ok: boolean; promoted: boolean }>(`/api/memory/candidates/${candidateId}/review`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  getFacts: () => fetchJson<{ facts: PatientFact[] }>('/api/memory/facts'),
  upsertFact: (payload: { fact_key: string; category: string; fact_value: string }) =>
    fetchJson<{ ok: boolean }>('/api/memory/facts', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  deleteFact: (factKey: string) =>
    fetchJson<{ ok: boolean }>(`/api/memory/facts?key=${encodeURIComponent(factKey)}`, {
      method: 'DELETE',
    }),
  getAssessments: (protocolId?: string) =>
    fetchJson<{ scores: AssessmentScore[]; runs: AssessmentRun[] }>(
      protocolId
        ? `/api/assessments/scores?protocol_id=${encodeURIComponent(protocolId)}`
        : '/api/assessments/scores'
    ),
  getReviewItems: (status?: string) =>
    fetchJson<{ items: ReviewItem[] }>(
      status ? `/api/review-items?status=${encodeURIComponent(status)}` : '/api/review-items'
    ),
  actOnReviewItem: (
    itemId: number,
    payload: {
      status:
        | 'acknowledged'
        | 'resolved'
        | 'dismissed'
        | 'verified'
        | 'contextualized'
        | 'rejected'
        | 'pending';
      caregiver_note?: string;
      fact_key?: string;
      fact_value?: string;
      category?: string;
      selected_option_label?: string;
    }
  ) =>
    fetchJson<{ ok: boolean; promoted?: boolean }>(`/api/review-items/${itemId}/action`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  getCalendar: (date?: string) =>
    fetchJson<CalendarResponse>(
      date ? `/api/calendar?date=${encodeURIComponent(date)}` : '/api/calendar'
    ),
  addCheckin: (payload: {
    title: string;
    scheduled_at: string;
    recurrence: string;
    prompt_note?: string;
    category: string;
    priority: string;
  }) =>
    fetchJson<{ ok: boolean; checkin: ScheduledCheckin }>('/api/checkins', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  updateCheckin: (
    checkinId: number,
    payload: Partial<{
      title: string;
      scheduled_at: string;
      recurrence: string;
      prompt_note: string;
      category: string;
      priority: string;
      status: string;
    }>
  ) =>
    fetchJson<{ ok: boolean; checkin: ScheduledCheckin }>(`/api/checkins/${checkinId}/update`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  deleteCheckin: (checkinId: number) =>
    fetchJson<{ ok: boolean }>(`/api/checkins/${checkinId}`, { method: 'DELETE' }),
  autoAdjustCalendar: () =>
    fetchJson<{ ok: boolean; adjusted_count: number; preferred_hour?: number | null; rationale?: string }>(
      '/api/calendar/auto-adjust',
      { method: 'POST', body: '{}' }
    ),
  getChecklists: (seed = true) =>
    fetchJson<{ checklists: CareChecklist[] }>(`/api/checklists?seed=${seed ? '1' : '0'}`),
  upsertChecklist: (payload: {
    id?: number;
    title: string;
    trigger_hint?: string;
    items: Array<{ id: string; label: string; checked: boolean }>;
    tier?: CareTier;
    enabled?: boolean;
  }) =>
    fetchJson<{ ok: boolean; checklist: CareChecklist }>('/api/checklists', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  toggleChecklistItem: (
    checklistId: number,
    payload: { item_id?: string; checked?: boolean; reset_all?: boolean }
  ) =>
    fetchJson<{ ok: boolean; checklist: CareChecklist }>(`/api/checklists/${checklistId}/toggle`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  deleteChecklist: (checklistId: number) =>
    fetchJson<{ ok: boolean }>(`/api/checklists/${checklistId}`, { method: 'DELETE' }),
  submitGameScore: (payload: CoachGameScoreInput) =>
    fetchJson<{ ok: boolean; score_id: number; run_id: string }>('/api/games/score', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  getGallery: (kind?: string) =>
    fetchJson<{ items: GalleryItem[] }>(
      kind ? `/api/gallery?kind=${encodeURIComponent(kind)}` : '/api/gallery'
    ),
  uploadGalleryItem: async (
    file: File,
    meta: { kind: 'image' | 'video' | 'music'; title: string; description: string; tags: string }
  ): Promise<{ ok: boolean; item: GalleryItem }> => {
    const params = new URLSearchParams({
      kind: meta.kind,
      title: meta.title,
      description: meta.description,
      tags: meta.tags,
      filename: file.name,
    });
    const res = await fetch(`/api/gallery/upload?${params.toString()}`, {
      method: 'POST',
      headers: {
        'Content-Type': file.type || 'application/octet-stream',
      },
      body: file,
    });
    if (!res.ok) {
      throw new Error(`Upload failed (HTTP ${res.status})`);
    }
    return (await res.json()) as { ok: boolean; item: GalleryItem };
  },
  deleteGalleryItem: async (itemId: string): Promise<{ ok: boolean }> => {
    const res = await fetch(`/api/gallery/${encodeURIComponent(itemId)}`, { method: 'DELETE' });
    if (!res.ok) {
      throw new Error(`Delete failed (HTTP ${res.status})`);
    }
    return (await res.json()) as { ok: boolean };
  },
  setTabletPrompt: (visualPrompt: VisualPrompt | null) =>
    fetchJson<{ ok: boolean }>('/api/tablet/prompt', {
      method: 'POST',
      body: JSON.stringify({ visual_prompt: visualPrompt }),
    }),
  setTabletScene: (scene: string, scenePayload: ScenePayload) =>
    fetchJson<{ ok: boolean }>('/api/tablet/scene', {
      method: 'POST',
      body: JSON.stringify({ scene, scene_payload: scenePayload }),
    }),
  sendAction: (payload: { type: string; paused?: boolean; id?: string; label?: string; prompt_text?: string }) =>
    fetchJson<{ ok: boolean }>('/api/action', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
};

export interface LiveEventHandlers {
  onSnapshot: (snapshot: LiveSnapshot) => void;
  onStatus: (payload: {
    state: LiveSnapshot['state'];
    message: string;
    session_id: string | null;
    recent_turns?: TranscriptTurn[];
    updated_at: string;
  }) => void;
  onAudioLevel?: (payload: { audio_level: number; updated_at: string }) => void;
  onTranscript: (turn: TranscriptTurn) => void;
  onNotice: (payload: { message: string; updated_at: string }) => void;
  onScene?: (payload: { scene: string; scene_payload: LiveSnapshot['scene_payload']; updated_at: string }) => void;
  onVisualPrompt: (payload: { visual_prompt: VisualPrompt | null; updated_at: string }) => void;
  onDataUpdated: () => void;
  onConnectionChange: (connected: boolean) => void;
}

export function subscribeLiveEvents(handlers: LiveEventHandlers): () => void {
  const source = new EventSource('/api/events');

  source.onopen = () => handlers.onConnectionChange(true);
  source.onerror = () => handlers.onConnectionChange(false);

  source.addEventListener('snapshot', (ev) => {
    handlers.onSnapshot(JSON.parse((ev as MessageEvent).data) as LiveSnapshot);
  });
  source.addEventListener('status', (ev) => {
    const data = JSON.parse((ev as MessageEvent).data) as {
      state: LiveSnapshot['state'];
      message: string;
      session_id: string | null;
      recent_turns?: TranscriptTurn[];
      updated_at: string;
    };
    handlers.onStatus(data);
    if (data.state === 'ended' || data.state === 'idle') {
      handlers.onDataUpdated();
    }
  });
  source.addEventListener('audio_level', (ev) => {
    handlers.onAudioLevel?.(
      JSON.parse((ev as MessageEvent).data) as { audio_level: number; updated_at: string }
    );
  });
  source.addEventListener('transcript', (ev) => {
    handlers.onTranscript(JSON.parse((ev as MessageEvent).data) as TranscriptTurn);
  });
  source.addEventListener('notice', (ev) => {
    handlers.onNotice(JSON.parse((ev as MessageEvent).data) as { message: string; updated_at: string });
  });
  source.addEventListener('scene', (ev) => {
    handlers.onScene?.(
      JSON.parse((ev as MessageEvent).data) as {
        scene: string;
        scene_payload: LiveSnapshot['scene_payload'];
        updated_at: string;
      }
    );
  });
  source.addEventListener('visual_prompt', (ev) => {
    handlers.onVisualPrompt(
      JSON.parse((ev as MessageEvent).data) as { visual_prompt: VisualPrompt | null; updated_at: string }
    );
  });
  source.addEventListener('data_updated', () => {
    handlers.onDataUpdated();
  });

  return () => {
    source.close();
  };
}
