import { useEffect, useMemo, useRef, useState } from 'react';
import {
  ArrowLeft,
  ExternalLink,
  Pause,
  Phone,
  PhoneOff,
  Play,
  SlidersHorizontal,
  Square,
  X,
} from 'lucide-react';
import { JellyMascot } from './JellyMascot';
import {
  MASCOT_COLOR_THEMES,
  resolveMascotPalette,
  type MascotColorTheme,
} from '../lib/mascotRig';
import type {
  ChoiceOption,
  KioskScene,
  LiveSnapshot,
  ScenePayload,
  SessionState,
  TranscriptTurn,
} from '../types';

interface TabletScreenProps {
  live: LiveSnapshot;
  kiosk: boolean;
  previewMode: boolean;
  onExit: () => void;
  onAction?: (payload: { type: string; paused?: boolean; id?: string; label?: string }) => void;
  onSimulateState?: (
    state: SessionState,
    scene?: KioskScene,
    message?: string,
    scenePayload?: ScenePayload
  ) => void;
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
  onExit,
  onAction,
  onSimulateState,
}: TabletScreenProps) {
  const [now, setNow] = useState(() => new Date());
  const [viewportTick, setViewportTick] = useState(0);
  const [previewOpen, setPreviewOpen] = useState(false);
  const [colorTheme, setColorTheme] = useState<MascotColorTheme>('auto');
  const [selectedChoiceId, setSelectedChoiceId] = useState<string | null>(null);
  const [dismissedSceneKey, setDismissedSceneKey] = useState<string | null>(null);
  const [timerSecondsLeft, setTimerSecondsLeft] = useState<number | null>(null);
  const transcriptEndRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const timer = window.setInterval(() => setNow(new Date()), 15000);
    return () => window.clearInterval(timer);
  }, []);

  useEffect(() => {
    const onResize = () => setViewportTick((n) => n + 1);
    window.addEventListener('resize', onResize);
    return () => window.removeEventListener('resize', onResize);
  }, []);

  const state: SessionState = live.state ?? 'idle';
  const scene: string = live.scene || (state === 'idle' || state === 'ended' ? 'idle' : 'active');
  const payload = live.scene_payload ?? {};
  const isIdle = scene === 'idle' && (state === 'idle' || state === 'ended');

  const options: ChoiceOption[] = useMemo(
    () => (scene === 'choices' && Array.isArray(payload.options) ? payload.options : []),
    [scene, payload.options]
  );

  const timerPayload = scene === 'timer' ? payload.timer : undefined;
  const webCard =
    scene === 'web_card' || scene === 'search_results' ? payload.web_card : undefined;
  const hasVisualPrompt = Boolean(live.visual_prompt) && scene !== 'assessment_neutral';

  const sceneKey = `${scene}:${payload.prompt ?? ''}:${timerPayload?.label ?? ''}:${webCard?.title ?? ''}:${live.visual_prompt?.title ?? ''}`;

  const showSidePanel =
    !isIdle &&
    dismissedSceneKey !== sceneKey &&
    (options.length > 0 ||
      Boolean(timerPayload) ||
      Boolean(webCard) ||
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
  }, [sceneKey]);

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
    const id = window.setInterval(() => {
      setTimerSecondsLeft((prev) => {
        if (prev === null) return null;
        return prev > 0 ? prev - 1 : 0;
      });
    }, 1000);
    return () => window.clearInterval(id);
  }, [timerPayload]);

  // Smooth auto-scroll on rolling transcript updates
  const visibleTurns: TranscriptTurn[] = useMemo(
    () => live.recent_turns.filter((t) => t.role !== 'system' && t.text.trim()).slice(-18),
    [live.recent_turns]
  );

  useEffect(() => {
    if (isIdle) return;
    transcriptEndRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' });
  }, [visibleTurns.length, isIdle]);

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

  const send = (action: { type: string; paused?: boolean; id?: string; label?: string }) => {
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
    } else if (action.type === 'choice_selected') {
      onSimulateState('responding', 'active', '');
    }
  };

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
                ? 'max-h-[58vh] translate-x-0 scale-100 opacity-100 lg:max-h-[74vh]'
                : 'pointer-events-none max-h-0 translate-x-10 scale-95 overflow-hidden opacity-0 lg:w-0 lg:flex-none'
            }`}
          >
            <div className="mx-auto flex w-full max-w-2xl flex-col gap-5 overflow-y-auto rounded-3xl border border-white/10 bg-[#0d1829]/72 p-6 text-left backdrop-blur-xl sm:p-8">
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
                      {timerSecondsLeft === 0 ? 'Time is up' : 'Counting down gently'}
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => setDismissedSceneKey(sceneKey)}
                    className="inline-flex min-h-[44px] items-center gap-2 rounded-xl border border-white/14 bg-white/[0.05] px-5 py-2 text-sm font-medium text-slate-200 transition-colors hover:bg-white/[0.1]"
                  >
                    <X className="h-4 w-4" aria-hidden="true" />
                    Dismiss timer
                  </button>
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
                            <a
                              href={item.url}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="mt-1.5 inline-flex items-center gap-1 text-xs font-medium text-sky-300 hover:text-sky-200"
                            >
                              Open page
                              <ExternalLink className="h-3 w-3" aria-hidden="true" />
                            </a>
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
            </div>
          </section>
        </div>

        {/* Rolling Two-Sided Transcript (You on Left, Companion on Right, color-coded) */}
        <div
          aria-live="polite"
          className={`z-10 w-full max-w-4xl transition-all duration-700 stage-ease ${
            !isIdle && scene !== 'assessment_neutral' && visibleTurns.length > 0
              ? stageMode === 'split'
                ? 'mt-3 max-h-[18vh] translate-y-0 opacity-100'
                : 'mt-1 max-h-[26vh] translate-y-0 opacity-100 sm:max-h-[28vh]'
              : 'pointer-events-none max-h-0 translate-y-6 overflow-hidden opacity-0'
          }`}
        >
          <div className="transcript-fade-mask flex max-h-full flex-col gap-3 overflow-y-auto px-2 pt-8 pb-2 sm:px-4">
            {visibleTurns.map((turn, idx) => {
              const isUser = turn.role === 'user';
              const prevRole = idx > 0 ? visibleTurns[idx - 1].role : null;
              const showLabel = prevRole !== turn.role;
              return (
                <div
                  key={`${turn.timestamp}-${idx}`}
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
    </div>
  );
}
