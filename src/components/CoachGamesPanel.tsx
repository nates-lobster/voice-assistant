import { useEffect, useRef, useState } from 'react';
import { Award, Brain, Play, RotateCcw, X } from 'lucide-react';
import type { CoachGameScoreInput } from '../types';

interface CoachGamesPanelProps {
  initialGame?: 'number_span' | 'n_back';
  onSaveScore: (payload: CoachGameScoreInput) => Promise<void>;
  onClose?: () => void;
}

type GameMode = 'number_span' | 'n_back';
type GameStage = 'TITLE_MENU' | 'PLAYING' | 'ROUND_SUMMARY';

const NBACK_SYMBOLS = ['SUN', 'LEAF', 'STAR', 'WAVE', 'MOON', 'BIRD'];

function playGentleChime(freq: number, durationMs = 120) {
  if (typeof window === 'undefined') return;
  try {
    const AudioCtx = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
    if (!AudioCtx) return;
    const ctx = new AudioCtx();
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = 'sine';
    osc.frequency.value = freq;
    gain.gain.value = 0.06;
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start();
    window.setTimeout(() => {
      osc.stop();
      void ctx.close();
    }, durationMs);
  } catch {
    // AudioContext optional on restricted headless environments
  }
}

export function CoachGamesPanel({ initialGame = 'number_span', onSaveScore, onClose }: CoachGamesPanelProps) {
  const [gameMode, setGameMode] = useState<GameMode>(initialGame);
  const [stage, setStage] = useState<GameStage>('TITLE_MENU');

  // Number Span state
  const [reverseOrder, setReverseOrder] = useState(false);
  const [spanLength, setSpanLength] = useState(3);
  const [targetDigits, setTargetDigits] = useState<string[]>([]);
  const [displayIndex, setDisplayIndex] = useState<number>(-1);
  const [userDigits, setUserDigits] = useState<string>('');
  const [roundsPlayed, setRoundsPlayed] = useState(0);
  const [roundsCorrect, setRoundsCorrect] = useState(0);
  const [maxSpanAchieved, setMaxSpanAchieved] = useState(0);

  // N-Back state
  const [nValue, setNValue] = useState<1 | 2>(1);
  const [nbackStream, setNbackStream] = useState<string[]>([]);
  const [nbackStep, setNbackStep] = useState(0);
  const [nbackResponded, setNbackResponded] = useState(false);
  const [nbackHits, setNbackHits] = useState(0);
  const [nbackTargets, setNbackTargets] = useState(0);
  const [nbackFalseAlarms, setNbackFalseAlarms] = useState(0);

  const [savedNotice, setSavedNotice] = useState('');
  const timerRef = useRef<number | null>(null);

  useEffect(() => {
    setGameMode(initialGame);
  }, [initialGame]);

  useEffect(() => {
    return () => {
      if (timerRef.current !== null) window.clearInterval(timerRef.current);
    };
  }, []);

  function startNumberSpanRound(nextSpan: number) {
    if (timerRef.current !== null) window.clearInterval(timerRef.current);
    const digits = Array.from({ length: nextSpan }, () => String(Math.floor(Math.random() * 9) + 1));
    setTargetDigits(digits);
    setUserDigits('');
    setDisplayIndex(0);
    setStage('PLAYING');
    setSavedNotice('');

    let idx = 0;
    playGentleChime(440, 100);
    timerRef.current = window.setInterval(() => {
      idx += 1;
      if (idx >= digits.length) {
        if (timerRef.current !== null) window.clearInterval(timerRef.current);
        setDisplayIndex(-1);
      } else {
        setDisplayIndex(idx);
        playGentleChime(440 + idx * 30, 90);
      }
    }, 950);
  }

  async function submitNumberSpanAnswer() {
    const expected = reverseOrder ? [...targetDigits].reverse().join('') : targetDigits.join('');
    const correct = userDigits.trim() === expected;
    const nextPlayed = roundsPlayed + 1;
    const nextCorrect = roundsCorrect + (correct ? 1 : 0);
    const nextMax = correct ? Math.max(maxSpanAchieved, spanLength) : maxSpanAchieved;

    setRoundsPlayed(nextPlayed);
    setRoundsCorrect(nextCorrect);
    setMaxSpanAchieved(nextMax);
    playGentleChime(correct ? 660 : 320, 150);

    if (nextPlayed >= 3) {
      setStage('ROUND_SUMMARY');
      const accuracy = Math.round((nextCorrect / nextPlayed) * 100);
      await onSaveScore({
        game_type: 'number_span',
        summary_text: `${reverseOrder ? 'Backward' : 'Forward'} Number Span: max ${nextMax} digits (${nextCorrect}/${nextPlayed} rounds, ${accuracy}% accuracy).`,
        metrics: {
          score: nextMax,
          max_score: 7,
          max_span: nextMax,
          rounds_correct: nextCorrect,
          rounds_played: nextPlayed,
          accuracy_pct: accuracy,
          mode: reverseOrder ? 'backward' : 'forward',
        },
        rationale: { target_last: expected, response_last: userDigits },
      });
      setSavedNotice('Score saved to Assessments');
    } else {
      const nextLen = correct ? Math.min(7, spanLength + 1) : Math.max(3, spanLength);
      setSpanLength(nextLen);
      startNumberSpanRound(nextLen);
    }
  }

  function startNBackSession() {
    if (timerRef.current !== null) window.clearInterval(timerRef.current);
    const length = 12;
    const stream: string[] = [];
    let targets = 0;
    for (let i = 0; i < length; i += 1) {
      if (i >= nValue && Math.random() < 0.38) {
        stream.push(stream[i - nValue]);
        targets += 1;
      } else {
        const prev = i >= nValue ? stream[i - nValue] : '';
        const candidates = NBACK_SYMBOLS.filter((s) => s !== prev);
        stream.push(candidates[Math.floor(Math.random() * candidates.length)]);
      }
    }
    setNbackStream(stream);
    setNbackStep(0);
    setNbackResponded(false);
    setNbackHits(0);
    setNbackTargets(targets);
    setNbackFalseAlarms(0);
    setSavedNotice('');
    setStage('PLAYING');

    let step = 0;
    timerRef.current = window.setInterval(() => {
      step += 1;
      if (step >= length) {
        if (timerRef.current !== null) window.clearInterval(timerRef.current);
        setStage('ROUND_SUMMARY');
      } else {
        setNbackStep(step);
        setNbackResponded(false);
        playGentleChime(460, 75);
      }
    }, 2200);
  }

  function handleNBackMatchTap() {
    if (nbackResponded || nbackStep < nValue) return;
    setNbackResponded(true);
    const isMatch = nbackStream[nbackStep] === nbackStream[nbackStep - nValue];
    if (isMatch) {
      setNbackHits((h) => h + 1);
      playGentleChime(680, 110);
    } else {
      setNbackFalseAlarms((f) => f + 1);
      playGentleChime(300, 110);
    }
  }

  async function saveNBackSummary() {
    const denominator = Math.max(1, nbackTargets + nbackFalseAlarms);
    const accuracy = Math.max(0, Math.round((nbackHits / denominator) * 100));
    await onSaveScore({
      game_type: 'n_back',
      summary_text: `${nValue}-Back Focus Game: ${nbackHits}/${nbackTargets} matches, ${nbackFalseAlarms} false taps (${accuracy}%).`,
      metrics: {
        score: nbackHits,
        max_score: Math.max(1, nbackTargets),
        n_back_level: nValue,
        hits: nbackHits,
        targets: nbackTargets,
        false_alarms: nbackFalseAlarms,
        accuracy_pct: accuracy,
      },
      rationale: { stream: nbackStream },
    });
    setSavedNotice('Score saved to Assessments');
  }

  function resetToMenu() {
    if (timerRef.current !== null) window.clearInterval(timerRef.current);
    setRoundsPlayed(0);
    setRoundsCorrect(0);
    setMaxSpanAchieved(0);
    setSpanLength(3);
    setDisplayIndex(-1);
    setSavedNotice('');
    setStage('TITLE_MENU');
  }

  return (
    <div className="space-y-5 text-slate-100">
      <div className="flex items-start justify-between gap-4">
        <div className="flex items-center gap-3">
          <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-sky-400/15 ring-1 ring-sky-300/25">
            <Brain className="h-6 w-6 text-sky-200" aria-hidden="true" />
          </div>
          <div>
            <h2 className="font-display text-2xl font-semibold text-white">Coach Brain Games</h2>
            <p className="text-sm text-slate-300/80">Short unhurried focus exercises</p>
          </div>
        </div>
        {onClose && (
          <button
            type="button"
            onClick={onClose}
            aria-label="Close brain games"
            className="inline-flex h-10 w-10 items-center justify-center rounded-xl border border-white/10 bg-white/[0.04] text-slate-300 hover:bg-white/[0.1] hover:text-white"
          >
            <X className="h-4 w-4" />
          </button>
        )}
      </div>

      {/* Mode Switcher */}
      <div className="grid grid-cols-2 gap-2">
        <button
          type="button"
          onClick={() => {
            setGameMode('number_span');
            resetToMenu();
          }}
          className={`min-h-[48px] rounded-xl border px-4 py-2 text-sm font-medium transition-colors ${
            gameMode === 'number_span'
              ? 'border-sky-300/55 bg-sky-400/20 text-sky-100'
              : 'border-white/10 bg-white/[0.04] text-slate-300 hover:bg-white/[0.08]'
          }`}
        >
          Number Span
        </button>
        <button
          type="button"
          onClick={() => {
            setGameMode('n_back');
            resetToMenu();
          }}
          className={`min-h-[48px] rounded-xl border px-4 py-2 text-sm font-medium transition-colors ${
            gameMode === 'n_back'
              ? 'border-sky-300/55 bg-sky-400/20 text-sky-100'
              : 'border-white/10 bg-white/[0.04] text-slate-300 hover:bg-white/[0.08]'
          }`}
        >
          N-Back Focus
        </button>
      </div>

      {/* TITLE MENU */}
      {stage === 'TITLE_MENU' && gameMode === 'number_span' && (
        <div className="space-y-4 rounded-2xl border border-white/10 bg-white/[0.03] p-5">
          <p className="text-base leading-relaxed text-slate-200">
            Watch the digits appear one by one, then tap them back on the keypad.
          </p>
          <div className="grid grid-cols-2 gap-2">
            <button
              type="button"
              onClick={() => setReverseOrder(false)}
              className={`min-h-[44px] rounded-xl border px-3 py-2 text-sm font-medium ${
                !reverseOrder
                  ? 'border-sky-300/50 bg-sky-400/15 text-sky-100'
                  : 'border-white/10 text-slate-300'
              }`}
            >
              Forward Order
            </button>
            <button
              type="button"
              onClick={() => setReverseOrder(true)}
              className={`min-h-[44px] rounded-xl border px-3 py-2 text-sm font-medium ${
                reverseOrder
                  ? 'border-sky-300/50 bg-sky-400/15 text-sky-100'
                  : 'border-white/10 text-slate-300'
              }`}
            >
              Backward Order
            </button>
          </div>
          <button
            type="button"
            onClick={() => startNumberSpanRound(3)}
            className="inline-flex min-h-[54px] w-full items-center justify-center gap-2 rounded-2xl bg-sky-300 px-6 py-3 text-base font-semibold text-slate-950 hover:bg-sky-200"
          >
            <Play className="h-5 w-5 fill-current" />
            Start 3-Round Game
          </button>
        </div>
      )}

      {stage === 'TITLE_MENU' && gameMode === 'n_back' && (
        <div className="space-y-4 rounded-2xl border border-white/10 bg-white/[0.03] p-5">
          <p className="text-base leading-relaxed text-slate-200">
            Tap <strong className="text-white">Match</strong> whenever the word matches the one shown {nValue} step{nValue > 1 ? 's' : ''} earlier.
          </p>
          <div className="grid grid-cols-2 gap-2">
            {([1, 2] as const).map((level) => (
              <button
                key={level}
                type="button"
                onClick={() => setNValue(level)}
                className={`min-h-[44px] rounded-xl border px-3 py-2 text-sm font-medium ${
                  nValue === level
                    ? 'border-sky-300/50 bg-sky-400/15 text-sky-100'
                    : 'border-white/10 text-slate-300'
                }`}
              >
                {level}-Back
              </button>
            ))}
          </div>
          <button
            type="button"
            onClick={startNBackSession}
            className="inline-flex min-h-[54px] w-full items-center justify-center gap-2 rounded-2xl bg-sky-300 px-6 py-3 text-base font-semibold text-slate-950 hover:bg-sky-200"
          >
            <Play className="h-5 w-5 fill-current" />
            Start {nValue}-Back Session
          </button>
        </div>
      )}

      {/* PLAYING: NUMBER SPAN */}
      {stage === 'PLAYING' && gameMode === 'number_span' && (
        <div className="space-y-5">
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span>
              Round {roundsPlayed + 1} of 3 · {reverseOrder ? 'Reverse' : 'Forward'}
            </span>
            <span className="font-mono tabular-nums">{spanLength} digits</span>
          </div>

          {displayIndex >= 0 ? (
            <div className="flex h-44 items-center justify-center rounded-2xl border border-white/10 bg-slate-950/60">
              <span className="font-mono text-7xl font-bold tracking-wider text-sky-200 tabular-nums">
                {targetDigits[displayIndex]}
              </span>
            </div>
          ) : (
            <div className="space-y-4">
              <div className="flex min-h-[64px] items-center justify-center rounded-2xl border border-white/15 bg-slate-950/60 px-4 font-mono text-3xl tracking-[0.35em] text-white tabular-nums">
                {userDigits || 'Tap digits'}
              </div>

              <div className="grid grid-cols-3 gap-2">
                {['1', '2', '3', '4', '5', '6', '7', '8', '9', 'Clear', '0', 'Submit'].map((key) => (
                  <button
                    key={key}
                    type="button"
                    onClick={() => {
                      if (key === 'Clear') {
                        setUserDigits('');
                      } else if (key === 'Submit') {
                        void submitNumberSpanAnswer();
                      } else if (userDigits.length < 8) {
                        playGentleChime(520, 60);
                        setUserDigits((prev) => prev + key);
                      }
                    }}
                    disabled={key === 'Submit' && userDigits.length === 0}
                    className={`min-h-[54px] rounded-xl border text-lg font-semibold transition-colors ${
                      key === 'Submit'
                        ? 'border-sky-300/60 bg-sky-300 text-slate-950 hover:bg-sky-200 disabled:opacity-40'
                        : key === 'Clear'
                          ? 'border-white/12 bg-white/[0.04] text-sm text-slate-300 hover:bg-white/[0.1]'
                          : 'border-white/12 bg-white/[0.06] text-white hover:bg-white/[0.14]'
                    }`}
                  >
                    {key}
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>
      )}

      {/* PLAYING: N-BACK */}
      {stage === 'PLAYING' && gameMode === 'n_back' && (
        <div className="space-y-5 text-center">
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span>{nValue}-Back Focus</span>
            <span className="font-mono tabular-nums">
              Card {nbackStep + 1} / {nbackStream.length}
            </span>
          </div>

          <div className="flex h-44 items-center justify-center rounded-2xl border border-white/12 bg-slate-950/60">
            <span className="font-display text-5xl font-bold tracking-[0.14em] text-sky-100">
              {nbackStream[nbackStep]}
            </span>
          </div>

          <button
            type="button"
            disabled={nbackStep < nValue || nbackResponded}
            onClick={handleNBackMatchTap}
            className={`min-h-[60px] w-full rounded-2xl border text-lg font-semibold transition-colors ${
              nbackResponded
                ? 'border-emerald-300/50 bg-emerald-400/20 text-emerald-100'
                : 'border-sky-300/60 bg-sky-300 text-slate-950 hover:bg-sky-200 disabled:opacity-40'
            }`}
          >
            {nbackStep < nValue
              ? `Watch first ${nValue} card${nValue > 1 ? 's' : ''}…`
              : nbackResponded
                ? 'Match Recorded'
                : `Match (${nValue} step${nValue > 1 ? 's' : ''} back)`}
          </button>
        </div>
      )}

      {/* ROUND SUMMARY */}
      {stage === 'ROUND_SUMMARY' && (
        <div className="space-y-4 rounded-2xl border border-white/12 bg-white/[0.04] p-5 text-center">
          <Award className="mx-auto h-10 w-10 text-sky-300" aria-hidden="true" />
          <h3 className="font-display text-xl font-semibold text-white">Nice session!</h3>
          {gameMode === 'number_span' ? (
            <p className="text-sm text-slate-200">
              Best span: <strong className="font-mono text-white">{maxSpanAchieved} digits</strong> ({roundsCorrect}/{roundsPlayed} rounds accurate)
            </p>
          ) : (
            <div className="space-y-3">
              <p className="text-sm text-slate-200">
                Matches found: <strong className="font-mono text-white">{nbackHits}/{nbackTargets}</strong> · Extra taps: <strong className="font-mono text-white">{nbackFalseAlarms}</strong>
              </p>
              {!savedNotice && (
                <button
                  type="button"
                  onClick={() => void saveNBackSummary()}
                  className="inline-flex min-h-[44px] items-center justify-center rounded-xl bg-sky-300 px-5 py-2 text-sm font-semibold text-slate-950 hover:bg-sky-200"
                >
                  Save Result
                </button>
              )}
            </div>
          )}
          {savedNotice && <div className="text-xs font-medium text-emerald-300">{savedNotice}</div>}

          <button
            type="button"
            onClick={resetToMenu}
            className="inline-flex min-h-[48px] w-full items-center justify-center gap-2 rounded-xl border border-white/15 bg-white/[0.06] px-4 py-2 text-sm font-medium text-white hover:bg-white/[0.12]"
          >
            <RotateCcw className="h-4 w-4" aria-hidden="true" />
            Play Again
          </button>
        </div>
      )}
    </div>
  );
}
