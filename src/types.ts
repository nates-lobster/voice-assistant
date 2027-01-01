export type CareTier = 'coach' | 'helper' | 'caretaker';

export type SessionState =
  | 'idle'
  | 'connecting'
  | 'listening'
  | 'hearing'
  | 'processing'
  | 'responding'
  | 'paused'
  | 'ended';

export type ViewId =
  | 'overview'
  | 'brain_lab'
  | 'calendar'
  | 'personalization'
  | 'memory'
  | 'assessments'
  | 'sessions'
  | 'gallery'
  | 'tablet';

export type CognitiveGameId =
  | 'dual_n_back'
  | 'n_back'
  | 'number_span'
  | 'stroop'
  | 'trail_making'
  | 'go_no_go';

export interface AccountProfile {
  display_name: string;
  primary_goal: string;
  care_tier: CareTier;
  onboarded: boolean;
  updated_at?: string;
}

export interface TranscriptTurn {
  session_id: string;
  role: 'user' | 'assistant' | 'system' | string;
  text: string;
  timestamp: string;
  streaming?: boolean;
  /** Id minted per dialog turn so streamed chunks merge into one row. */
  turn_id?: string | null;
}

export interface VisualPrompt {
  title: string;
  subtitle?: string;
  items?: string[];
}

export type KioskScene =
  | 'idle'
  | 'active'
  | 'choices'
  | 'timer'
  | 'media'
  | 'weather'
  | 'video'
  | 'images'
  | 'web_card'
  | 'search_results'
  | 'assessment_neutral'
  | 'checklist'
  | 'brain_game'
  | 'incoming_call'
  | 'in_call';

export interface ChoiceOption {
  id: string;
  label: string;
  subtitle?: string;
}

export interface SearchResultItem {
  title: string;
  snippet?: string;
  source?: string;
  url?: string;
}

export interface TimerPayload {
  label: string;
  duration_s: number;
  remaining_s?: number;
  ends_at?: string;
}

export interface MediaTrack {
  id: string;
  title: string;
  artist?: string;
  mood: string;
  description?: string;
  duration_s: number;
  audio_url?: string;
}

export interface MediaPayload {
  playing: boolean;
  track_index?: number;
  track: MediaTrack;
  tracks?: MediaTrack[];
}

export interface WeatherPayload {
  location: string;
  temperature_f?: number | null;
  feels_like_f?: number | null;
  high_f?: number | null;
  low_f?: number | null;
  humidity_pct?: number | null;
  wind_mph?: number | null;
  precip_chance_pct?: number | null;
  summary?: string;
  spoken_summary?: string;
}

export interface VideoItem {
  id: string;
  title: string;
  category?: string;
  duration?: string;
  source?: string;
  creator?: string;
  thumbnail_url?: string;
  embed_url?: string;
  local_url?: string;
  watch_url?: string;
  description?: string;
}

export interface VideoPayload {
  selected_id?: string;
  selected?: VideoItem;
  items: VideoItem[];
}

export interface ImageGalleryItem {
  id: string;
  title: string;
  image_url: string;
  full_url?: string;
  page_url?: string;
  source?: string;
  caption?: string;
}

export interface ImagesPayload {
  query?: string;
  source?: string;
  items: ImageGalleryItem[];
}

export interface WebCardPayload {
  title: string;
  source?: string;
  url?: string;
  summary?: string;
  body?: string;
  results?: SearchResultItem[];
}

export interface CareChecklistItem {
  id: string;
  label: string;
  checked: boolean;
}

export interface CareChecklist {
  id: number;
  title: string;
  trigger_hint: string;
  items: CareChecklistItem[];
  tier: CareTier | string;
  enabled: boolean;
  last_completed_at: string | null;
  created_at?: string;
  updated_at?: string;
}

export interface ScenePayload {
  label?: string;
  prompt?: string;
  weather?: string;
  weather_card?: WeatherPayload;
  media?: MediaPayload;
  video?: VideoPayload;
  images?: ImagesPayload;
  caller?: string;
  options?: ChoiceOption[];
  phase_id?: string;
  phase_label?: string;
  phase_started_at?: string;
  await_manual_continue?: boolean;
  /** Hard-coded assessment buttons rendered by the tablet screen. */
  assessment_buttons?: { next?: boolean; done?: boolean };
  /** Phase stepper: zero-based index, total phases, and per-phase labels. */
  phase_index?: number;
  phase_total?: number;
  phase_steps?: { phase_id: string; label: string }[];
  instruction?: string;
  timer?: TimerPayload;
  web_card?: WebCardPayload;
  checklist?: CareChecklist;
  brain_game?: { game?: CognitiveGameId };
}

export interface LiveSnapshot {
  app_name: string;
  care_tier?: CareTier | string;
  state: SessionState;
  message: string;
  audio_level?: number;
  session_id: string | null;
  notice: string;
  scene?: KioskScene | string;
  scene_payload?: ScenePayload;
  visual_prompt: VisualPrompt | null;
  recent_turns: TranscriptTurn[];
  updated_at: string;
}

export interface SessionSummary {
  session_id: string;
  summary_text: string;
  highlights: string[];
  indicators: Record<string, unknown>;
  analyzer_model: string;
  created_at: string;
}

export interface SessionRecord {
  session_id: string;
  started_at: string;
  ended_at: string | null;
  trigger_source: string;
  model_name: string | null;
  prompt_version: string | null;
  status: string;
  summary?: SessionSummary | null;
}

export interface CheckinRecord {
  id: number;
  session_id: string;
  category: string;
  question_label: string;
  response_text: string;
  notes: string;
  recorded_at: string;
}

export interface AssessmentRun {
  run_id: string;
  session_id: string;
  protocol_id: string;
  protocol_version: string;
  status: string;
  started_at: string;
  ended_at: string | null;
  exchange_transcript: Array<{ role?: string; text?: string; timestamp?: string }>;
  adherence_notes: string;
}

export interface AssessmentScore {
  id: number;
  run_id: string;
  protocol_id: string;
  protocol_version: string;
  scored_at: string;
  analyzer_model: string;
  metrics: Record<string, unknown>;
  rationale: Record<string, unknown>;
  summary_text: string;
}

export interface SessionDetail {
  session: SessionRecord;
  summary: SessionSummary | null;
  checkins: CheckinRecord[];
  turns: TranscriptTurn[];
  assessment_runs: AssessmentRun[];
}

export interface MemoryCandidate {
  id: number;
  session_id: string | null;
  proposed_key: string;
  category: string;
  proposed_value: string;
  confidence: 'unverified' | 'low' | 'needs_context' | string;
  speaker_context: string;
  status: 'pending' | 'approved' | 'rejected' | 'contextualized' | string;
  caregiver_note: string;
  created_at: string;
  reviewed_at: string | null;
}

export interface PatientFact {
  fact_key: string;
  category: string;
  fact_value: string;
  source: string;
  updated_at: string;
}

export interface GalleryItem {
  id: string;
  kind: 'image' | 'video' | 'music';
  title: string;
  description: string;
  tags: string;
  mime_type: string;
  file_name: string;
  size_bytes: number;
  created_at: string;
  media_url: string;
}

export interface ReviewCustomOption {
  id: string;
  label: string;
  action_status:
    | 'verified'
    | 'contextualized'
    | 'resolved'
    | 'acknowledged'
    | 'dismissed'
    | 'rejected'
    | string;
  style?: 'primary' | 'amber' | 'neutral' | 'danger' | string;
  prefill_note?: string;
}

export interface ReviewItem {
  id: number;
  session_id: string | null;
  kind: 'concern' | 'fact_review' | 'follow_up' | 'wellness_note' | string;
  item_type?: 'fact_candidate' | 'event_claim' | 'observation_concern' | 'follow_up' | string;
  urgency: 'urgent' | 'high' | 'medium' | 'low' | string;
  title: string;
  detail: string;
  follow_up_question?: string;
  custom_options?: ReviewCustomOption[];
  suggested_action: string;
  source: string;
  status:
    | 'pending'
    | 'acknowledged'
    | 'resolved'
    | 'verified'
    | 'contextualized'
    | 'rejected'
    | 'dismissed'
    | string;
  caregiver_note: string;
  caregiver_response_label?: string;
  created_at: string;
  reviewed_at: string | null;
}

export interface ScheduledCheckin {
  id: number;
  title: string;
  scheduled_at: string;
  recurrence: 'once' | 'daily' | 'routine_auto' | 'weekly' | string;
  prompt_note: string;
  category: 'checkin' | 'question' | 'concern' | 'instruction' | 'assessment' | 'call' | string;
  priority: 'urgent' | 'high' | 'medium' | 'low' | string;
  status: 'scheduled' | 'completed' | 'skipped' | 'cancelled' | string;
  auto_adjusted: boolean;
  auto_reason: string;
  completed_session_id?: string | null;
  created_by: string;
  created_at: string;
  updated_at: string;
}

export interface ScheduledJobItem {
  job_id: string;
  rule_id?: string | null;
  task_type: string;
  protocol_id: string;
  run_at: string;
  expires_at: string;
  status: string;
  attempt_count: number;
  priority: number;
  context?: Record<string, unknown>;
}

export interface InteractionFrequencyBucket {
  date: string;
  sessions: number;
  checkins_completed: number;
  checkins_scheduled: number;
}

export interface CalendarResponse {
  date: string;
  scheduled_checkins: ScheduledCheckin[];
  scheduled_jobs: ScheduledJobItem[];
  sessions_on_date: SessionRecord[];
  frequency_14d: InteractionFrequencyBucket[];
  total_sessions_7d: number;
  preferred_timing: {
    pref_key: string;
    pref_value: Record<string, unknown>;
    rationale: string;
    updated_at: string;
  } | null;
  due_prompt_notes: ScheduledCheckin[];
}

export interface CoachGameScoreInput {
  game_type: CognitiveGameId;
  summary_text: string;
  metrics: Record<string, unknown>;
  rationale: Record<string, unknown>;
}

export interface OverviewPayload {
  app_name: string;
  care_tier?: CareTier | string;
  db_connected: boolean;
  live: LiveSnapshot;
  counts: {
    sessions: number;
    pending_candidates: number;
    verified_facts: number;
    assessment_scores: number;
    pending_review_items?: number;
    urgent_review_items?: number;
    gallery_items?: number;
    due_checkins?: number;
    checklists?: number;
  };
  latest_summary: SessionSummary | null;
  pending_candidates: MemoryCandidate[];
  review_items?: ReviewItem[];
  due_checkins?: ScheduledCheckin[];
  recent_sessions: SessionRecord[];
}
