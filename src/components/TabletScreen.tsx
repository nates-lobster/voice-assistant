import { useEffect, useState } from 'react';
import type { LiveSnapshot, SessionState } from '../types';

interface TabletScreenProps {
  live: LiveSnapshot;
  kiosk: boolean;
  previewMode: boolean;
  onExit: () => void;
  onSimulateState?: (state: SessionState) => void;
}

const FRIENDLY_STATE: Record<SessionState, { title: string; subtitle: string; ringColor: string }> = {
  idle: {
    title: 'Ready whenever you are',
    subtitle: 'Say the wake phrase to begin a calm conversation.',
    ringColor: '#94a3b8',
  },
  connecting: {
    title: 'Getting ready…',
    subtitle: 'Connecting gently — one moment please.',
    ringColor: '#0f766e',
  },
  listening: {
    title: 'Listening',
    subtitle: 'Take your time — speak whenever you are comfortable.',
    ringColor: '#0f766e',
  },
  hearing: {
    title: 'I hear you',
    subtitle: 'Go right ahead.',
    ringColor: '#0d9488',
  },
  processing: {
    title: 'Thinking…',
    subtitle: 'Preparing a reply.',
    ringColor: '#0284c7',
  },
  responding: {
    title: 'Speaking',
    subtitle: 'Please listen comfortably.',
    ringColor: '#0f766e',
  },
  paused: {
    title: 'Paused',
    subtitle: 'Microphone is quiet until you resume.',
    ringColor: '#b45309',
  },
  ended: {
    title: 'Conversation ended',
    subtitle: 'Thank you for chatting. Ready again anytime.',
    ringColor: '#64748b',
  },
};

export function TabletScreen({
  live,
  kiosk,
  previewMode,
  onExit,
  onSimulateState,
}: TabletScreenProps) {
  const [now, setNow] = useState(() => new Date());

  useEffect(() => {
    const timer = window.setInterval(() => setNow(new Date()), 1000);
    return () => window.clearInterval(timer);
  }, []);

  const info = FRIENDLY_STATE[live.state] ?? FRIENDLY_STATE.idle;
  const shouldBreathe =
    live.state === 'listening' || live.state === 'hearing' || live.state === 'responding';
  const latestTurns = live.recent_turns.slice(-2);

  const timeStr = now.toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' });
  const dateStr = now.toLocaleDateString(undefined, {
    weekday: 'long',
    month: 'long',
    day: 'numeric',
  });

  return (
    <div className="flex min-h-screen flex-col justify-between bg-[#f8fafc] px-6 py-8 text-slate-900 sm:px-12 sm:py-10">
      {/* Calm top row: date & large clock + subtle exit link outside kiosk mode */}
      <header className="flex items-start justify-between gap-6">
        <div>
          <div className="font-mono text-4xl font-medium tracking-tight text-slate-900 tabular-nums sm:text-5xl">
            {timeStr}
          </div>
          <div className="mt-1 text-base text-slate-600 sm:text-lg">{dateStr}</div>
        </div>

        {!kiosk && (
          <button
            type="button"
            onClick={onExit}
            className="rounded-md border border-slate-300 bg-white px-4 py-2 text-xs font-medium text-slate-700 transition-colors hover:bg-slate-50 whitespace-nowrap shrink-0"
          >
            Back to Dashboard
          </button>
        )}
      </header>

      {/* Center focal anchor: calm ring + plain-language cue + optional activity prompt */}
      <main className="mx-auto my-8 flex w-full max-w-4xl flex-col items-center text-center">
        <div
          className={`flex h-36 w-36 items-center justify-center rounded-full border-2 bg-white transition-colors sm:h-44 sm:w-44 ${
            shouldBreathe ? 'animate-calm-breathe' : ''
          }`}
          style={{ borderColor: info.ringColor }}
          aria-hidden="true"
        >
          <svg viewBox="0 0 80 80" className="h-16 w-16 sm:h-20 sm:w-20">
            <circle cx="40" cy="40" r="26" fill="none" stroke={info.ringColor} strokeWidth="2.5" opacity="0.3" />
            <circle cx="40" cy="40" r="12" fill={info.ringColor} opacity="0.88" />
          </svg>
        </div>

        <h1 className="mt-8 text-3xl font-semibold tracking-tight text-slate-900 sm:text-5xl">
          {info.title}
        </h1>
        <p className="mt-3 max-w-xl text-lg text-slate-600 sm:text-xl">{info.subtitle}</p>

        {live.visual_prompt && (
          <div className="mt-8 w-full max-w-2xl rounded-lg border border-slate-200 bg-white px-8 py-6 text-left">
            <div className="text-xl font-semibold text-slate-900">{live.visual_prompt.title}</div>
            {live.visual_prompt.subtitle && (
              <p className="mt-1 text-base text-slate-600">{live.visual_prompt.subtitle}</p>
            )}
            {live.visual_prompt.items && live.visual_prompt.items.length > 0 && (
              <div className="mt-4 flex flex-wrap gap-6 text-2xl font-medium text-teal-800">
                {live.visual_prompt.items.map((item) => (
                  <span key={item}>{item}</span>
                ))}
              </div>
            )}
          </div>
        )}
      </main>

      {/* Bottom large-type live captions */}
      <footer className="mx-auto w-full max-w-4xl space-y-4">
        {latestTurns.length > 0 && (
          <div className="space-y-3 rounded-lg border border-slate-200 bg-white px-6 py-5 sm:px-8 sm:py-6">
            {latestTurns.map((turn, idx) => (
              <div key={`${turn.timestamp}-${idx}`} className="text-left">
                <div className="text-xs font-medium text-slate-500">
                  {turn.role === 'user' ? 'You' : 'Assistant'}
                </div>
                <p className="mt-0.5 text-xl leading-snug text-slate-900 sm:text-2xl">{turn.text}</p>
              </div>
            ))}
          </div>
        )}

        {previewMode && !kiosk && onSimulateState && (
          <div className="flex flex-wrap items-center justify-center gap-2 pt-2">
            {(['idle', 'listening', 'processing', 'responding', 'paused'] as SessionState[]).map((st) => (
              <button
                key={st}
                type="button"
                onClick={() => onSimulateState(st)}
                className={`rounded-md px-3 py-1.5 text-xs font-medium transition-colors whitespace-nowrap shrink-0 ${
                  live.state === st
                    ? 'bg-teal-700 text-white'
                    : 'border border-slate-300 bg-white text-slate-700 hover:bg-slate-50'
                }`}
              >
                {FRIENDLY_STATE[st].title.split(' ')[0]}
              </button>
            ))}
          </div>
        )}
      </footer>
    </div>
  );
}
