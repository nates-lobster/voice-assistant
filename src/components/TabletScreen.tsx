import { useEffect, useState } from 'react';
import {
  ArrowLeft,
  Pause,
  Phone,
  PhoneOff,
  Play,
  SlidersHorizontal,
  Square,
} from 'lucide-react';
import { JellyMascot } from './JellyMascot';
import {
  ANIMATION_VARIANTS,
  MASCOT_COLOR_THEMES,
  resolveMascotPalette,
  type MascotColorTheme,
} from '../lib/mascotRig';
import type { ChoiceOption, KioskScene, LiveSnapshot, SessionState } from '../types';

interface TabletScreenProps {
  live: LiveSnapshot;
  kiosk: boolean;
  previewMode: boolean;
  onExit: () => void;
  onAction?: (payload: { type: string; paused?: boolean; id?: string; label?: string }) => void;
  onSimulateState?: (state: SessionState, scene?: KioskScene, message?: string) => void;
}

const STATUS_LABELS: Record<SessionState, string> = {
  idle: 'Sleeping',
  connecting: 'Waking up…',
  listening: 'Listening…',
  hearing: 'Hearing you…',
  processing: 'Hmm, thinking…',
  responding: 'Speaking…',
  paused: 'Paused',
  ended: 'See you soon',
};

const PREVIEW_STATES: Array<{ state: SessionState; label: string; scene?: KioskScene; message?: string }> = [
  { state: 'idle', label: 'Sleep', scene: 'idle', message: '' },
  { state: 'connecting', label: 'Wake', scene: 'active', message: 'Waking up…' },
  { state: 'listening', label: 'Listen', scene: 'active', message: '' },
  { state: 'hearing', label: 'Hear', scene: 'active', message: '' },
  { state: 'processing', label: 'Think', scene: 'active', message: 'Hmm, let me think…' },
  { state: 'responding', label: 'Talk', scene: 'active', message: '' },
  { state: 'paused', label: 'Pause', scene: 'active', message: '' },
  { state: 'ended', label: 'End', scene: 'active', message: '' },
  { state: 'listening', label: 'Choices', scene: 'choices', message: '' },
  { state: 'listening', label: 'Recall', scene: 'assessment_neutral', message: '' },
];

const PREVIEW_TOOL_CUES: Array<{ label: string; message: string }> = [
  { label: 'Web search', message: 'Let me look that up for you…' },
  { label: 'Weather', message: 'Let me check the weather for you…' },
  { label: 'Notes', message: 'Let me check my notes…' },
  { label: 'Hmm', message: 'Uhh, one moment…' },
];

const COLOR_THEME_OPTIONS: Array<{ id: MascotColorTheme; label: string; dot: string }> = [
  { id: 'auto', label: 'Auto', dot: 'linear-gradient(135deg, #34d399, #60a5fa, #fbbf24)' },
  { id: 'ocean', label: 'Ocean', dot: 'rgb(59, 130, 246)' },
  { id: 'sage', label: 'Sage', dot: 'rgb(16, 185, 129)' },
  { id: 'amber', label: 'Amber', dot: 'rgb(245, 158, 11)' },
  { id: 'lavender', label: 'Lavender', dot: 'rgb(139, 92, 246)' },
  { id: 'coral', label: 'Coral', dot: 'rgb(244, 114, 102)' },
  { id: 'slate', label: 'Slate', dot: 'rgb(100, 116, 139)' },
];

function computeMascotSize(): number {
  if (typeof window === 'undefined') return 300;
  const vw = window.innerWidth;
  const vh = window.innerHeight;
  if (vw < 640) {
    return Math.round(Math.max(240, Math.min(vw * 0.8, vh * 0.48, 344)));
  }
  return Math.round(Math.max(276, Math.min(vw * 0.4, vh * 0.46, 360)));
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
  const [mascotSize, setMascotSize] = useState<number>(computeMascotSize);
  const [previewOpen, setPreviewOpen] = useState(false);
  const [colorTheme, setColorTheme] = useState<MascotColorTheme>('auto');
  const [variantOverride, setVariantOverride] = useState<number | undefined>(undefined);

  useEffect(() => {
    const timer = window.setInterval(() => setNow(new Date()), 15000);
    return () => window.clearInterval(timer);
  }, []);

  useEffect(() => {
    const onResize = () => setMascotSize(computeMascotSize());
    window.addEventListener('resize', onResize);
    return () => window.removeEventListener('resize', onResize);
  }, []);

  const state: SessionState = live.state ?? 'idle';
  const scene: string = live.scene || (state === 'idle' || state === 'ended' ? 'idle' : 'active');
  const payload = live.scene_payload ?? {};
  const isIdle = scene === 'idle' && (state === 'idle' || state === 'ended');

  const activePalette = resolveMascotPalette(state, colorTheme);
  const currentVariants = ANIMATION_VARIANTS[state] ?? ANIMATION_VARIANTS.idle;

  const timeStr = now.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
  const dateStr = now.toLocaleDateString([], {
    weekday: 'long',
    month: 'long',
    day: 'numeric',
  });

  const lastTurn = live.recent_turns.length ? live.recent_turns[live.recent_turns.length - 1] : null;
  const options: ChoiceOption[] =
    scene === 'choices' && Array.isArray(payload.options) ? payload.options : [];

  const hideControls =
    isIdle ||
    scene === 'assessment_neutral' ||
    scene === 'incoming_call' ||
    scene === 'in_call';

  const statusText = (() => {
    if (scene === 'assessment_neutral') {
      return payload.label || 'Listening — take your time';
    }
    if (scene === 'incoming_call') {
      return `Incoming call from ${payload.caller || 'Caregiver'}`;
    }
    if (scene === 'in_call') {
      return `In call with ${payload.caller || 'Caregiver'}`;
    }
    if (scene === 'choices' && payload.prompt) {
      return payload.prompt;
    }
    return live.message || STATUS_LABELS[state] || 'Ready';
  })();

  const send = (action: { type: string; paused?: boolean; id?: string; label?: string }) => {
    if (onAction) {
      onAction(action);
      return;
    }
    if (!previewMode || !onSimulateState) return;
    if (action.type === 'start_session') {
      onSimulateState('listening', 'active', '');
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
      setVariantOverride(undefined);
      send({ type: 'start_session' });
    } else if (state === 'paused') {
      send({ type: 'pause_audio', paused: false });
    }
  };

  const glassBtnBase =
    'inline-flex items-center justify-center gap-2 rounded-2xl border border-white/12 bg-slate-800/65 text-slate-100 backdrop-blur-md shadow-[0_8px_28px_rgba(2,6,23,0.32)] transition-all duration-150 hover:border-white/25 hover:bg-slate-700/75 active:scale-[0.96] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-sky-300/80 whitespace-nowrap shrink-0';

  return (
    <div
      className="relative flex min-h-screen w-full flex-col items-center justify-between overflow-x-hidden bg-[#0b1120] px-4 py-5 text-[#f8fafc] transition-[background-image] duration-700 sm:px-8 sm:py-8"
      style={{
        backgroundImage: `radial-gradient(circle at 50% 48%, ${activePalette.ambientGlow}, transparent 58%)`,
      }}
    >
      {/* Top quiet chrome bar */}
      <div className="z-10 flex w-full max-w-5xl items-center justify-end gap-3">
        {!kiosk && (
          <button
            type="button"
            onClick={onExit}
            className="inline-flex items-center gap-1.5 rounded-xl border border-white/10 bg-slate-900/60 px-3.5 py-2 text-xs font-medium text-slate-300 backdrop-blur-md transition-colors hover:border-white/25 hover:text-slate-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-sky-300/80 whitespace-nowrap shrink-0"
          >
            <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
            Dashboard
          </button>
        )}
      </div>

      {/* Single persistent stage so the mascot NEVER unmounts/cuts between states */}
      <main className="my-auto flex w-full max-w-3xl flex-col items-center justify-center text-center">
        {isIdle && (
          <div className="mb-2 flex flex-col items-center sm:mb-4">
            <div className="font-display text-[clamp(2.75rem,11vw,6.25rem)] font-semibold leading-none tracking-[0.015em] text-slate-50/95 tabular-nums">
              {timeStr}
            </div>
            <div className="mt-1.5 text-[clamp(1rem,3vw,1.5rem)] font-normal text-slate-400">
              {dateStr}
            </div>
            {payload.weather && (
              <div className="mt-1.5 text-sm text-slate-400/90 sm:text-base">{payload.weather}</div>
            )}
          </div>
        )}

        <div className="flex items-center justify-center">
          <JellyMascot
            state={state}
            scene={scene}
            size={mascotSize}
            colorTheme={colorTheme}
            variantIndex={variantOverride}
            interactive
            ariaLabel={
              isIdle
                ? 'Tap to Talk'
                : state === 'paused'
                  ? 'Tap mascot to resume'
                  : `Companion mascot, ${state}`
            }
            onTap={handleMascotTap}
          />
        </div>

        {isIdle ? (
          <button
            type="button"
            onClick={handleMascotTap}
            className="mt-1 text-sm font-medium tracking-[0.08em] text-slate-400/85 uppercase transition-colors hover:text-slate-200 focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-sky-300/70"
          >
            Tap to talk
          </button>
        ) : (
          <>
            <h1 className="mt-1 px-2 text-[clamp(1.25rem,3.4vw,2rem)] font-medium tracking-tight text-slate-50/95 sm:mt-2">
              {statusText}
            </h1>

            {lastTurn && scene !== 'assessment_neutral' && state !== 'processing' && (
              <div className="mt-4 w-full max-w-xl rounded-2xl border border-white/10 bg-slate-900/60 px-5 py-3.5 text-[clamp(1.02rem,2.4vw,1.35rem)] leading-relaxed text-slate-200 backdrop-blur-md sm:mt-5 sm:px-6 sm:py-4">
                {lastTurn.text}
              </div>
            )}

            {live.visual_prompt && scene !== 'assessment_neutral' && (
              <div className="mt-4 w-full max-w-xl rounded-2xl border border-white/10 bg-slate-900/65 px-5 py-4 text-left backdrop-blur-md sm:px-6">
                <div className="text-base font-semibold text-slate-100 sm:text-lg">
                  {live.visual_prompt.title}
                </div>
                {live.visual_prompt.subtitle && (
                  <p className="mt-1 text-sm text-slate-400">{live.visual_prompt.subtitle}</p>
                )}
                {live.visual_prompt.items && live.visual_prompt.items.length > 0 && (
                  <div className="mt-3 flex flex-wrap gap-4 text-lg font-medium text-sky-200 sm:text-xl">
                    {live.visual_prompt.items.map((item) => (
                      <span key={item}>{item}</span>
                    ))}
                  </div>
                )}
              </div>
            )}

            {options.length > 0 && (
              <div className="mt-5 flex w-full max-w-2xl flex-wrap justify-center gap-3 sm:mt-6 sm:gap-4">
                {options.map((opt) => (
                  <button
                    key={opt.id}
                    type="button"
                    onClick={() => send({ type: 'choice_selected', id: opt.id, label: opt.label })}
                    className={`${glassBtnBase} min-h-[58px] min-w-[148px] flex-1 max-w-[260px] px-7 py-3.5 text-lg font-medium hover:border-emerald-300/45 hover:bg-slate-700/80 sm:min-h-[64px] sm:text-xl`}
                  >
                    {opt.label || opt.id}
                  </button>
                ))}
              </div>
            )}

            {scene === 'incoming_call' && (
              <div className="mt-6 flex flex-wrap justify-center gap-3.5">
                <button
                  type="button"
                  onClick={() => send({ type: 'call_answer' })}
                  className="inline-flex min-h-[56px] min-w-[148px] items-center justify-center gap-2 rounded-2xl border border-emerald-400/40 bg-emerald-500/20 px-7 py-3 text-base font-medium text-emerald-100 backdrop-blur-md transition-all hover:bg-emerald-500/30 active:scale-[0.96]"
                >
                  <Phone className="h-4 w-4" aria-hidden="true" />
                  Answer
                </button>
                <button
                  type="button"
                  onClick={() => send({ type: 'call_decline' })}
                  className="inline-flex min-h-[56px] min-w-[148px] items-center justify-center gap-2 rounded-2xl border border-rose-400/35 bg-rose-500/15 px-7 py-3 text-base font-medium text-rose-100 backdrop-blur-md transition-all hover:bg-rose-500/25 active:scale-[0.96]"
                >
                  <PhoneOff className="h-4 w-4" aria-hidden="true" />
                  Decline
                </button>
              </div>
            )}

            {scene === 'in_call' && (
              <div className="mt-6 flex justify-center">
                <button
                  type="button"
                  onClick={() => send({ type: 'call_end' })}
                  className="inline-flex min-h-[54px] min-w-[160px] items-center justify-center gap-2 rounded-2xl border border-rose-400/35 bg-rose-500/15 px-7 py-3 text-base font-medium text-rose-100 backdrop-blur-md transition-all hover:bg-rose-500/25 active:scale-[0.96]"
                >
                  <PhoneOff className="h-4 w-4" aria-hidden="true" />
                  End Call
                </button>
              </div>
            )}

            {!hideControls && (
              <div className="mt-6 flex flex-wrap justify-center gap-3 sm:mt-7">
                <button
                  type="button"
                  onClick={() => send({ type: 'pause_audio', paused: state !== 'paused' })}
                  className={`${glassBtnBase} min-h-[48px] min-w-[126px] px-5 py-2.5 text-sm font-medium sm:text-base`}
                >
                  {state === 'paused' ? (
                    <>
                      <Play className="h-4 w-4 text-emerald-300" aria-hidden="true" />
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
                  className={`${glassBtnBase} min-h-[48px] min-w-[120px] px-5 py-2.5 text-sm font-medium text-slate-200 hover:border-rose-300/40 hover:text-rose-100 sm:text-base`}
                >
                  <Square className="h-3.5 w-3.5 text-slate-400" aria-hidden="true" />
                  End
                </button>
              </div>
            )}
          </>
        )}
      </main>

      {/* Bottom notice + collapsible preview-only testing bar */}
      <div className="z-10 mt-3 flex w-full max-w-3xl flex-col items-center gap-2.5">
        {live.notice && <div className="text-xs text-slate-400 sm:text-sm">{live.notice}</div>}

        {previewMode && !kiosk && onSimulateState && (
          <div className="flex w-full flex-col items-center">
            <button
              type="button"
              onClick={() => setPreviewOpen((v) => !v)}
              className="inline-flex items-center gap-1.5 rounded-xl border border-white/8 bg-slate-900/50 px-3 py-1.5 text-[11px] font-medium text-slate-400 transition-colors hover:border-white/20 hover:text-slate-200"
            >
              <SlidersHorizontal className="h-3 w-3" aria-hidden="true" />
              {previewOpen ? 'Hide test controls' : 'Test preview'}
            </button>

            {previewOpen && (
              <div
                className="mt-2 flex w-full flex-col items-center gap-2.5 rounded-2xl border border-white/10 bg-slate-900/85 p-3 backdrop-blur-md"
                role="group"
                aria-label="Test preview controls"
              >
                <div className="text-[11px] text-slate-500">
                  Preview-only controls (hidden on the real tablet)
                </div>

                {/* State transitions */}
                <div className="flex flex-wrap items-center justify-center gap-1.5">
                  {PREVIEW_STATES.map((item) => {
                    const isActive =
                      item.scene === 'choices' || item.scene === 'assessment_neutral'
                        ? scene === item.scene
                        : scene === (item.scene ?? 'active') && state === item.state;
                    return (
                      <button
                        key={item.label}
                        type="button"
                        onClick={() => {
                          setVariantOverride(undefined);
                          onSimulateState(item.state, item.scene, item.message);
                        }}
                        className={`rounded-lg px-2.5 py-1 text-xs font-medium transition-colors whitespace-nowrap shrink-0 ${
                          isActive
                            ? 'bg-sky-400/20 text-sky-100 border border-sky-300/40'
                            : 'text-slate-400 hover:text-slate-100 border border-transparent hover:bg-white/5'
                        }`}
                      >
                        {item.label}
                      </button>
                    );
                  })}
                </div>

                {/* Animation variants for current state */}
                <div className="flex flex-wrap items-center justify-center gap-1.5 border-t border-white/8 pt-2">
                  <span className="mr-1 text-[11px] text-slate-500">Variant:</span>
                  <button
                    type="button"
                    onClick={() => setVariantOverride(undefined)}
                    className={`rounded-lg px-2 py-0.5 text-[11px] font-medium transition-colors ${
                      variantOverride === undefined
                        ? 'bg-white/12 text-slate-100 border border-white/20'
                        : 'text-slate-400 hover:text-slate-200 border border-transparent'
                    }`}
                  >
                    Auto-cycle
                  </button>
                  {currentVariants.map((v, idx) => (
                    <button
                      key={v.id}
                      type="button"
                      onClick={() => setVariantOverride(idx)}
                      className={`rounded-lg px-2 py-0.5 text-[11px] font-medium transition-colors ${
                        variantOverride === idx
                          ? 'bg-white/12 text-slate-100 border border-white/20'
                          : 'text-slate-400 hover:text-slate-200 border border-transparent'
                      }`}
                    >
                      {v.label}
                    </button>
                  ))}
                </div>

                {/* Decoupled color layer picker */}
                <div className="flex flex-wrap items-center justify-center gap-2 border-t border-white/8 pt-2">
                  <span className="text-[11px] text-slate-500">Color:</span>
                  {COLOR_THEME_OPTIONS.map((t) => (
                    <button
                      key={t.id}
                      type="button"
                      onClick={() => setColorTheme(t.id)}
                      title={t.id === 'auto' ? 'Auto (matches state)' : MASCOT_COLOR_THEMES[t.id].label}
                      className={`inline-flex items-center gap-1.5 rounded-lg px-2 py-0.5 text-[11px] font-medium transition-colors ${
                        colorTheme === t.id
                          ? 'bg-white/12 text-slate-100 border border-white/25'
                          : 'text-slate-400 hover:text-slate-200 border border-transparent'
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

                {/* Tool cues */}
                <div className="flex flex-wrap items-center justify-center gap-1.5 border-t border-white/8 pt-2">
                  <span className="mr-1 text-[11px] text-slate-500">Tool cues:</span>
                  {PREVIEW_TOOL_CUES.map((cue) => (
                    <button
                      key={cue.label}
                      type="button"
                      onClick={() => {
                        setVariantOverride(undefined);
                        onSimulateState('processing', 'active', cue.message);
                      }}
                      className="rounded-lg border border-amber-300/20 bg-amber-400/10 px-2.5 py-1 text-xs font-medium text-amber-100/90 transition-colors hover:bg-amber-400/20 whitespace-nowrap shrink-0"
                    >
                      {cue.label}
                    </button>
                  ))}
                </div>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
