import { useEffect, useMemo, useRef, useState } from 'react';
import {
  ArrowLeft,
  Brain,
  Check,
  CloudSun,
  Droplets,
  ExternalLink,
  Mic,
  MicOff,
  Music2,
  Pause,
  Phone,
  PhoneOff,
  Play,
  Plus,
  RotateCcw,
  SkipBack,
  SkipForward,
  SlidersHorizontal,
  Square,
  Volume2,
  Wind,
  X,
} from 'lucide-react';
import { JellyMascot } from './JellyMascot';
import { CoachGamesPanel } from './CoachGamesPanel';
import {
  MASCOT_COLOR_THEMES,
  resolveMascotPalette,
  type MascotColorTheme,
} from '../lib/mascotRig';
import {
  DEFAULT_AMBIENT_TRACKS,
  ambientPlayer,
  type AmbientTrack,
} from '../lib/ambientPlayer';
import type {
  CareTier,
  ChoiceOption,
  CoachGameScoreInput,
  ImageGalleryItem,
  KioskScene,
  LiveSnapshot,
  ScenePayload,
  SessionState,
  TranscriptTurn,
  VideoItem,
} from '../types';

interface TabletScreenProps {
  live: LiveSnapshot;
  kiosk: boolean;
  previewMode: boolean;
  careTier?: CareTier;
  onExit: () => void;
  onAction?: (payload: {
    type: string;
    paused?: boolean;
    id?: string;
    label?: string;
    prompt_text?: string;
  }) => void;
  onSimulateState?: (
    state: SessionState,
    scene?: KioskScene,
    message?: string,
    scenePayload?: ScenePayload
  ) => void;
  onToggleChecklistItem?: (checklistId: number, itemId?: string, resetAll?: boolean) => Promise<void> | void;
  onSaveGameScore?: (payload: CoachGameScoreInput) => Promise<void>;
}

interface PreviewPreset {
  label: string;
  state: SessionState;
  scene: KioskScene;
  scenePayload?: ScenePayload;
}

const PREVIEW_PRESETS: PreviewPreset[] = [
  { label: 'Sleep', state: 'idle', scene: 'idle' },
  { label: 'Wake', state: 'connecting', scene: 'active' },
  { label: 'Listen', state: 'listening', scene: 'active' },
  { label: 'Hear', state: 'hearing', scene: 'active' },
  { label: 'Think', state: 'processing', scene: 'active' },
  { label: 'Talk', state: 'responding', scene: 'active' },
  { label: 'Pause', state: 'paused', scene: 'active' },
  {
    label: 'Choices',
    state: 'listening',
    scene: 'choices',
    scenePayload: {
      prompt: 'Would you like to try a short word game?',
      options: [
        { id: 'yes', label: 'Yes, let’s try', subtitle: 'Takes about two minutes' },
        { id: 'later', label: 'Maybe later', subtitle: 'We can just chat' },
      ],
    },
  },
  {
    label: 'Test options',
    state: 'listening',
    scene: 'choices',
    scenePayload: {
      prompt: 'Which season comes right after spring?',
      options: [
        { id: 'summer', label: 'Summer' },
        { id: 'autumn', label: 'Autumn' },
        { id: 'winter', label: 'Winter' },
        { id: 'repeat', label: 'Ask me again' },
      ],
    },
  },
  {
    label: 'Timer',
    state: 'listening',
    scene: 'timer',
    scenePayload: {
      timer: {
        label: 'Tea steeping',
        duration_s: 180,
        remaining_s: 142,
      },
    },
  },
  {
    label: 'Music',
    state: 'listening',
    scene: 'media',
    scenePayload: {
      media: {
        playing: true,
        track_index: 0,
        track: DEFAULT_AMBIENT_TRACKS[0],
        tracks: DEFAULT_AMBIENT_TRACKS,
      },
    },
  },
  {
    label: 'Weather',
    state: 'responding',
    scene: 'weather',
    scenePayload: {
      weather: 'Portland · 47°F · H:52° L:39°',
      weather_card: {
        location: 'Portland, Oregon',
        temperature_f: 47,
        feels_like_f: 44,
        high_f: 52,
        low_f: 39,
        humidity_pct: 68,
        wind_mph: 7,
        precip_chance_pct: 20,
        spoken_summary:
          'It is currently 47 degrees Fahrenheit in Portland, with a high of 52 and a low of 39 degrees Fahrenheit.',
      },
    },
  },
  {
    label: 'Videos',
    state: 'listening',
    scene: 'video',
    scenePayload: {
      video: {
        selected_id: 'forest_walk',
        selected: {
          id: 'forest_walk',
          title: 'Peaceful Forest Walk',
          category: 'nature',
          duration: '30 minutes',
          source: 'YouTube',
          embed_url: 'https://www.youtube-nocookie.com/embed/xNN7iTA57jM',
          watch_url: 'https://www.youtube.com/watch?v=xNN7iTA57jM',
          description: 'Sunlight filtering through tall trees with soft birdsong.',
        },
        items: [
          {
            id: 'forest_walk',
            title: 'Peaceful Forest Walk',
            category: 'nature',
            duration: '30 minutes',
            source: 'YouTube',
            embed_url: 'https://www.youtube-nocookie.com/embed/xNN7iTA57jM',
            watch_url: 'https://www.youtube.com/watch?v=xNN7iTA57jM',
            description: 'Sunlight filtering through tall trees with soft birdsong.',
          },
          {
            id: 'ocean_waves',
            title: 'Relaxing Ocean Waves',
            category: 'nature',
            duration: '20 minutes',
            source: 'YouTube',
            embed_url: 'https://www.youtube-nocookie.com/embed/bn9F19Hi1Lk',
            watch_url: 'https://www.youtube.com/watch?v=bn9F19Hi1Lk',
            description: 'Calm blue waves rolling onto a quiet sandy shore.',
          },
          {
            id: 'garden_birds',
            title: 'Backyard Songbirds',
            category: 'birds',
            duration: '15 minutes',
            source: 'YouTube',
            embed_url: 'https://www.youtube-nocookie.com/embed/Qm846KdZN_c',
            watch_url: 'https://www.youtube.com/watch?v=Qm846KdZN_c',
            description: 'Colorful songbirds visiting a sunny garden feeder.',
          },
        ],
      },
    },
  },
  {
    label: 'Search card',
    state: 'responding',
    scene: 'search_results',
    scenePayload: {
      web_card: {
        title: 'Robins in the Pacific Northwest',
        source: 'Example Reference',
        summary: 'American robins often gather near backyard feeders in the morning and feed on earthworms, berries, and suet.',
        results: [
          {
            title: 'Backyard Bird Guide: American Robin',
            source: 'audubon.org',
            snippet: 'Common year-round in Portland gardens, singing softly before sunrise.',
          },
          {
            title: 'What Do Robins Like to Eat?',
            source: 'allaboutbirds.org',
            snippet: 'Tray feeders with dried mealworms, chopped apples, and raisins attract them best.',
          },
        ],
      },
    },
  },
  {
    label: 'Assessment Wait',
    state: 'listening',
    scene: 'assessment_neutral',
    scenePayload: {
      phase_id: 'trial_1',
      phase_label: 'Trial 1 — Recall Words',
      await_manual_continue: true,
      instruction: 'Say every word you remember out loud. Take all the time you need, then press Done.',
      phase_started_at: '2020-01-01T00:00:00Z',
      assessment_buttons: { next: true, done: true },
      phase_index: 0,
      phase_total: 10,
      phase_steps: [
        { phase_id: 'trial_1', label: 'Trial 1' },
        { phase_id: 'trial_2', label: 'Trial 2' },
        { phase_id: 'trial_3', label: 'Trial 3' },
        { phase_id: 'trial_4', label: 'Trial 4' },
        { phase_id: 'trial_5', label: 'Trial 5' },
        { phase_id: 'list_b_interference', label: 'List B' },
        { phase_id: 'short_delay_free', label: 'Short free recall' },
        { phase_id: 'short_delay_cued', label: 'Short cued recall' },
        { phase_id: 'long_delay_free', label: 'Long free recall' },
        { phase_id: 'recognition', label: 'Recognition' },
      ],
    },
  },
  {
    label: 'Checklist',
    state: 'listening',
    scene: 'checklist',
    scenePayload: {
      checklist: {
        id: 1,
        title: 'Leaving the House',
        trigger_hint: 'before heading out',
        tier: 'helper',
        enabled: true,
        last_completed_at: null,
        items: [
          { id: 'keys', label: 'House keys', checked: true },
          { id: 'phone', label: 'Phone charged & in pocket', checked: false },
          { id: 'wallet', label: 'Wallet or purse', checked: false },
          { id: 'stove', label: 'Stove & kettle turned off', checked: false },
        ],
      },
    },
  },
  {
    label: 'Brain Game',
    state: 'listening',
    scene: 'brain_game',
    scenePayload: {
      brain_game: { game: 'number_span' },
    },
  },
];

const COLOR_THEME_OPTIONS: Array<{ id: MascotColorTheme; label: string; dot: string }> = [
  { id: 'auto', label: 'Signature', dot: 'linear-gradient(135deg, #7dd3fc, #2292b2, #0e4670)' },
  { id: 'ocean', label: 'Ocean', dot: 'rgb(59, 130, 246)' },
  { id: 'sage', label: 'Sage', dot: 'rgb(16, 185, 129)' },
  { id: 'lavender', label: 'Lavender', dot: 'rgb(139, 92, 246)' },
  { id: 'amber', label: 'Amber', dot: 'rgb(245, 158, 11)' },
  { id: 'coral', label: 'Coral', dot: 'rgb(244, 114, 102)' },
  { id: 'slate', label: 'Slate', dot: 'rgb(100, 116, 139)' },
];

function computeAvatarSize(stageMode: 'sleeping' | 'center' | 'split'): number {
  if (typeof window === 'undefined') return stageMode === 'center' ? 420 : 320;
  const vw = window.innerWidth;
  const vh = window.innerHeight;
  if (vw < 640) {
    if (stageMode === 'split') return Math.round(Math.max(150, Math.min(vw * 0.44, vh * 0.24, 210)));
    return Math.round(Math.max(250, Math.min(vw * 0.82, vh * 0.48, 360)));
  }
  if (stageMode === 'split') {
    return Math.round(Math.max(250, Math.min(vw * 0.3, vh * 0.48, 360)));
  }
  if (stageMode === 'sleeping') {
    return Math.round(Math.max(300, Math.min(vw * 0.42, vh * 0.48, 430)));
  }
  return Math.round(Math.max(340, Math.min(vw * 0.46, vh * 0.56, 480)));
}

function formatCountdown(seconds: number): string {
  const safe = Math.max(0, Math.floor(seconds));
  const mins = Math.floor(safe / 60);
  const secs = safe % 60;
  return `${mins}:${secs.toString().padStart(2, '0')}`;
}

export function TabletScreen({
  live,
  kiosk,
  previewMode,
  careTier = 'caretaker',
  onExit,
  onAction,
  onSimulateState,
  onToggleChecklistItem,
  onSaveGameScore,
}: TabletScreenProps) {
  const [now, setNow] = useState(() => new Date());
  // Bundle stamp: lets you tell an old `dist/` build from the current source.
  const [buildId, setBuildId] = useState<string>('');
  const [bundleStale, setBundleStale] = useState<boolean>(false);
  useEffect(() => {
    let cancelled = false;
    fetch('/api/build')
      .then((res) => (res.ok ? res.json() : null))
      .then((info) => {
        if (cancelled || !info) return;
        setBuildId(typeof info.build_id === 'string' ? info.build_id : '');
        setBundleStale(Boolean(info.stale));
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, []);
  const [viewportTick, setViewportTick] = useState(0);
  const [previewOpen, setPreviewOpen] = useState(false);
  const [colorTheme, setColorTheme] = useState<MascotColorTheme>('auto');
  const [selectedChoiceId, setSelectedChoiceId] = useState<string | null>(null);
  const [dismissedSceneKey, setDismissedSceneKey] = useState<string | null>(null);
  // In-card web viewer: links open inside the search card instead of a new tab.
  const [webFrameUrl, setWebFrameUrl] = useState<string | null>(null);
  const [timerSecondsLeft, setTimerSecondsLeft] = useState<number | null>(null);
  const [timerPaused, setTimerPaused] = useState(false);
  const [mediaIndex, setMediaIndex] = useState(0);
  const [mediaPlaying, setMediaPlaying] = useState(false);
  const [mediaElapsed, setMediaElapsed] = useState(0);
  const [mediaDuration, setMediaDuration] = useState(0);
  const [mediaVolume, setMediaVolume] = useState(0.35);
  const [selectedVideoId, setSelectedVideoId] = useState<string | null>(null);
  const [lightboxImage, setLightboxImage] = useState<ImageGalleryItem | null>(null);
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const transcriptEndRef = useRef<HTMLDivElement | null>(null);
  const scrollContainerRef = useRef<HTMLDivElement | null>(null);
  const assessmentScrollRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const timer = window.setInterval(() => setNow(new Date()), 15000);
    return () => window.clearInterval(timer);
  }, []);

  useEffect(() => {
    const onResize = () => setViewportTick((n) => n + 1);
    window.addEventListener('resize', onResize);
    return () => window.removeEventListener('resize', onResize);
  }, []);

  // Ensure ambient audio stops cleanly on unmount.
  useEffect(() => () => ambientPlayer.stop(), []);

  const state: SessionState = live.state ?? 'idle';
  const scene: string = live.scene || (state === 'idle' || state === 'ended' ? 'idle' : 'active');
  const payload = live.scene_payload ?? {};
  const isIdle = scene === 'idle' && (state === 'idle' || state === 'ended');

  const options: ChoiceOption[] = useMemo(
    () => (scene === 'choices' && Array.isArray(payload.options) ? payload.options : []),
    [scene, payload.options]
  );

  const timerPayload = scene === 'timer' ? payload.timer : undefined;
  const mediaPayload = scene === 'media' ? payload.media : undefined;
  const weatherCard = scene === 'weather' ? payload.weather_card : undefined;
  const videoPayload = scene === 'video' ? payload.video : undefined;
  const imagesPayload = scene === 'images' ? payload.images : undefined;
  const webCard =
    scene === 'web_card' || scene === 'search_results' ? payload.web_card : undefined;
  const checklistPayload = scene === 'checklist' ? payload.checklist : undefined;
  const brainGamePayload = scene === 'brain_game' ? payload.brain_game : undefined;
  const isAssessmentHold = scene === 'assessment_neutral';
  const hasVisualPrompt = Boolean(live.visual_prompt) && scene !== 'assessment_neutral';
  // Hard-coded assessment buttons: "Next" once the instructions have finished being
  // read, "Done" once the speaker has answered. Both stay locked while the model is
  // still talking, so the phase can never advance (or be skipped) mid-instruction.
  const [assessmentStage, setAssessmentStage] = useState<'instructions' | 'answer'>('instructions');
  // "Done" is sticky per phase: once the speaker has answered (or tapped Next), the button
  // must not flip back to "Next" because a later status event lagged behind the transcript.
  const [answeredPhases, setAnsweredPhases] = useState<Record<string, boolean>>({});
  useEffect(() => {
    // Only a *new* phase resets the button. A re-emit of the same phase (the timed
    // word list, a status refresh) used to flip "Done" back to "Next".
    setAssessmentStage('instructions');
  }, [payload.phase_id]);
  const assessmentModelSpeaking =
    state === 'responding' || state === 'processing' || state === 'connecting';

  const mediaTracks: AmbientTrack[] = useMemo(
    () =>
      mediaPayload?.tracks && mediaPayload.tracks.length > 0
        ? mediaPayload.tracks
        : DEFAULT_AMBIENT_TRACKS,
    [mediaPayload?.tracks]
  );
  const currentTrack: AmbientTrack = mediaTracks[mediaIndex % mediaTracks.length] ?? DEFAULT_AMBIENT_TRACKS[0];
  const isLocalAudio = Boolean(currentTrack.audio_url);

  const activeVideo: VideoItem | undefined = useMemo(() => {
    if (!videoPayload || !videoPayload.items?.length) return undefined;
    const match = videoPayload.items.find((v) => v.id === (selectedVideoId ?? videoPayload.selected_id));
    return match ?? videoPayload.selected ?? videoPayload.items[0];
  }, [videoPayload, selectedVideoId]);

  const sceneKey = `${scene}:${payload.prompt ?? ''}:${payload.phase_id ?? ''}:${timerPayload?.label ?? ''}:${webCard?.title ?? ''}:${weatherCard?.location ?? ''}:${mediaPayload?.track?.id ?? ''}:${videoPayload?.selected_id ?? ''}:${imagesPayload?.query ?? ''}:${imagesPayload?.items?.length ?? 0}:${checklistPayload?.id ?? ''}:${brainGamePayload?.game ?? ''}:${live.visual_prompt?.title ?? ''}`;

  const showSidePanel =
    !isIdle &&
    dismissedSceneKey !== sceneKey &&
    (options.length > 0 ||
      Boolean(timerPayload) ||
      Boolean(mediaPayload) ||
      Boolean(weatherCard) ||
      Boolean(videoPayload && videoPayload.items?.length) ||
      Boolean(imagesPayload && imagesPayload.items?.length) ||
      Boolean(webCard) ||
      Boolean(checklistPayload) ||
      Boolean(brainGamePayload) ||
      isAssessmentHold ||
      hasVisualPrompt ||
      scene === 'incoming_call' ||
      scene === 'in_call');

  const stageMode: 'sleeping' | 'center' | 'split' = isIdle
    ? 'sleeping'
    : showSidePanel
      ? 'split'
      : 'center';

  const mascotSize = useMemo(
    () => computeAvatarSize(stageMode),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [stageMode, viewportTick]
  );

  useEffect(() => {
    setSelectedChoiceId(null);
    setDismissedSceneKey(null);
    setWebFrameUrl(null);
    setTimerPaused(false);
    setLightboxImage(null);
  }, [sceneKey]);

  useEffect(() => {
    if (!lightboxImage) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setLightboxImage(null);
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [lightboxImage]);

  // Sync incoming media scene payload into local player state & Web Audio / HTMLAudio engine.
  useEffect(() => {
    if (scene !== 'media' || !mediaPayload || dismissedSceneKey === sceneKey) {
      setMediaPlaying(false);
      ambientPlayer.stop();
      audioRef.current?.pause();
      return;
    }
    if (typeof mediaPayload.track_index === 'number') {
      setMediaIndex(mediaPayload.track_index);
    } else if (mediaPayload.track?.id) {
      const idx = mediaTracks.findIndex((t) => t.id === mediaPayload.track.id);
      if (idx >= 0) setMediaIndex(idx);
    }
    setMediaPlaying(Boolean(mediaPayload.playing));
    setMediaElapsed(0);
    setMediaDuration(0);
  }, [scene, mediaPayload, mediaTracks, dismissedSceneKey, sceneKey]);

  useEffect(() => {
    ambientPlayer.setVolume(mediaVolume);
    if (audioRef.current) {
      audioRef.current.volume = mediaVolume;
    }
  }, [mediaVolume]);

  useEffect(() => {
    const audioEl = audioRef.current;
    if (scene !== 'media' || !mediaPlaying || isIdle || dismissedSceneKey === sceneKey) {
      ambientPlayer.stop();
      audioEl?.pause();
      return;
    }
    if (isLocalAudio) {
      ambientPlayer.stop();
      if (audioEl) {
        audioEl.volume = mediaVolume;
        void audioEl.play().catch(() => {
          setMediaPlaying(false);
        });
      }
      return;
    }
    audioEl?.pause();
    ambientPlayer.start(currentTrack.mood);
    const tick = window.setInterval(() => {
      setMediaElapsed((prev) => {
        if (prev + 1 >= currentTrack.duration_s) {
          setMediaIndex((idx) => (idx + 1) % mediaTracks.length);
          return 0;
        }
        return prev + 1;
      });
    }, 1000);
    return () => window.clearInterval(tick);
  }, [
    scene,
    mediaPlaying,
    isLocalAudio,
    currentTrack.audio_url,
    currentTrack.mood,
    currentTrack.duration_s,
    mediaTracks.length,
    mediaVolume,
    isIdle,
    dismissedSceneKey,
    sceneKey,
  ]);

  useEffect(() => {
    if (videoPayload) {
      setSelectedVideoId(videoPayload.selected_id ?? videoPayload.items?.[0]?.id ?? null);
    } else {
      setSelectedVideoId(null);
    }
  }, [videoPayload]);

  // Local countdown tick for timer cards
  useEffect(() => {
    if (!timerPayload) {
      setTimerSecondsLeft(null);
      return;
    }
    const computeRemaining = () => {
      if (timerPayload.ends_at) {
        const diff = (new Date(timerPayload.ends_at).getTime() - Date.now()) / 1000;
        return Math.max(0, Math.ceil(diff));
      }
      return Math.max(0, Math.floor(timerPayload.remaining_s ?? timerPayload.duration_s));
    };
    setTimerSecondsLeft(computeRemaining());
  }, [timerPayload]);

  useEffect(() => {
    if (!timerPayload || timerPaused) return;
    const id = window.setInterval(() => {
      setTimerSecondsLeft((prev) => {
        if (prev === null) return null;
        return prev > 0 ? prev - 1 : 0;
      });
    }, 1000);
    return () => window.clearInterval(id);
  }, [timerPayload, timerPaused]);

  // Smooth auto-scroll on rolling transcript updates (including token streaming deltas)
  const visibleTurns: TranscriptTurn[] = useMemo(
    () => live.recent_turns.filter((t) => t.role !== 'system' && t.text.trim()).slice(-18),
    [live.recent_turns]
  );
  const lastTurnText = visibleTurns[visibleTurns.length - 1]?.text ?? '';

  useEffect(() => {
    if (isIdle) return;
    const container = scrollContainerRef.current;
    if (!container) return;
    // Pin to the bottom as new text streams in (instant, so fast deltas never lag behind).
    container.scrollTop = container.scrollHeight;
  }, [visibleTurns.length, lastTurnText, isIdle]);

  // Only the turns spoken *in this phase* are shown: the screen refreshes on every new
  // activity instead of carrying the previous conversation forward.
  const assessmentUserTurns = useMemo(() => {
    const cutoff = Date.parse(payload.phase_started_at ?? '');
    if (Number.isNaN(cutoff)) return [];
    return (live.recent_turns ?? [])
      .filter((t) => {
        if (t.role !== 'user' || !(t.text || '').trim()) return false;
        const ts = Date.parse(t.timestamp);
        return Number.isNaN(ts) || ts >= cutoff;
      })
      .slice(-8);
  }, [live.recent_turns, payload.phase_started_at]);
  const lastAssessmentTurnText = assessmentUserTurns[assessmentUserTurns.length - 1]?.text ?? '';
  // "Next" becomes "Done" the moment the speaker has actually answered this phase.
  // Strict filter (no previous-turn fallback): a stale turn from the last phase must
  // not make the button read "Done" before the speaker has said anything.
  const assessmentTurnsThisPhase = useMemo(() => {
    const cutoff = Date.parse(payload.phase_started_at ?? '');
    if (Number.isNaN(cutoff)) return [];
    return (live.recent_turns ?? []).filter((t) => {
      if (t.role !== 'user' || !(t.text || '').trim()) return false;
      const ts = Date.parse(t.timestamp);
      return Number.isNaN(ts) || ts >= cutoff;
    });
  }, [live.recent_turns, payload.phase_started_at]);
  useEffect(() => {
    const phaseId = payload.phase_id;
    if (!phaseId || assessmentTurnsThisPhase.length === 0) return;
    setAnsweredPhases((prev) => (prev[phaseId] ? prev : { ...prev, [phaseId]: true }));
  }, [assessmentTurnsThisPhase.length, payload.phase_id]);

  const assessmentAnswerReady =
    assessmentStage === 'answer' || Boolean(answeredPhases[payload.phase_id ?? '']);
  const assessmentButtonLocked = assessmentModelSpeaking;

  useEffect(() => {
    if (assessmentScrollRef.current) {
      assessmentScrollRef.current.scrollTop = assessmentScrollRef.current.scrollHeight;
    }
  }, [assessmentUserTurns.length, lastAssessmentTurnText]);

  const activePalette = resolveMascotPalette(state, colorTheme);
  const timeStr = now.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
  const dateStr = now.toLocaleDateString([], {
    weekday: 'long',
    month: 'long',
    day: 'numeric',
  });

  const hideControls =
    isIdle ||
    scene === 'assessment_neutral' ||
    scene === 'incoming_call' ||
    scene === 'in_call';

  const send = (action: {
    type: string;
    paused?: boolean;
    playing?: boolean;
    id?: string;
    label?: string;
    prompt_text?: string;
  }) => {
    if (onAction) {
      onAction(action);
      return;
    }
    if (!previewMode || !onSimulateState) return;
    if (action.type === 'start_session') {
      onSimulateState('connecting', 'active', '');
    } else if (action.type === 'pause_audio') {
      onSimulateState(action.paused ? 'paused' : 'listening', 'active', '');
    } else if (action.type === 'end_session') {
      onSimulateState('idle', 'idle', '');
    } else if (action.type === 'choice_selected' || action.type === 'assessment_continue') {
      onSimulateState('responding', 'active', '');
    }
  };

  // Media mute: while a video or music is on screen the microphone is muted, otherwise the
  // mic hears the video, turn detection fires, and the assistant answers the TV.
  const mediaActive =
    (scene === 'video' && Boolean(videoPayload)) ||
    (scene === 'media' && mediaPlaying && !isIdle && dismissedSceneKey !== sceneKey);
  const [talkOverMedia, setTalkOverMedia] = useState(false);
  useEffect(() => {
    setTalkOverMedia(false);
  }, [sceneKey]);
  const mediaMuted = mediaActive && !talkOverMedia;
  const mediaMuteRef = useRef<boolean | null>(null);
  useEffect(() => {
    if (mediaMuteRef.current === mediaMuted) return;
    mediaMuteRef.current = mediaMuted;
    send({ type: 'media_playing', playing: mediaMuted });
  }, [mediaMuted]);

  const handleMascotTap = () => {
    if (isIdle) {
      send({ type: 'start_session' });
    } else if (state === 'paused') {
      send({ type: 'pause_audio', paused: false });
    }
  };

  const handleChoiceClick = (opt: ChoiceOption) => {
    setSelectedChoiceId(opt.id);
    window.setTimeout(() => {
      send({ type: 'choice_selected', id: opt.id, label: opt.label });
    }, 180);
  };

  const timerProgress = (() => {
    if (!timerPayload || timerSecondsLeft === null || timerPayload.duration_s <= 0) return 0;
    return Math.max(0, Math.min(1, timerSecondsLeft / timerPayload.duration_s));
  })();

  const ringRadius = 64;
  const ringCircumference = 2 * Math.PI * ringRadius;

  return (
    <div
      className="relative flex h-[100dvh] w-full flex-col overflow-hidden bg-[#08101c] text-[#f1f6fb] transition-[background-image] duration-1000 stage-ease"
      style={{
        backgroundImage: `radial-gradient(circle at ${stageMode === 'split' ? '28% 50%' : '50% 48%'}, ${activePalette.ambientGlow}, transparent 60%)`,
      }}
    >
      {/* Subtle top escape hatch (never shown on dedicated kiosk) */}
      {!kiosk && (
        <div className="pointer-events-none fixed top-0 right-0 left-0 z-30 flex items-center justify-end p-5">
          <button
            type="button"
            onClick={onExit}
            className="pointer-events-auto inline-flex items-center gap-1.5 rounded-xl border border-white/10 bg-slate-900/45 px-3.5 py-2 text-xs font-medium text-slate-300/90 backdrop-blur-md transition-colors hover:border-white/25 hover:text-white focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-sky-300/80 whitespace-nowrap shrink-0"
          >
            <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
            Dashboard
          </button>
        </div>
      )}

      {/* Main animated stage: clock slides up & fades out, avatar glides & scales, side panel slides in */}
      <main className="relative flex min-h-0 flex-1 flex-col items-center justify-center px-5 pt-6 pb-20 sm:px-10">
        {/* Idle clock / date / weather — smoothly slides up and fades away on wake */}
        <div
          aria-hidden={!isIdle}
          className={`pointer-events-none absolute top-[8vh] right-0 left-0 z-10 flex flex-col items-center text-center transition-all duration-700 stage-ease sm:top-[10vh] ${
            isIdle
              ? 'translate-y-0 scale-100 opacity-100'
              : '-translate-y-12 scale-95 opacity-0'
          }`}
        >
          <div className="font-display text-[clamp(3.2rem,10vw,6.25rem)] font-semibold leading-none tracking-[0.015em] text-slate-50/95 tabular-nums">
            {timeStr}
          </div>
          <div className="mt-2 text-[clamp(1rem,2.6vw,1.45rem)] font-normal text-slate-300/75">
            {dateStr}
          </div>
          {payload.weather && (
            <div className="mt-1.5 text-sm text-slate-400/75 sm:text-base">{payload.weather}</div>
          )}
        </div>

        {/* Flex choreography container for Avatar + Side Panel */}
        <div
          className={`relative flex w-full max-w-6xl flex-1 items-center justify-center gap-6 transition-all duration-700 stage-ease ${
            stageMode === 'split' ? 'flex-col lg:flex-row lg:items-center lg:gap-12' : 'flex-col'
          }`}
        >
          {/* Main Character Avatar — NEVER unmounts between sleep, wake, talk, or split */}
          <div
            className={`relative z-20 flex shrink-0 flex-col items-center justify-center transition-all duration-700 stage-ease ${
              stageMode === 'sleeping'
                ? 'translate-y-[10vh] sm:translate-y-[11vh]'
                : stageMode === 'split'
                  ? 'translate-y-0 lg:w-[38%]'
                  : visibleTurns.length > 0 && scene !== 'assessment_neutral'
                    ? '-translate-y-[4vh] sm:-translate-y-[3vh]'
                    : 'translate-y-0'
            }`}
          >
            <JellyMascot
              state={state}
              scene={scene}
              size={mascotSize}
              audioLevel={live.audio_level}
              colorTheme={colorTheme}
              interactive
              ariaLabel={
                isIdle
                  ? 'Tap to talk'
                  : state === 'paused'
                    ? 'Tap companion to resume'
                    : 'Companion'
              }
              onTap={handleMascotTap}
            />

            {/* Gentle tap cue — smoothly dissolves away once awake */}
            <button
              type="button"
              onClick={handleMascotTap}
              tabIndex={isIdle ? 0 : -1}
              className={`mt-1 text-sm font-medium tracking-[0.14em] text-sky-100/65 uppercase transition-all duration-500 stage-ease hover:text-sky-50 focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-sky-300/70 ${
                isIdle ? 'translate-y-0 opacity-100' : 'pointer-events-none translate-y-4 opacity-0'
              }`}
            >
              Tap to talk
            </button>
          </div>

          {/* Right Companion Panel (choices, test options, timers, web/search cards, calls) */}
          <section
            aria-hidden={!showSidePanel}
            className={`z-20 w-full transition-all duration-700 stage-ease lg:min-w-0 lg:flex-1 ${
              showSidePanel
                ? `translate-x-0 scale-100 opacity-100 ${
                    visibleTurns.length > 0 && !isIdle
                      ? 'max-h-[46vh] lg:max-h-[52vh]'
                      : 'max-h-[58vh] lg:max-h-[74vh]'
                  }`
                : 'pointer-events-none max-h-0 translate-x-10 scale-95 overflow-hidden opacity-0 lg:w-0 lg:flex-none'
            }`}
          >
            <div className="no-scrollbar mx-auto flex w-full max-w-2xl flex-col gap-5 overflow-y-auto rounded-3xl border border-white/10 bg-[#0d1829]/72 p-6 text-left backdrop-blur-xl sm:p-8">
              {/* Choices / Interactive Test Options */}
              {options.length > 0 && (
                <div className="space-y-5">
                  {payload.prompt && (
                    <h2 className="font-display text-[clamp(1.35rem,2.6vw,2rem)] font-semibold leading-snug text-slate-50">
                      {payload.prompt}
                    </h2>
                  )}
                  <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                    {options.map((opt, idx) => {
                      const selected = selectedChoiceId === opt.id;
                      return (
                        <button
                          key={opt.id}
                          type="button"
                          onClick={() => handleChoiceClick(opt)}
                          className={`group flex min-h-[68px] flex-col items-start justify-center rounded-2xl border px-5 py-4 text-left transition-all duration-150 active:scale-[0.98] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-sky-300/80 ${
                            selected
                              ? 'border-sky-300/70 bg-sky-400/20 text-white'
                              : 'border-white/12 bg-white/[0.04] text-slate-100 hover:border-sky-200/40 hover:bg-white/[0.09]'
                          }`}
                        >
                          <span className="flex w-full items-baseline gap-3 text-lg font-medium leading-snug">
                            <span className="font-mono text-xs text-sky-200/60 tabular-nums">
                              {idx + 1}
                            </span>
                            <span>{opt.label || opt.id}</span>
                          </span>
                          {opt.subtitle && (
                            <span className="mt-1 pl-5 text-sm text-slate-300/75">
                              {opt.subtitle}
                            </span>
                          )}
                        </button>
                      );
                    })}
                  </div>
                </div>
              )}

              {/* Live Timer Card */}
              {timerPayload && timerSecondsLeft !== null && (
                <div className="flex flex-col items-center gap-5 py-3 text-center">
                  <div className="relative flex h-40 w-40 items-center justify-center">
                    <svg className="h-40 w-40 -rotate-90" viewBox="0 0 156 156" aria-hidden="true">
                      <circle
                        cx="78"
                        cy="78"
                        r={ringRadius}
                        fill="none"
                        stroke="rgba(148, 163, 184, 0.16)"
                        strokeWidth="8"
                      />
                      <circle
                        cx="78"
                        cy="78"
                        r={ringRadius}
                        fill="none"
                        stroke="#67e8f9"
                        strokeWidth="8"
                        strokeLinecap="round"
                        strokeDasharray={ringCircumference}
                        strokeDashoffset={ringCircumference * (1 - timerProgress)}
                        className="transition-[stroke-dashoffset] duration-700 ease-linear"
                      />
                    </svg>
                    <div className="absolute font-display text-4xl font-semibold tracking-tight text-slate-50 tabular-nums">
                      {formatCountdown(timerSecondsLeft)}
                    </div>
                  </div>
                  <div className="space-y-1">
                    <h2 className="font-display text-2xl font-semibold text-slate-50">
                      {timerPayload.label}
                    </h2>
                    <div className="text-sm text-slate-300/75">
                      {timerSecondsLeft === 0
                        ? 'Time is up'
                        : timerPaused
                          ? 'Paused'
                          : 'Counting down gently'}
                    </div>
                  </div>
                  <div className="flex flex-wrap justify-center gap-2.5">
                    <button
                      type="button"
                      onClick={() => setTimerPaused((p) => !p)}
                      className="inline-flex min-h-[44px] items-center gap-2 rounded-xl border border-sky-300/35 bg-sky-400/15 px-5 py-2 text-sm font-medium text-sky-100 transition-colors hover:bg-sky-400/25"
                    >
                      {timerPaused ? (
                        <>
                          <Play className="h-4 w-4" aria-hidden="true" />
                          Resume
                        </>
                      ) : (
                        <>
                          <Pause className="h-4 w-4" aria-hidden="true" />
                          Pause
                        </>
                      )}
                    </button>
                    <button
                      type="button"
                      onClick={() => setTimerSecondsLeft((prev) => (prev ?? 0) + 60)}
                      className="inline-flex min-h-[44px] items-center gap-1.5 rounded-xl border border-white/14 bg-white/[0.05] px-4 py-2 text-sm font-medium text-slate-200 transition-colors hover:bg-white/[0.1]"
                    >
                      <Plus className="h-4 w-4" aria-hidden="true" />1 min
                    </button>
                    <button
                      type="button"
                      onClick={() => setDismissedSceneKey(sceneKey)}
                      className="inline-flex min-h-[44px] items-center gap-2 rounded-xl border border-white/14 bg-white/[0.05] px-4 py-2 text-sm font-medium text-slate-300 transition-colors hover:bg-white/[0.1]"
                    >
                      <X className="h-4 w-4" aria-hidden="true" />
                      Dismiss
                    </button>
                  </div>
                </div>
              )}

              {/* Calm Offline / Gallery Media Player Card */}
              {mediaPayload && (
                <div className="space-y-5">
                  {currentTrack.audio_url && (
                    <audio
                      ref={audioRef}
                      src={currentTrack.audio_url}
                      preload="metadata"
                      onLoadedMetadata={(e) => {
                        const d = e.currentTarget.duration;
                        if (Number.isFinite(d) && d > 0) setMediaDuration(d);
                      }}
                      onTimeUpdate={(e) => setMediaElapsed(e.currentTarget.currentTime)}
                      onEnded={() => {
                        setMediaElapsed(0);
                        setMediaDuration(0);
                        if (mediaTracks.length > 1) {
                          setMediaIndex((idx) => (idx + 1) % mediaTracks.length);
                        } else {
                          setMediaPlaying(false);
                        }
                      }}
                      className="hidden"
                    />
                  )}
                  <div className="flex items-start justify-between gap-4">
                    <div className="flex items-center gap-3.5">
                      <div className="flex h-14 w-14 shrink-0 items-center justify-center rounded-2xl bg-gradient-to-br from-sky-400/30 via-teal-500/25 to-slate-800/80 ring-1 ring-white/15">
                        <Music2 className="h-7 w-7 text-sky-200" aria-hidden="true" />
                      </div>
                      <div>
                        <h2 className="font-display text-2xl font-semibold text-slate-50">
                          {currentTrack.title}
                        </h2>
                        <div className="text-sm text-slate-300/75">
                          {currentTrack.description || currentTrack.artist || 'Calm ambient audio'}
                        </div>
                      </div>
                    </div>
                    <button
                      type="button"
                      onClick={() => {
                        setMediaPlaying(false);
                        ambientPlayer.stop();
                        audioRef.current?.pause();
                        setDismissedSceneKey(sceneKey);
                      }}
                      aria-label="Close music player"
                      className="inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border border-white/10 bg-white/[0.04] text-slate-300 transition-colors hover:bg-white/[0.1] hover:text-white"
                    >
                      <X className="h-4 w-4" aria-hidden="true" />
                    </button>
                  </div>

                  {/* Progress bar */}
                  <div className="space-y-1.5">
                    <div className="h-2 w-full overflow-hidden rounded-full bg-white/10">
                      <div
                        className="h-full rounded-full bg-gradient-to-r from-sky-300 to-teal-300 transition-[width] duration-700 ease-linear"
                        style={{
                          width: `${Math.min(
                            100,
                            (mediaElapsed / Math.max(1, mediaDuration || currentTrack.duration_s)) * 100
                          )}%`,
                        }}
                      />
                    </div>
                    <div className="flex justify-between text-xs text-slate-400 tabular-nums">
                      <span>{formatCountdown(mediaElapsed)}</span>
                      <span>{formatCountdown(mediaDuration || currentTrack.duration_s)}</span>
                    </div>
                  </div>

                  {/* Transport controls */}
                  <div className="flex items-center justify-center gap-4">
                    <button
                      type="button"
                      onClick={() => {
                        setMediaIndex((idx) => (idx - 1 + mediaTracks.length) % mediaTracks.length);
                        setMediaElapsed(0);
                        setMediaPlaying(true);
                      }}
                      aria-label="Previous track"
                      className="inline-flex h-12 w-12 items-center justify-center rounded-full border border-white/12 bg-white/[0.05] text-slate-100 transition-colors hover:bg-white/[0.12]"
                    >
                      <SkipBack className="h-5 w-5" aria-hidden="true" />
                    </button>
                    <button
                      type="button"
                      onClick={() => setMediaPlaying((p) => !p)}
                      aria-label={mediaPlaying ? 'Pause music' : 'Play music'}
                      className="inline-flex h-16 w-16 items-center justify-center rounded-full bg-sky-300/90 text-slate-950 transition-transform hover:scale-105 hover:bg-sky-200 active:scale-95"
                    >
                      {mediaPlaying ? (
                        <Pause className="h-7 w-7 fill-current" aria-hidden="true" />
                      ) : (
                        <Play className="ml-0.5 h-7 w-7 fill-current" aria-hidden="true" />
                      )}
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setMediaIndex((idx) => (idx + 1) % mediaTracks.length);
                        setMediaElapsed(0);
                        setMediaPlaying(true);
                      }}
                      aria-label="Next track"
                      className="inline-flex h-12 w-12 items-center justify-center rounded-full border border-white/12 bg-white/[0.05] text-slate-100 transition-colors hover:bg-white/[0.12]"
                    >
                      <SkipForward className="h-5 w-5" aria-hidden="true" />
                    </button>
                  </div>

                  {/* Volume + Track chips */}
                  <div className="flex items-center gap-3 pt-1">
                    <Volume2 className="h-4 w-4 shrink-0 text-slate-400" aria-hidden="true" />
                    <input
                      type="range"
                      min={0}
                      max={1}
                      step={0.05}
                      value={mediaVolume}
                      onChange={(e) => setMediaVolume(parseFloat(e.target.value))}
                      aria-label="Music volume"
                      className="h-1.5 flex-1 cursor-pointer accent-sky-300"
                    />
                  </div>

                  <div className="grid grid-cols-2 gap-2 border-t border-white/10 pt-3">
                    {mediaTracks.map((t, idx) => {
                      const isCurrent = t.id === currentTrack.id;
                      return (
                        <button
                          key={t.id}
                          type="button"
                          onClick={() => {
                            setMediaIndex(idx);
                            setMediaElapsed(0);
                            setMediaPlaying(true);
                          }}
                          className={`rounded-xl border px-3 py-2 text-left text-sm transition-colors ${
                            isCurrent
                              ? 'border-sky-300/45 bg-sky-400/15 text-sky-100'
                              : 'border-white/10 bg-white/[0.03] text-slate-300 hover:bg-white/[0.08]'
                          }`}
                        >
                          <div className="font-medium leading-tight">{t.title}</div>
                        </button>
                      );
                    })}
                  </div>
                </div>
              )}

              {/* Rich Weather Card */}
              {weatherCard && (
                <div className="space-y-5">
                  <div className="flex items-start justify-between gap-4">
                    <div className="flex items-center gap-3.5">
                      <div className="flex h-14 w-14 shrink-0 items-center justify-center rounded-2xl bg-sky-400/15 ring-1 ring-sky-300/25">
                        <CloudSun className="h-8 w-8 text-sky-200" aria-hidden="true" />
                      </div>
                      <div>
                        <h2 className="font-display text-2xl font-semibold text-slate-50">
                          {weatherCard.location}
                        </h2>
                        <div className="text-sm text-slate-300/75">Current local forecast</div>
                      </div>
                    </div>
                    <button
                      type="button"
                      onClick={() => setDismissedSceneKey(sceneKey)}
                      aria-label="Close weather card"
                      className="inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border border-white/10 bg-white/[0.04] text-slate-300 transition-colors hover:bg-white/[0.1] hover:text-white"
                    >
                      <X className="h-4 w-4" aria-hidden="true" />
                    </button>
                  </div>

                  <div className="flex flex-wrap items-baseline gap-6">
                    {weatherCard.temperature_f != null && (
                      <div className="font-display text-6xl font-semibold tracking-tight text-white tabular-nums">
                        {Math.round(weatherCard.temperature_f)}°
                      </div>
                    )}
                    <div className="space-y-1 text-sm text-slate-300/90 sm:text-base">
                      {weatherCard.high_f != null && weatherCard.low_f != null && (
                        <div>
                          High {Math.round(weatherCard.high_f)}° · Low {Math.round(weatherCard.low_f)}°
                        </div>
                      )}
                      {weatherCard.feels_like_f != null && (
                        <div className="text-slate-400">
                          Feels like {Math.round(weatherCard.feels_like_f)}°
                        </div>
                      )}
                    </div>
                  </div>

                  {weatherCard.spoken_summary && (
                    <p className="text-base leading-relaxed text-slate-200/90">
                      {weatherCard.spoken_summary}
                    </p>
                  )}

                  <div className="grid grid-cols-2 gap-3 border-t border-white/10 pt-4 text-sm text-slate-300">
                    {weatherCard.wind_mph != null && (
                      <div className="flex items-center gap-2">
                        <Wind className="h-4 w-4 text-sky-300/80" aria-hidden="true" />
                        <span>Wind {Math.round(weatherCard.wind_mph)} mph</span>
                      </div>
                    )}
                    {weatherCard.precip_chance_pct != null && (
                      <div className="flex items-center gap-2">
                        <Droplets className="h-4 w-4 text-sky-300/80" aria-hidden="true" />
                        <span>Rain chance {Math.round(weatherCard.precip_chance_pct)}%</span>
                      </div>
                    )}
                  </div>
                </div>
              )}

              {/* Curated Calm Video Player Card */}
              {videoPayload && activeVideo && (
                <div className="space-y-4">
                  <div className="flex items-start justify-between gap-4">
                    <div>
                      <h2 className="font-display text-2xl font-semibold text-slate-50">
                        {activeVideo.title}
                      </h2>
                      <div className="text-sm text-slate-300/75">
                        {activeVideo.description || activeVideo.duration}
                      </div>
                      {mediaMuted ? (
                        <button
                          type="button"
                          onClick={() => setTalkOverMedia(true)}
                          className="mt-2 inline-flex items-center gap-1.5 rounded-full border border-amber-300/40 bg-amber-400/15 px-3 py-1 text-xs font-medium text-amber-100 transition-colors hover:bg-amber-400/25"
                        >
                          <MicOff className="h-3.5 w-3.5" aria-hidden="true" />
                          Mic muted while this plays — tap to talk
                        </button>
                      ) : (
                        <div className="mt-2 inline-flex items-center gap-1.5 rounded-full border border-emerald-300/30 bg-emerald-400/10 px-3 py-1 text-xs font-medium text-emerald-100">
                          <Mic className="h-3.5 w-3.5" aria-hidden="true" />
                          Mic live
                        </div>
                      )}
                    </div>
                    <button
                      type="button"
                      onClick={() => setDismissedSceneKey(sceneKey)}
                      aria-label="Close video player"
                      className="inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border border-white/10 bg-white/[0.04] text-slate-300 transition-colors hover:bg-white/[0.1] hover:text-white"
                    >
                      <X className="h-4 w-4" aria-hidden="true" />
                    </button>
                  </div>

                  {activeVideo.local_url ? (
                    <div className="aspect-video w-full overflow-hidden rounded-2xl border border-white/10 bg-slate-950">
                      <video
                        key={activeVideo.local_url}
                        src={activeVideo.local_url}
                        controls
                        autoPlay
                        playsInline
                        className="h-full w-full bg-slate-950"
                      />
                    </div>
                  ) : activeVideo.embed_url ? (
                    <div className="aspect-video w-full overflow-hidden rounded-2xl border border-white/10 bg-slate-950">
                      <iframe
                        src={activeVideo.embed_url}
                        title={activeVideo.title}
                        allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture"
                        allowFullScreen
                        className="h-full w-full"
                      />
                    </div>
                  ) : null}

                  {activeVideo.watch_url && !activeVideo.local_url && (
                    <a
                      href={activeVideo.watch_url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-1.5 text-xs font-medium text-sky-300 hover:text-sky-200"
                    >
                      Open in new window
                      <ExternalLink className="h-3 w-3" aria-hidden="true" />
                    </a>
                  )}

                  {videoPayload.items.length > 1 && (
                    <div className="grid grid-cols-1 gap-2 border-t border-white/10 pt-3 sm:grid-cols-2">
                      {videoPayload.items.map((item) => {
                        const selected = item.id === activeVideo.id;
                        return (
                          <button
                            key={item.id}
                            type="button"
                            onClick={() => setSelectedVideoId(item.id)}
                            className={`rounded-xl border px-3.5 py-2.5 text-left transition-colors ${
                              selected
                                ? 'border-sky-300/45 bg-sky-400/15 text-sky-100'
                                : 'border-white/10 bg-white/[0.03] text-slate-300 hover:bg-white/[0.08]'
                            }`}
                          >
                            <div className="text-sm font-medium leading-tight">{item.title}</div>
                            {(item.duration || item.creator || item.source) && (
                              <div className="mt-0.5 text-xs text-slate-400">
                                {[item.duration, item.creator || item.source].filter(Boolean).join(' · ')}
                              </div>
                            )}
                          </button>
                        );
                      })}
                    </div>
                  )}
                </div>
              )}

              {/* Image Gallery / Brave Image Search Card */}
              {imagesPayload && imagesPayload.items?.length > 0 && (
                <div className="space-y-4">
                  <div className="flex items-start justify-between gap-4">
                    <div className="space-y-1">
                      {imagesPayload.source && (
                        <div className="text-xs text-sky-200/75">{imagesPayload.source}</div>
                      )}
                      <h2 className="font-display text-[clamp(1.3rem,2.4vw,1.8rem)] font-semibold leading-snug text-slate-50">
                        {imagesPayload.query || 'Pictures'}
                      </h2>
                    </div>
                    <button
                      type="button"
                      onClick={() => setDismissedSceneKey(sceneKey)}
                      aria-label="Close photos"
                      className="inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border border-white/10 bg-white/[0.04] text-slate-300 transition-colors hover:bg-white/[0.1] hover:text-white"
                    >
                      <X className="h-4 w-4" aria-hidden="true" />
                    </button>
                  </div>

                  <div
                    className={`grid gap-3 ${
                      imagesPayload.items.length === 1 ? 'grid-cols-1' : 'grid-cols-2'
                    }`}
                  >
                    {imagesPayload.items.map((img) => (
                      <button
                        key={img.id}
                        type="button"
                        onClick={() => setLightboxImage(img)}
                        className="group overflow-hidden rounded-2xl border border-white/10 bg-slate-950/60 text-left transition-colors hover:border-sky-300/40 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-sky-300/80"
                      >
                        <div className={imagesPayload.items.length === 1 ? 'aspect-[4/3]' : 'aspect-square'}>
                          <img
                            src={img.image_url}
                            alt={img.title}
                            className="h-full w-full object-cover transition-transform duration-300 group-hover:scale-[1.03]"
                          />
                        </div>
                        {(img.title || img.caption || img.source) && (
                          <div className="space-y-0.5 px-3 py-2">
                            <div className="truncate text-sm font-medium text-slate-100">
                              {img.title}
                            </div>
                            {(img.caption || img.source) && (
                              <div className="truncate text-xs text-slate-400">
                                {img.caption || img.source}
                              </div>
                            )}
                          </div>
                        )}
                      </button>
                    ))}
                  </div>
                </div>
              )}

              {/* Web Page / Search Results Card */}
              {webCard && (
                <div className="space-y-4">
                  <div className="flex items-start justify-between gap-4">
                    <div className="space-y-1">
                      {webCard.source && (
                        <div className="text-xs text-sky-200/75">{webCard.source}</div>
                      )}
                      <h2 className="font-display text-[clamp(1.3rem,2.4vw,1.8rem)] font-semibold leading-snug text-slate-50">
                        {webCard.title}
                      </h2>
                    </div>
                    <button
                      type="button"
                      onClick={() => setDismissedSceneKey(sceneKey)}
                      aria-label="Close card"
                      className="inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border border-white/10 bg-white/[0.04] text-slate-300 transition-colors hover:bg-white/[0.1] hover:text-white"
                    >
                      <X className="h-4 w-4" aria-hidden="true" />
                    </button>
                  </div>

                  {webFrameUrl && (
                    <div className="space-y-2">
                      <div className="flex items-center justify-between gap-2">
                        <button
                          type="button"
                          onClick={() => setWebFrameUrl(null)}
                          className="inline-flex items-center gap-1.5 rounded-xl border border-white/15 bg-white/[0.06] px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-white/[0.12]"
                        >
                          <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
                          Back to results
                        </button>
                        <a
                          href={webFrameUrl}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex items-center gap-1 text-xs font-medium text-sky-300 hover:text-sky-200"
                        >
                          Open in new tab
                          <ExternalLink className="h-3 w-3" aria-hidden="true" />
                        </a>
                      </div>
                      <iframe
                        title={webFrameUrl}
                        src={webFrameUrl}
                        className="h-[34vh] w-full rounded-2xl border border-white/10 bg-white"
                        sandbox="allow-scripts allow-same-origin allow-popups allow-forms"
                        referrerPolicy="no-referrer"
                      />
                      <p className="text-[11px] text-slate-400">
                        Some sites refuse to be embedded — use “Open in new tab” for those.
                      </p>
                    </div>
                  )}

                  {webCard.summary && (
                    <p className="text-base leading-relaxed text-slate-200/90 sm:text-lg">
                      {webCard.summary}
                    </p>
                  )}

                  {webCard.body && (
                    <p className="text-sm leading-relaxed text-slate-300/85 sm:text-base">
                      {webCard.body}
                    </p>
                  )}

                  {webCard.results && webCard.results.length > 0 && (
                    <div className="divide-y divide-white/10 border-t border-white/10 pt-1">
                      {webCard.results.map((item) => (
                        <div key={item.title} className="py-3.5">
                          <div className="flex items-baseline justify-between gap-3">
                            <div className="text-base font-medium text-sky-100">{item.title}</div>
                            {item.source && (
                              <span className="shrink-0 text-xs text-slate-400">{item.source}</span>
                            )}
                          </div>
                          {item.snippet && (
                            <p className="mt-1 text-sm leading-relaxed text-slate-300/80">
                              {item.snippet}
                            </p>
                          )}
                          {item.url && (
                            <div className="mt-1.5 flex flex-wrap items-center gap-3">
                              <button
                                type="button"
                                onClick={() => setWebFrameUrl(item.url ?? null)}
                                className="inline-flex items-center gap-1 text-xs font-medium text-sky-300 hover:text-sky-200"
                              >
                                View here
                                <ExternalLink className="h-3 w-3" aria-hidden="true" />
                              </button>
                              <a
                                href={item.url}
                                target="_blank"
                                rel="noopener noreferrer"
                                className="inline-flex items-center gap-1 text-xs font-medium text-slate-400 hover:text-slate-200"
                              >
                                Open in new tab
                              </a>
                            </div>
                          )}
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}

              {/* Structured Visual Prompt (e.g., word recall / gentle prompt list) */}
              {hasVisualPrompt && live.visual_prompt && (
                <div className="space-y-3 border-t border-white/10 pt-4 first:border-t-0 first:pt-0">
                  <h2 className="font-display text-xl font-semibold text-slate-50 sm:text-2xl">
                    {live.visual_prompt.title}
                  </h2>
                  {live.visual_prompt.subtitle && (
                    <p className="text-sm text-slate-300/80 sm:text-base">
                      {live.visual_prompt.subtitle}
                    </p>
                  )}
                  {live.visual_prompt.items && live.visual_prompt.items.length > 0 && (
                    <div className="flex flex-wrap gap-x-8 gap-y-3 pt-1 text-2xl font-medium text-sky-100">
                      {live.visual_prompt.items.map((item) => (
                        <span key={item}>{item}</span>
                      ))}
                    </div>
                  )}
                </div>
              )}

              {/* Incoming / Active Caregiver Call */}
              {scene === 'incoming_call' && (
                <div className="space-y-5 text-center">
                  <h2 className="font-display text-2xl font-semibold text-slate-50">
                    Call from {payload.caller || 'Caregiver'}
                  </h2>
                  <div className="flex flex-wrap justify-center gap-3.5">
                    <button
                      type="button"
                      onClick={() => send({ type: 'call_answer' })}
                      className="inline-flex min-h-[56px] min-w-[148px] items-center justify-center gap-2 rounded-2xl border border-emerald-400/40 bg-emerald-500/20 px-7 py-3 text-base font-medium text-emerald-100 transition-colors hover:bg-emerald-500/30"
                    >
                      <Phone className="h-4 w-4" aria-hidden="true" />
                      Answer
                    </button>
                    <button
                      type="button"
                      onClick={() => send({ type: 'call_decline' })}
                      className="inline-flex min-h-[56px] min-w-[148px] items-center justify-center gap-2 rounded-2xl border border-rose-400/35 bg-rose-500/15 px-7 py-3 text-base font-medium text-rose-100 transition-colors hover:bg-rose-500/25"
                    >
                      <PhoneOff className="h-4 w-4" aria-hidden="true" />
                      Decline
                    </button>
                  </div>
                </div>
              )}

              {scene === 'in_call' && (
                <div className="space-y-5 text-center">
                  <h2 className="font-display text-2xl font-semibold text-slate-50">
                    Connected with {payload.caller || 'Caregiver'}
                  </h2>
                  <button
                    type="button"
                    onClick={() => send({ type: 'call_end' })}
                    className="inline-flex min-h-[54px] min-w-[160px] items-center justify-center gap-2 rounded-2xl border border-rose-400/35 bg-rose-500/15 px-7 py-3 text-base font-medium text-rose-100 transition-colors hover:bg-rose-500/25"
                  >
                    <PhoneOff className="h-4 w-4" aria-hidden="true" />
                    End Call
                  </button>
                </div>
              )}

              {/* Neutral Assessment Capture Box (Live User Transcript Only + Hard-coded Next/Done gate) */}
              {isAssessmentHold && (
                <div className="space-y-5">
                  {/* Progress bar: one bar, not a row of 11 step chips. */}
                  <div className="space-y-1.5" aria-label="Assessment progress">
                    <div className="flex items-center justify-between text-[11px] font-medium tracking-[0.06em] text-sky-200/70 uppercase">
                      <span>Progress</span>
                      <span className="tabular-nums">
                        {typeof payload.phase_index === 'number' && typeof payload.phase_total === 'number'
                          ? `Step ${payload.phase_index + 1} of ${payload.phase_total}`
                          : ''}
                      </span>
                    </div>
                    <div className="h-2.5 w-full overflow-hidden rounded-full bg-slate-700/50">
                      <div
                        className="h-full rounded-full bg-gradient-to-r from-sky-400 to-emerald-300 transition-[width] duration-500"
                        style={{
                          width: `${
                            typeof payload.phase_index === 'number' && typeof payload.phase_total === 'number' && payload.phase_total > 0
                              ? Math.max(6, Math.min(100, Math.round(((payload.phase_index + 1) / payload.phase_total) * 100)))
                              : 8
                          }%`,
                        }}
                      />
                    </div>
                  </div>
                  <div>
                    <div className="text-xs font-medium tracking-[0.06em] text-sky-200/75 uppercase">
                      {payload.phase_label || payload.label || 'Memory Check-In'}
                    </div>
                    <h2 className="mt-1 font-display text-2xl font-semibold text-slate-50">
                      {assessmentModelSpeaking
                        ? 'Listen to the instructions'
                        : assessmentAnswerReady
                          ? 'Take your time speaking'
                          : 'Ready when you are'}
                    </h2>
                    <p className="mt-1.5 text-sm leading-relaxed text-slate-300/85">
                      {payload.instruction ||
                        'Your words appear below as you speak. When you are ready to move on, tap Done.'}
                    </p>
                  </div>

                  <div
                    ref={assessmentScrollRef}
                    aria-live="polite"
                    className="no-scrollbar [scrollbar-width:none] [-ms-overflow-style:none] [&::-webkit-scrollbar]:hidden min-h-[132px] max-h-[240px] overflow-y-auto rounded-2xl border border-white/12 bg-slate-950/60 p-4"
                  >
                    <div className="mb-2 text-[11px] font-medium tracking-[0.06em] text-sky-200/60 uppercase">
                      Live Transcript (What we heard)
                    </div>
                    {assessmentUserTurns.length === 0 ? (
                      <p className="text-base text-slate-400">
                        Listening quietly… speak whenever you are ready.
                      </p>
                    ) : (
                      <div className="space-y-2">
                        {assessmentUserTurns.map((turn, idx) => (
                          <p
                            key={`${turn.timestamp}-${idx}`}
                            className="text-lg leading-relaxed text-sky-100"
                          >
                            {turn.text}
                          </p>
                        ))}
                      </div>
                    )}
                  </div>

                  <button
                    type="button"
                    disabled={assessmentButtonLocked}
                    onClick={() => {
                      if (assessmentAnswerReady) {
                        send({ type: 'assessment_continue' });
                        return;
                      }
                      // "Next": instructions are done, the speaker starts answering.
                      setAssessmentStage('answer');
                      send({ type: 'assessment_next' });
                    }}
                    className={`inline-flex min-h-[58px] w-full items-center justify-center rounded-2xl px-6 py-3.5 text-lg font-semibold transition-colors ${
                      assessmentButtonLocked
                        ? 'cursor-not-allowed bg-slate-700/60 text-slate-300/70'
                        : 'bg-sky-300 text-slate-950 hover:bg-sky-200 active:scale-[0.99]'
                    }`}
                  >
                    {assessmentButtonLocked
                      ? 'Listening to instructions…'
                      : assessmentAnswerReady
                        ? 'Done'
                        : 'Next'}
                  </button>
                  <p className="text-center text-xs text-slate-400">
                    {assessmentButtonLocked
                      ? 'The instructions are still being read — this unlocks when they finish.'
                      : assessmentAnswerReady
                        ? 'Press Done when you have said every word you remember.'
                        : 'Press Next when you are ready to answer.'}
                  </p>
                </div>
              )}

              {/* Helper Tier Interactive Checklist */}
              {checklistPayload && (
                <div className="space-y-4">
                  <div className="flex items-start justify-between gap-4">
                    <div>
                      <h2 className="font-display text-2xl font-semibold text-slate-50">
                        {checklistPayload.title}
                      </h2>
                      <div className="text-sm text-slate-300/75">
                        Tap each item when finished
                      </div>
                    </div>
                    <div className="flex items-center gap-2 shrink-0">
                      <button
                        type="button"
                        onClick={() => void onToggleChecklistItem?.(checklistPayload.id, undefined, true)}
                        aria-label="Reset checklist"
                        className="inline-flex h-10 w-10 items-center justify-center rounded-xl border border-white/10 bg-white/[0.04] text-slate-300 hover:bg-white/[0.1] hover:text-white"
                      >
                        <RotateCcw className="h-4 w-4" aria-hidden="true" />
                      </button>
                      <button
                        type="button"
                        onClick={() => setDismissedSceneKey(sceneKey)}
                        aria-label="Close checklist"
                        className="inline-flex h-10 w-10 items-center justify-center rounded-xl border border-white/10 bg-white/[0.04] text-slate-300 hover:bg-white/[0.1] hover:text-white"
                      >
                        <X className="h-4 w-4" aria-hidden="true" />
                      </button>
                    </div>
                  </div>

                  <div className="space-y-2.5">
                    {checklistPayload.items.map((item) => (
                      <button
                        key={item.id}
                        type="button"
                        onClick={() => void onToggleChecklistItem?.(checklistPayload.id, item.id, false)}
                        className={`flex min-h-[56px] w-full items-center gap-3.5 rounded-2xl border px-4 py-3 text-left transition-colors ${
                          item.checked
                            ? 'border-emerald-300/40 bg-emerald-500/15 text-emerald-100'
                            : 'border-white/12 bg-white/[0.04] text-slate-100 hover:bg-white/[0.09]'
                        }`}
                      >
                        <span
                          className={`flex h-7 w-7 shrink-0 items-center justify-center rounded-lg border ${
                            item.checked
                              ? 'border-emerald-300 bg-emerald-400 text-slate-950'
                              : 'border-white/25 bg-transparent'
                          }`}
                        >
                          {item.checked && <Check className="h-4 w-4" aria-hidden="true" />}
                        </span>
                        <span className={`text-lg font-medium ${item.checked ? 'line-through opacity-75' : ''}`}>
                          {item.label}
                        </span>
                      </button>
                    ))}
                  </div>
                </div>
              )}

              {/* Coach Tier Interactive Brain Games */}
              {brainGamePayload && (
                <CoachGamesPanel
                  initialGame={brainGamePayload.game ?? 'dual_n_back'}
                  onSaveScore={async (scorePayload) => {
                    if (onSaveGameScore) await onSaveGameScore(scorePayload);
                  }}
                  onClose={() => setDismissedSceneKey(sceneKey)}
                />
              )}
            </div>
          </section>
        </div>

        {/* Rolling Two-Sided Transcript (You on Left, Companion on Right, color-coded) */}
        <div
          aria-live="polite"
          className={`z-10 w-full max-w-4xl transition-all duration-700 stage-ease ${
            !isIdle && scene !== 'assessment_neutral' && visibleTurns.length > 0
              ? stageMode === 'split'
                ? 'mt-3 max-h-[18vh] translate-y-0 opacity-100 lg:mr-auto lg:ml-0 lg:w-[38%] lg:max-w-[38%] lg:max-h-[30vh]'
                : 'mt-1 max-h-[26vh] translate-y-0 opacity-100 sm:max-h-[28vh]'
              : 'pointer-events-none max-h-0 translate-y-6 overflow-hidden opacity-0'
          }`}
        >
          <div
            ref={scrollContainerRef}
            className="transcript-fade-mask no-scrollbar [scrollbar-width:none] [-ms-overflow-style:none] [&::-webkit-scrollbar]:hidden flex max-h-full flex-col gap-3 overflow-y-auto px-2 pt-8 pb-2 sm:px-4"
          >
            {visibleTurns.map((turn, idx) => {
              const isUser = turn.role === 'user';
              const prevRole = idx > 0 ? visibleTurns[idx - 1].role : null;
              const showLabel = prevRole !== turn.role;
              return (
                <div
                  key={turn.turn_id ?? `${turn.session_id}-${turn.role}-${idx}`}
                  className={`flex flex-col ${isUser ? 'items-start text-left' : 'items-end text-right'}`}
                >
                  {showLabel && (
                    <span
                      className={`mb-0.5 text-[11px] font-medium tracking-[0.04em] ${
                        isUser ? 'text-sky-200/55' : 'text-emerald-200/55'
                      }`}
                    >
                      {isUser ? 'You' : 'Companion'}
                    </span>
                  )}
                  <p
                    className={`max-w-[82%] text-[clamp(1rem,2.1vw,1.3rem)] leading-relaxed sm:max-w-[70%] ${
                      isUser ? 'text-[#e2efff]/92' : 'text-[#b8f3e3]/95'
                    }`}
                  >
                    {turn.text}
                    {turn.streaming && (
                      <span
                        aria-hidden="true"
                        className="ml-1.5 inline-block h-3.5 w-1.5 animate-pulse rounded-full bg-current opacity-75 align-middle"
                      />
                    )}
                  </p>
                </div>
              );
            })}
            <div ref={transcriptEndRef} />
          </div>
        </div>
      </main>

      {/* Quiet bottom controls slide up smoothly only when active */}
      <div
        className={`fixed right-0 bottom-0 left-0 z-30 flex items-center justify-center gap-3 px-4 pb-5 transition-all duration-500 stage-ease ${
          !hideControls
            ? 'translate-y-0 opacity-100'
            : 'pointer-events-none translate-y-6 opacity-0'
        }`}
      >
        {(careTier === 'coach' || careTier === 'caretaker') && scene !== 'brain_game' && onSimulateState && (
          <button
            type="button"
            onClick={() =>
              onSimulateState('listening', 'brain_game', '', { brain_game: { game: 'dual_n_back' } })
            }
            className="inline-flex min-h-[44px] items-center justify-center gap-2 rounded-2xl border border-sky-300/35 bg-sky-400/15 px-4 py-2 text-sm font-medium text-sky-100 backdrop-blur-md transition-colors hover:bg-sky-400/25 whitespace-nowrap shrink-0"
          >
            <Brain className="h-4 w-4" aria-hidden="true" />
            Brain Game
          </button>
        )}
        <button
          type="button"
          onClick={() => send({ type: 'pause_audio', paused: state !== 'paused' })}
          className="inline-flex min-h-[44px] min-w-[116px] items-center justify-center gap-2 rounded-2xl border border-white/10 bg-slate-900/55 px-5 py-2 text-sm font-medium text-slate-200 backdrop-blur-md transition-colors hover:border-white/25 hover:bg-slate-800/70 whitespace-nowrap shrink-0"
        >
          {state === 'paused' ? (
            <>
              <Play className="h-4 w-4 text-sky-300" aria-hidden="true" />
              Resume
            </>
          ) : (
            <>
              <Pause className="h-4 w-4 text-slate-300" aria-hidden="true" />
              Pause
            </>
          )}
        </button>
        <button
          type="button"
          onClick={() => send({ type: 'end_session' })}
          className="inline-flex min-h-[44px] min-w-[104px] items-center justify-center gap-2 rounded-2xl border border-white/10 bg-slate-900/55 px-5 py-2 text-sm font-medium text-slate-300 backdrop-blur-md transition-colors hover:border-rose-300/40 hover:text-rose-100 whitespace-nowrap shrink-0"
        >
          <Square className="h-3.5 w-3.5" aria-hidden="true" />
          End
        </button>
      </div>

      {/* Bundle stamp (tiny, bottom-left): proves which build the browser is running. */}
      <div className="pointer-events-none fixed bottom-1.5 left-3 z-20 text-[10px] tracking-wide text-slate-500/70">
        {bundleStale ? (
          <span className="text-amber-300/80">stale bundle — run `npm run build`</span>
        ) : (
          <span>{buildId ? `web ${buildId}` : ''}</span>
        )}
      </div>

      {/* Collapsible preview-only drawer (never shown on real kiosk) */}
      {previewMode && !kiosk && onSimulateState && (
        <div className="fixed right-4 bottom-4 z-40 flex flex-col items-end gap-2">
          {previewOpen && (
            <div
              className="flex w-[min(92vw,340px)] flex-col gap-3 rounded-2xl border border-white/12 bg-[#0d1726]/92 p-3.5 text-left backdrop-blur-xl"
              role="group"
              aria-label="Test preview controls"
            >
              <div className="text-[11px] text-slate-400">
                Preview controls (hidden on tablet kiosk)
              </div>

              <div className="flex flex-wrap gap-1.5">
                {PREVIEW_PRESETS.map((preset) => {
                  const active =
                    preset.scene === 'choices' ||
                    preset.scene === 'timer' ||
                    preset.scene === 'media' ||
                    preset.scene === 'weather' ||
                    preset.scene === 'video' ||
                    preset.scene === 'images' ||
                    preset.scene === 'search_results'
                      ? scene === preset.scene &&
                        (preset.scenePayload?.prompt ?? '') === (payload.prompt ?? '')
                      : scene === preset.scene && state === preset.state;
                  return (
                    <button
                      key={preset.label}
                      type="button"
                      onClick={() =>
                        onSimulateState(
                          preset.state,
                          preset.scene,
                          '',
                          preset.scenePayload
                        )
                      }
                      className={`rounded-lg border px-2.5 py-1 text-xs font-medium transition-colors whitespace-nowrap shrink-0 ${
                        active
                          ? 'border-sky-300/45 bg-sky-400/20 text-sky-100'
                          : 'border-transparent bg-white/[0.04] text-slate-300 hover:bg-white/[0.1] hover:text-white'
                      }`}
                    >
                      {preset.label}
                    </button>
                  );
                })}
              </div>

              <div className="flex flex-wrap items-center gap-1.5 border-t border-white/10 pt-2.5">
                <span className="mr-1 text-[11px] text-slate-500">Palette:</span>
                {COLOR_THEME_OPTIONS.map((t) => (
                  <button
                    key={t.id}
                    type="button"
                    onClick={() => setColorTheme(t.id)}
                    title={t.id === 'auto' ? 'Signature Ocean' : MASCOT_COLOR_THEMES[t.id].label}
                    className={`inline-flex items-center gap-1.5 rounded-lg border px-2 py-0.5 text-[11px] font-medium transition-colors ${
                      colorTheme === t.id
                        ? 'border-white/25 bg-white/12 text-white'
                        : 'border-transparent text-slate-400 hover:text-slate-200'
                    }`}
                  >
                    <span
                      className="h-2.5 w-2.5 rounded-full"
                      style={{ background: t.dot }}
                      aria-hidden="true"
                    />
                    {t.label}
                  </button>
                ))}
              </div>
            </div>
          )}

          <button
            type="button"
            onClick={() => setPreviewOpen((v) => !v)}
            className="inline-flex min-h-[38px] items-center gap-1.5 rounded-xl border border-white/10 bg-slate-900/55 px-3 py-1.5 text-[11px] font-medium text-slate-300/85 backdrop-blur-md transition-colors hover:border-white/25 hover:text-white"
          >
            <SlidersHorizontal className="h-3.5 w-3.5" aria-hidden="true" />
            {previewOpen ? 'Hide preview' : 'Preview'}
          </button>
        </div>
      )}
      {/* Fullscreen photo lightbox */}
      {lightboxImage && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label={lightboxImage.title}
          onClick={() => setLightboxImage(null)}
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/90 p-5 backdrop-blur-md"
        >
          <div
            onClick={(e) => e.stopPropagation()}
            className="relative flex max-h-[90vh] max-w-4xl flex-col items-center gap-3"
          >
            <button
              type="button"
              onClick={() => setLightboxImage(null)}
              aria-label="Close enlarged photo"
              className="absolute -top-2 -right-2 inline-flex h-10 w-10 items-center justify-center rounded-full border border-white/20 bg-slate-900/90 text-slate-100 hover:bg-slate-800"
            >
              <X className="h-5 w-5" aria-hidden="true" />
            </button>
            <img
              src={lightboxImage.full_url || lightboxImage.image_url}
              alt={lightboxImage.title}
              className="max-h-[76vh] w-auto max-w-full rounded-2xl border border-white/15 object-contain"
            />
            <div className="text-center">
              <div className="font-display text-xl font-semibold text-white">
                {lightboxImage.title}
              </div>
              {(lightboxImage.caption || lightboxImage.source) && (
                <div className="mt-0.5 text-sm text-slate-300">
                  {lightboxImage.caption || lightboxImage.source}
                </div>
              )}
              {lightboxImage.page_url && (
                <a
                  href={lightboxImage.page_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="mt-1.5 inline-flex items-center gap-1 text-xs font-medium text-sky-300 hover:text-sky-200"
                >
                  Open source page
                  <ExternalLink className="h-3 w-3" aria-hidden="true" />
                </a>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
