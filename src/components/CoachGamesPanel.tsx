import { useCallback, useEffect, useRef, useState } from 'react';
import { Award, Brain, Play, RotateCcw, Volume2, X } from 'lucide-react';
import type { CoachGameScoreInput, CognitiveGameId } from '../types';

interface CoachGamesPanelProps {
  initialGame?: CognitiveGameId;
  variant?: 'dark' | 'light';
  onSaveScore: (payload: CoachGameScoreInput) => Promise<void>;
  onClose?: () => void;
}

type GameStage = 'TITLE_MENU' | 'PLAYING' | 'ROUND_SUMMARY';

const NBACK_SYMBOLS = ['SUN', 'LEAF', 'STAR', 'WAVE', 'MOON', 'BIRD'];
const DUAL_LETTERS = ['C', 'H', 'K', 'L', 'Q', 'R', 'S', 'T'];

interface StroopColor {
  id: string;
  label: string;
  hex: string;
}

const STROOP_COLORS: StroopColor[] = [
  { id: 'red', label: 'RED', hex: '#dc2626' },
  { id: 'blue', label: 'BLUE', hex: '#2563eb' },
  { id: 'green', label: 'GREEN', hex: '#059669' },
  { id: 'amber', label: 'AMBER', hex: '#d97706' },
];

interface DualStep {
  pos: number; // 0..8
  letter: string;
}

interface StroopTrial {
  word: string;
  ink: StroopColor;
  congruent: boolean;
}

interface TrailNode {
  index: number;
  label: string;
  xPct: number;
  yPct: number;
}

const GAME_TABS: Array<{ id: CognitiveGameId; label: string; tag: string }> = [
  { id: 'dual_n_back', label: 'Dual N-Back', tag: 'Working memory' },
  { id: 'n_back', label: 'N-Back', tag: '1 / 2 / 3-Back' },
  { id: 'number_span', label: 'Number Span', tag: 'Digit span' },
  { id: 'stroop', label: 'Stroop', tag: 'Interference' },
  { id: 'trail_making', label: 'Trail-Making', tag: 'Set shifting' },
  { id: 'go_no_go', label: 'Go / No-Go', tag: 'Impulse & RT' },
];

function playGentleChime(freq: number, durationMs = 110) {
  if (typeof window === 'undefined') return;
  try {
    const AudioCtx =
      window.AudioContext ||
      (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
    if (!AudioCtx) return;
    const ctx = new AudioCtx();
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = 'sine';
    osc.frequency.value = freq;
    gain.gain.value = 0.055;
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start();
    window.setTimeout(() => {
      osc.stop();
      void ctx.close();
    }, durationMs);
  } catch {
    // Optional in restricted environments
  }
}

function speakLetter(letter: string, enabled: boolean) {
  if (!enabled || typeof window === 'undefined' || !('speechSynthesis' in window)) return;
  try {
    window.speechSynthesis.cancel();
    const utt = new SpeechSynthesisUtterance(letter);
    utt.rate = 1.05;
    utt.volume = 0.7;
    window.speechSynthesis.speak(utt);
  } catch {
    // Optional fallback: visual letter always appears
  }
}

function generateTrailNodes(part: 'A' | 'B'): TrailNode[] {
  const labels =
    part === 'A'
      ? Array.from({ length: 16 }, (_, i) => String(i + 1))
      : ['1', 'A', '2', 'B', '3', 'C', '4', 'D', '5', 'E', '6', 'F', '7', 'G', '8', 'H'];

  // Place nodes on a jittered 4x4 grid so targets never overlap and remain >= 44px clickable
  const slots: Array<{ col: number; row: number }> = [];
  for (let r = 0; r < 4; r += 1) {
    for (let c = 0; c < 4; c += 1) {
      slots.push({ col: c, row: r });
    }
  }
  for (let i = slots.length - 1; i > 0; i -= 1) {
    const j = Math.floor(Math.random() * (i + 1));
    [slots[i], slots[j]] = [slots[j], slots[i]];
  }
  return labels.map((label, idx) => {
    const slot = slots[idx];
    const jitterX = (Math.random() - 0.5) * 8;
    const jitterY = (Math.random() - 0.5) * 8;
    return {
      index: idx,
      label,
      xPct: Math.min(88, Math.max(12, 14 + slot.col * 24 + jitterX)),
      yPct: Math.min(86, Math.max(14, 15 + slot.row * 23 + jitterY)),
    };
  });
}

export function CoachGamesPanel({
  initialGame = 'dual_n_back',
  variant = 'dark',
  onSaveScore,
  onClose,
}: CoachGamesPanelProps) {
  const isLight = variant === 'light';
  const [gameMode, setGameMode] = useState<CognitiveGameId>(initialGame);
  const [stage, setStage] = useState<GameStage>('TITLE_MENU');

  // Dual N-Back state
  const [dualN, setDualN] = useState<1 | 2 | 3>(2);
  const [dualAudioOn, setDualAudioOn] = useState(true);
  const [dualStream, setDualStream] = useState<DualStep[]>([]);
  const [dualStep, setDualStep] = useState(0);
  const [dualPosTapped, setDualPosTapped] = useState(false);
  const [dualLetTapped, setDualLetTapped] = useState(false);
  const [dualPosHits, setDualPosHits] = useState(0);
  const [dualLetHits, setDualLetHits] = useState(0);
  const [dualPosTargets, setDualPosTargets] = useState(0);
  const [dualLetTargets, setDualLetTargets] = useState(0);
  const [dualFalseAlarms, setDualFalseAlarms] = useState(0);

  // Single N-Back state
  const [nValue, setNValue] = useState<1 | 2 | 3>(2);
  const [nbackStream, setNbackStream] = useState<string[]>([]);
  const [nbackStep, setNbackStep] = useState(0);
  const [nbackResponded, setNbackResponded] = useState(false);
  const [nbackHits, setNbackHits] = useState(0);
  const [nbackTargets, setNbackTargets] = useState(0);
  const [nbackFalseAlarms, setNbackFalseAlarms] = useState(0);

  // Number Span state
  const [reverseOrder, setReverseOrder] = useState(false);
  const [spanLength, setSpanLength] = useState(4);
  const [targetDigits, setTargetDigits] = useState<string[]>([]);
  const [displayIndex, setDisplayIndex] = useState<number>(-1);
  const [userDigits, setUserDigits] = useState<string>('');
  const [roundsPlayed, setRoundsPlayed] = useState(0);
  const [roundsCorrect, setRoundsCorrect] = useState(0);
  const [maxSpanAchieved, setMaxSpanAchieved] = useState(0);

  // Stroop state
  const [stroopTrials, setStroopTrials] = useState<StroopTrial[]>([]);
  const [stroopIdx, setStroopIdx] = useState(0);
  const [stroopStartMs, setStroopStartMs] = useState(0);
  const [stroopResults, setStroopResults] = useState<
    Array<{ congruent: boolean; correct: boolean; rtMs: number }>
  >([]);

  // Trail-Making state
  const [trailPart, setTrailPart] = useState<'A' | 'B'>('B');
  const [trailNodes, setTrailNodes] = useState<TrailNode[]>([]);
  const [trailNextIdx, setTrailNextIdx] = useState(0);
  const [trailErrors, setTrailErrors] = useState(0);
  const [trailStartMs, setTrailStartMs] = useState(0);
  const [trailElapsedS, setTrailElapsedS] = useState(0);

  // Go / No-Go state
  const [gngSequence, setGngSequence] = useState<Array<'go' | 'nogo'>>([]);
  const [gngStep, setGngStep] = useState(-1);
  const [gngCueAtMs, setGngCueAtMs] = useState(0);
  const [gngTappedThisTrial, setGngTappedThisTrial] = useState(false);
  const [gngGoHits, setGngGoHits] = useState(0);
  const [gngGoTotal, setGngGoTotal] = useState(0);
  const [gngFalsePresses, setGngFalsePresses] = useState(0);
  const [gngRts, setGngRts] = useState<number[]>([]);

  const [savedNotice, setSavedNotice] = useState('');
  const [saving, setSaving] = useState(false);
  const [summaryText, setSummaryText] = useState('');
  const timerRef = useRef<number | null>(null);
  const timeoutRef = useRef<number | null>(null);

  const clearTimers = useCallback(() => {
    if (timerRef.current !== null) {
      window.clearInterval(timerRef.current);
      timerRef.current = null;
    }
    if (timeoutRef.current !== null) {
      window.clearTimeout(timeoutRef.current);
      timeoutRef.current = null;
    }
  }, []);

  useEffect(() => {
    setGameMode(initialGame);
    setStage('TITLE_MENU');
    clearTimers();
  }, [initialGame, clearTimers]);

  useEffect(() => {
    return () => {
      clearTimers();
    };
  }, [clearTimers]);

  const resetToMenu = useCallback(() => {
    clearTimers();
    setRoundsPlayed(0);
    setRoundsCorrect(0);
    setMaxSpanAchieved(0);
    setSpanLength(4);
    setDisplayIndex(-1);
    setSavedNotice('');
    setSummaryText('');
    setSaving(false);
    setStage('TITLE_MENU');
  }, [clearTimers]);

  async function persistScore(payload: CoachGameScoreInput) {
    setSaving(true);
    try {
      await onSaveScore(payload);
      setSavedNotice('Score saved to performance log.');
    } finally {
      setSaving(false);
    }
  }

  // --- 1. DUAL N-BACK ---
  function startDualNBack() {
    clearTimers();
    const total = 15 + dualN;
    const stream: DualStep[] = [];
    let posT = 0;
    let letT = 0;
    for (let i = 0; i < total; i += 1) {
      let pos: number;
      if (i >= dualN && Math.random() < 0.32) {
        pos = stream[i - dualN].pos;
        posT += 1;
      } else {
        const prev = i >= dualN ? stream[i - dualN].pos : -1;
        const choices = Array.from({ length: 9 }, (_, n) => n).filter((n) => n !== prev);
        pos = choices[Math.floor(Math.random() * choices.length)];
      }
      let letter: string;
      if (i >= dualN && Math.random() < 0.32) {
        letter = stream[i - dualN].letter;
        letT += 1;
      } else {
        const prevL = i >= dualN ? stream[i - dualN].letter : '';
        const choices = DUAL_LETTERS.filter((c) => c !== prevL);
        letter = choices[Math.floor(Math.random() * choices.length)];
      }
      stream.push({ pos, letter });
    }
    setDualStream(stream);
    setDualStep(0);
    setDualPosTapped(false);
    setDualLetTapped(false);
    setDualPosHits(0);
    setDualLetHits(0);
    setDualPosTargets(posT);
    setDualLetTargets(letT);
    setDualFalseAlarms(0);
    setSavedNotice('');
    setSummaryText('');
    setStage('PLAYING');
    speakLetter(stream[0].letter, dualAudioOn);

    let step = 0;
    timerRef.current = window.setInterval(() => {
      step += 1;
      if (step >= stream.length) {
        clearTimers();
        setStage('ROUND_SUMMARY');
      } else {
        setDualStep(step);
        setDualPosTapped(false);
        setDualLetTapped(false);
        speakLetter(stream[step].letter, dualAudioOn);
      }
    }, 2400);
  }

  const handleDualMatch = useCallback(
    (channel: 'pos' | 'letter') => {
      if (stage !== 'PLAYING' || gameMode !== 'dual_n_back' || dualStep < dualN) return;
      if (channel === 'pos') {
        if (dualPosTapped) return;
        setDualPosTapped(true);
        const match = dualStream[dualStep]?.pos === dualStream[dualStep - dualN]?.pos;
        if (match) {
          setDualPosHits((v) => v + 1);
          playGentleChime(680, 90);
        } else {
          setDualFalseAlarms((v) => v + 1);
          playGentleChime(280, 90);
        }
      } else {
        if (dualLetTapped) return;
        setDualLetTapped(true);
        const match = dualStream[dualStep]?.letter === dualStream[dualStep - dualN]?.letter;
        if (match) {
          setDualLetHits((v) => v + 1);
          playGentleChime(760, 90);
        } else {
          setDualFalseAlarms((v) => v + 1);
          playGentleChime(280, 90);
        }
      }
    },
    [stage, gameMode, dualStep, dualN, dualPosTapped, dualLetTapped, dualStream]
  );

  async function finishDualSave() {
    const totalTargets = Math.max(1, dualPosTargets + dualLetTargets);
    const totalHits = dualPosHits + dualLetHits;
    const acc = Math.max(
      0,
      Math.round((totalHits / Math.max(1, totalTargets + dualFalseAlarms)) * 100)
    );
    const text = `Dual ${dualN}-Back: ${acc}% accuracy (${dualPosHits}/${dualPosTargets} spatial, ${dualLetHits}/${dualLetTargets} audio, ${dualFalseAlarms} false taps).`;
    setSummaryText(text);
    await persistScore({
      game_type: 'dual_n_back',
      summary_text: text,
      metrics: {
        score: acc,
        max_score: 100,
        accuracy_pct: acc,
        n_back_level: dualN,
        spatial_hits: dualPosHits,
        spatial_targets: dualPosTargets,
        audio_hits: dualLetHits,
        audio_targets: dualLetTargets,
        false_alarms: dualFalseAlarms,
      },
      rationale: { mode: `dual_${dualN}_back` },
    });
  }

  // --- 2. SINGLE N-BACK ---
  function startNBackSession() {
    clearTimers();
    const length = 12 + nValue;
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
    setSummaryText('');
    setStage('PLAYING');

    let step = 0;
    timerRef.current = window.setInterval(() => {
      step += 1;
      if (step >= length) {
        clearTimers();
        setStage('ROUND_SUMMARY');
      } else {
        setNbackStep(step);
        setNbackResponded(false);
        playGentleChime(460, 75);
      }
    }, 2000);
  }

  const handleNBackMatchTap = useCallback(() => {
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
  }, [nbackResponded, nbackStep, nValue, nbackStream]);

  async function saveNBackSummary() {
    const denominator = Math.max(1, nbackTargets + nbackFalseAlarms);
    const accuracy = Math.max(0, Math.round((nbackHits / denominator) * 100));
    const text = `${nValue}-Back Focus: ${nbackHits}/${nbackTargets} matches, ${nbackFalseAlarms} false taps (${accuracy}%).`;
    setSummaryText(text);
    await persistScore({
      game_type: 'n_back',
      summary_text: text,
      metrics: {
        score: accuracy,
        max_score: 100,
        n_back_level: nValue,
        hits: nbackHits,
        targets: nbackTargets,
        false_alarms: nbackFalseAlarms,
        accuracy_pct: accuracy,
      },
      rationale: { stream: nbackStream },
    });
  }

  // --- 3. NUMBER SPAN ---
  function startNumberSpanRound(nextSpan: number) {
    clearTimers();
    const digits = Array.from({ length: nextSpan }, () => String(Math.floor(Math.random() * 9) + 1));
    setTargetDigits(digits);
    setUserDigits('');
    setDisplayIndex(0);
    setStage('PLAYING');
    setSavedNotice('');
    setSummaryText('');

    let idx = 0;
    playGentleChime(440, 100);
    timerRef.current = window.setInterval(() => {
      idx += 1;
      if (idx >= digits.length) {
        clearTimers();
        setDisplayIndex(-1);
      } else {
        setDisplayIndex(idx);
        playGentleChime(440 + idx * 30, 90);
      }
    }, 850);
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
    playGentleChime(correct ? 660 : 320, 140);

    if (nextPlayed >= 3) {
      setStage('ROUND_SUMMARY');
      const accuracy = Math.round((nextCorrect / nextPlayed) * 100);
      const text = `${reverseOrder ? 'Backward' : 'Forward'} Number Span: max ${nextMax} digits (${nextCorrect}/${nextPlayed} rounds, ${accuracy}% accuracy).`;
      setSummaryText(text);
      await persistScore({
        game_type: 'number_span',
        summary_text: text,
        metrics: {
          score: nextMax,
          max_score: 8,
          max_span: nextMax,
          rounds_correct: nextCorrect,
          rounds_played: nextPlayed,
          accuracy_pct: accuracy,
          mode: reverseOrder ? 'backward' : 'forward',
        },
        rationale: { target_last: expected, response_last: userDigits },
      });
    } else {
      const nextLen = correct ? Math.min(8, spanLength + 1) : Math.max(3, spanLength);
      setSpanLength(nextLen);
      startNumberSpanRound(nextLen);
    }
  }

  // --- 4. STROOP INTERFERENCE ---
  function startStroopTest() {
    clearTimers();
    const trials: StroopTrial[] = Array.from({ length: 12 }, (_, idx) => {
      const congruent = idx % 3 === 0;
      const wordColor = STROOP_COLORS[Math.floor(Math.random() * STROOP_COLORS.length)];
      const ink = congruent
        ? wordColor
        : STROOP_COLORS.filter((c) => c.id !== wordColor.id)[Math.floor(Math.random() * 3)];
      return { word: wordColor.label, ink, congruent };
    });
    setStroopTrials(trials);
    setStroopIdx(0);
    setStroopResults([]);
    setStroopStartMs(performance.now());
    setSavedNotice('');
    setSummaryText('');
    setStage('PLAYING');
  }

  async function handleStroopTap(colorId: string) {
    const trial = stroopTrials[stroopIdx];
    if (!trial) return;
    const rtMs = Math.max(120, Math.round(performance.now() - stroopStartMs));
    const correct = colorId === trial.ink.id;
    playGentleChime(correct ? 620 : 280, 80);
    const nextResults = [...stroopResults, { congruent: trial.congruent, correct, rtMs }];
    setStroopResults(nextResults);

    if (stroopIdx + 1 >= stroopTrials.length) {
      setStage('ROUND_SUMMARY');
      const correctCount = nextResults.filter((r) => r.correct).length;
      const acc = Math.round((correctCount / nextResults.length) * 100);
      const meanRt = Math.round(nextResults.reduce((s, r) => s + r.rtMs, 0) / nextResults.length);
      const cong = nextResults.filter((r) => r.congruent && r.correct);
      const incong = nextResults.filter((r) => !r.congruent && r.correct);
      const congMean = cong.length ? Math.round(cong.reduce((s, r) => s + r.rtMs, 0) / cong.length) : meanRt;
      const incongMean = incong.length
        ? Math.round(incong.reduce((s, r) => s + r.rtMs, 0) / incong.length)
        : meanRt;
      const interference = Math.max(0, incongMean - congMean);
      const text = `Stroop Interference: ${acc}% accuracy · ${meanRt} ms mean RT · +${interference} ms interference cost.`;
      setSummaryText(text);
      await persistScore({
        game_type: 'stroop',
        summary_text: text,
        metrics: {
          score: acc,
          max_score: 100,
          accuracy_pct: acc,
          mean_rt_ms: meanRt,
          interference_ms: interference,
          trials: nextResults.length,
        },
        rationale: { congruent_ms: congMean, incongruent_ms: incongMean },
      });
    } else {
      setStroopIdx((i) => i + 1);
      setStroopStartMs(performance.now());
    }
  }

  // --- 5. TRAIL-MAKING (TMT A & B) ---
  function startTrailMaking() {
    clearTimers();
    const nodes = generateTrailNodes(trailPart);
    setTrailNodes(nodes);
    setTrailNextIdx(0);
    setTrailErrors(0);
    setTrailElapsedS(0);
    setTrailStartMs(performance.now());
    setSavedNotice('');
    setSummaryText('');
    setStage('PLAYING');
  }

  async function handleTrailNodeTap(node: TrailNode) {
    if (node.index !== trailNextIdx) {
      if (node.index > trailNextIdx) {
        setTrailErrors((e) => e + 1);
        playGentleChime(260, 90);
      }
      return;
    }
    playGentleChime(500 + node.index * 18, 70);
    const nextIdx = trailNextIdx + 1;
    setTrailNextIdx(nextIdx);
    if (nextIdx >= trailNodes.length) {
      const elapsedS = Math.round(((performance.now() - trailStartMs) / 1000) * 10) / 10;
      setTrailElapsedS(elapsedS);
      setStage('ROUND_SUMMARY');
      const accuracyScore = Math.max(0, Math.round(100 - trailErrors * 6));
      const text = `Trail-Making Part ${trailPart}: ${elapsedS}s completion with ${trailErrors} mis-tap${trailErrors === 1 ? '' : 's'}.`;
      setSummaryText(text);
      await persistScore({
        game_type: 'trail_making',
        summary_text: text,
        metrics: {
          score: accuracyScore,
          max_score: 100,
          elapsed_s: elapsedS,
          errors: trailErrors,
          part: trailPart,
        },
        rationale: { part: trailPart, total_nodes: trailNodes.length },
      });
    }
  }

  // --- 6. GO / NO-GO ---
  function startGoNoGo() {
    clearTimers();
    const seq: Array<'go' | 'nogo'> = Array.from({ length: 14 }, () =>
      Math.random() < 0.72 ? 'go' : 'nogo'
    );
    setGngSequence(seq);
    setGngStep(0);
    setGngTappedThisTrial(false);
    setGngGoHits(0);
    setGngGoTotal(seq.filter((s) => s === 'go').length);
    setGngFalsePresses(0);
    setGngRts([]);
    setGngCueAtMs(performance.now());
    setSavedNotice('');
    setSummaryText('');
    setStage('PLAYING');

    let step = 0;
    timerRef.current = window.setInterval(() => {
      step += 1;
      if (step >= seq.length) {
        clearTimers();
        setStage('ROUND_SUMMARY');
      } else {
        setGngStep(step);
        setGngTappedThisTrial(false);
        setGngCueAtMs(performance.now());
      }
    }, 1450);
  }

  const handleGoNoGoTap = useCallback(() => {
    if (stage !== 'PLAYING' || gameMode !== 'go_no_go' || gngTappedThisTrial || gngStep < 0) return;
    setGngTappedThisTrial(true);
    const cue = gngSequence[gngStep];
    if (cue === 'go') {
      const rt = Math.max(90, Math.round(performance.now() - gngCueAtMs));
      setGngGoHits((h) => h + 1);
      setGngRts((prev) => [...prev, rt]);
      playGentleChime(690, 80);
    } else {
      setGngFalsePresses((f) => f + 1);
      playGentleChime(250, 120);
    }
  }, [stage, gameMode, gngTappedThisTrial, gngStep, gngSequence, gngCueAtMs]);

  async function saveGoNoGoSummary() {
    const nogoTotal = Math.max(1, gngSequence.length - gngGoTotal);
    const misses = Math.max(0, gngGoTotal - gngGoHits);
    const acc = Math.max(
      0,
      Math.round(((gngGoHits + (nogoTotal - gngFalsePresses)) / Math.max(1, gngSequence.length)) * 100)
    );
    const meanRt = gngRts.length
      ? Math.round(gngRts.reduce((a, b) => a + b, 0) / gngRts.length)
      : 0;
    const text = `Go / No-Go Sprint: ${acc}% accuracy · ${meanRt} ms mean RT · ${gngFalsePresses} impulse errors (${misses} misses).`;
    setSummaryText(text);
    await persistScore({
      game_type: 'go_no_go',
      summary_text: text,
      metrics: {
        score: acc,
        max_score: 100,
        accuracy_pct: acc,
        mean_rt_ms: meanRt,
        go_hits: gngGoHits,
        go_total: gngGoTotal,
        false_presses: gngFalsePresses,
        misses,
      },
      rationale: { reaction_times_ms: gngRts },
    });
  }

  // Keyboard shortcuts during active play
  useEffect(() => {
    if (stage !== 'PLAYING') return;
    const onKeyDown = (e: KeyboardEvent) => {
      const k = e.key.toLowerCase();
      if (gameMode === 'dual_n_back') {
        if (k === 'a') handleDualMatch('pos');
        if (k === 'l') handleDualMatch('letter');
      } else if (gameMode === 'n_back' && (k === ' ' || k === 'm')) {
        e.preventDefault();
        handleNBackMatchTap();
      } else if (gameMode === 'go_no_go' && k === ' ') {
        e.preventDefault();
        handleGoNoGoTap();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [stage, gameMode, handleDualMatch, handleNBackMatchTap, handleGoNoGoTap]);

  // Theme tokens
  const wrapCls = isLight ? 'space-y-5 text-slate-900' : 'space-y-5 text-slate-100';
  const cardCls = isLight
    ? 'rounded-lg border border-slate-200 bg-white p-6'
    : 'rounded-2xl border border-white/10 bg-white/[0.03] p-5';
  const arenaCls = isLight
    ? 'rounded-lg border border-slate-200 bg-slate-900 text-white'
    : 'rounded-2xl border border-white/12 bg-slate-950/60 text-white';
  const tabCls = (active: boolean) =>
    isLight
      ? active
        ? 'rounded-md border border-teal-700 bg-teal-50 px-3 py-2 text-left text-xs font-semibold text-teal-900'
        : 'rounded-md border border-slate-200 bg-white px-3 py-2 text-left text-xs font-medium text-slate-600 hover:bg-slate-50 hover:text-slate-900'
      : active
        ? 'rounded-xl border border-sky-300/55 bg-sky-400/20 px-3 py-2 text-left text-xs font-semibold text-sky-100'
        : 'rounded-xl border border-white/10 bg-white/[0.04] px-3 py-2 text-left text-xs font-medium text-slate-300 hover:bg-white/[0.08]';
  const primaryBtnCls = isLight
    ? 'inline-flex min-h-[46px] w-full items-center justify-center gap-2 rounded-md bg-teal-700 px-5 py-2.5 text-sm font-semibold text-white transition-colors hover:bg-teal-800'
    : 'inline-flex min-h-[52px] w-full items-center justify-center gap-2 rounded-2xl bg-sky-300 px-6 py-3 text-base font-semibold text-slate-950 hover:bg-sky-200';
  const optionChipCls = (active: boolean) =>
    isLight
      ? active
        ? 'min-h-[42px] rounded-md border border-teal-700 bg-teal-50 px-3 py-2 text-sm font-semibold text-teal-900'
        : 'min-h-[42px] rounded-md border border-slate-300 bg-white px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50'
      : active
        ? 'min-h-[44px] rounded-xl border border-sky-300/50 bg-sky-400/15 px-3 py-2 text-sm font-medium text-sky-100'
        : 'min-h-[44px] rounded-xl border border-white/10 px-3 py-2 text-sm text-slate-300';

  return (
    <div className={wrapCls}>
      {!isLight && (
        <div className="flex items-start justify-between gap-4">
          <div className="flex items-center gap-3">
            <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-sky-400/15 ring-1 ring-sky-300/25">
              <Brain className="h-6 w-6 text-sky-200" aria-hidden="true" />
            </div>
            <div>
              <h2 className="font-display text-2xl font-semibold text-white">Cognitive Training Suite</h2>
              <p className="text-sm text-slate-300/80">Working memory, interference, speed, and attention drills</p>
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
      )}

      {/* 6-Module Selector */}
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6">
        {GAME_TABS.map((tab) => (
          <button
            key={tab.id}
            type="button"
            onClick={() => {
              setGameMode(tab.id);
              resetToMenu();
            }}
            className={tabCls(gameMode === tab.id)}
          >
            <div className="truncate">{tab.label}</div>
            <div className={`mt-0.5 text-[11px] font-normal ${isLight ? 'text-slate-500' : 'text-slate-400'}`}>
              {tab.tag}
            </div>
          </button>
        ))}
      </div>

      {/* ================= TITLE MENUS ================= */}
      {stage === 'TITLE_MENU' && gameMode === 'dual_n_back' && (
        <div className={`space-y-4 ${cardCls}`}>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-base font-semibold">Dual N-Back (Spatial + Letter)</h3>
              <p className={`mt-1 text-sm ${isLight ? 'text-slate-600' : 'text-slate-300'}`}>
                Track both the 3×3 grid position and the letter shown{' '}
                <strong>{dualN}</strong> step{dualN > 1 ? 's' : ''} back simultaneously. Tap{' '}
                <strong>Position Match (A)</strong> or <strong>Letter Match (L)</strong> whenever a channel repeats.
              </p>
            </div>
            <button
              type="button"
              onClick={() => setDualAudioOn((v) => !v)}
              className={`inline-flex items-center gap-1.5 rounded-md border px-3 py-1.5 text-xs font-medium ${
                isLight ? 'border-slate-300 text-slate-700' : 'border-white/15 text-slate-200'
              }`}
            >
              <Volume2 className="h-3.5 w-3.5" aria-hidden="true" />
              Voice Cue: {dualAudioOn ? 'On' : 'Off'}
            </button>
          </div>
          <div className="grid grid-cols-3 gap-2">
            {([1, 2, 3] as const).map((lvl) => (
              <button
                key={lvl}
                type="button"
                onClick={() => setDualN(lvl)}
                className={optionChipCls(dualN === lvl)}
              >
                Dual {lvl}-Back
              </button>
            ))}
          </div>
          <button type="button" onClick={startDualNBack} className={primaryBtnCls}>
            <Play className="h-4 w-4 fill-current" />
            Start Dual {dualN}-Back ({15 + dualN} trials)
          </button>
        </div>
      )}

      {stage === 'TITLE_MENU' && gameMode === 'n_back' && (
        <div className={`space-y-4 ${cardCls}`}>
          <div>
            <h3 className="text-base font-semibold">Single N-Back Focus</h3>
            <p className={`mt-1 text-sm ${isLight ? 'text-slate-600' : 'text-slate-300'}`}>
              Tap <strong>Match</strong> (or press Space) whenever the word matches the one shown{' '}
              <strong>{nValue}</strong> step{nValue > 1 ? 's' : ''} earlier.
            </p>
          </div>
          <div className="grid grid-cols-3 gap-2">
            {([1, 2, 3] as const).map((level) => (
              <button
                key={level}
                type="button"
                onClick={() => setNValue(level)}
                className={optionChipCls(nValue === level)}
              >
                {level}-Back
              </button>
            ))}
          </div>
          <button type="button" onClick={startNBackSession} className={primaryBtnCls}>
            <Play className="h-4 w-4 fill-current" />
            Start {nValue}-Back Session
          </button>
        </div>
      )}

      {stage === 'TITLE_MENU' && gameMode === 'number_span' && (
        <div className={`space-y-4 ${cardCls}`}>
          <div>
            <h3 className="text-base font-semibold">Adaptive Number Span</h3>
            <p className={`mt-1 text-sm ${isLight ? 'text-slate-600' : 'text-slate-300'}`}>
              Watch the sequence appear digit by digit, then enter it back{' '}
              {reverseOrder ? 'in reverse order' : 'in exact order'}. Span adapts across 3 rounds.
            </p>
          </div>
          <div className="grid grid-cols-2 gap-2">
            <button type="button" onClick={() => setReverseOrder(false)} className={optionChipCls(!reverseOrder)}>
              Forward Span
            </button>
            <button type="button" onClick={() => setReverseOrder(true)} className={optionChipCls(reverseOrder)}>
              Backward Span
            </button>
          </div>
          <button type="button" onClick={() => startNumberSpanRound(4)} className={primaryBtnCls}>
            <Play className="h-4 w-4 fill-current" />
            Start 3-Round Span Test
          </button>
        </div>
      )}

      {stage === 'TITLE_MENU' && gameMode === 'stroop' && (
        <div className={`space-y-4 ${cardCls}`}>
          <div>
            <h3 className="text-base font-semibold">Stroop Color-Word Interference</h3>
            <p className={`mt-1 text-sm ${isLight ? 'text-slate-600' : 'text-slate-300'}`}>
              Tap the button matching the <strong>INK COLOR</strong> of each word, ignoring what the word spells. Measures accuracy and interference cost in milliseconds across 12 trials.
            </p>
          </div>
          <button type="button" onClick={startStroopTest} className={primaryBtnCls}>
            <Play className="h-4 w-4 fill-current" />
            Start 12-Trial Stroop Test
          </button>
        </div>
      )}

      {stage === 'TITLE_MENU' && gameMode === 'trail_making' && (
        <div className={`space-y-4 ${cardCls}`}>
          <div>
            <h3 className="text-base font-semibold">Trail-Making Speed Connect</h3>
            <p className={`mt-1 text-sm ${isLight ? 'text-slate-600' : 'text-slate-300'}`}>
              {trailPart === 'A'
                ? 'Part A (Processing Speed): Tap numbers 1 → 16 in ascending order as fast as you can.'
                : 'Part B (Executive Switching): Alternate numbers and letters cleanly: 1 → A → 2 → B → … → 8 → H.'}
            </p>
          </div>
          <div className="grid grid-cols-2 gap-2">
            <button type="button" onClick={() => setTrailPart('A')} className={optionChipCls(trailPart === 'A')}>
              Part A (1 → 16)
            </button>
            <button type="button" onClick={() => setTrailPart('B')} className={optionChipCls(trailPart === 'B')}>
              Part B (1-A-2-B…)
            </button>
          </div>
          <button type="button" onClick={startTrailMaking} className={primaryBtnCls}>
            <Play className="h-4 w-4 fill-current" />
            Start Trail-Making Part {trailPart}
          </button>
        </div>
      )}

      {stage === 'TITLE_MENU' && gameMode === 'go_no_go' && (
        <div className={`space-y-4 ${cardCls}`}>
          <div>
            <h3 className="text-base font-semibold">Go / No-Go Impulse &amp; Attention Sprint</h3>
            <p className={`mt-1 text-sm ${isLight ? 'text-slate-600' : 'text-slate-300'}`}>
              Tap fast when you see <strong>GO</strong> (green signal); hold back completely on <strong>NO-GO</strong> (crimson stop). Tracks mean reaction time (`ms`) and impulse errors.
            </p>
          </div>
          <button type="button" onClick={startGoNoGo} className={primaryBtnCls}>
            <Play className="h-4 w-4 fill-current" />
            Start 14-Trial Reaction Sprint
          </button>
        </div>
      )}

      {/* ================= PLAYING SCREENS ================= */}
      {stage === 'PLAYING' && gameMode === 'dual_n_back' && (
        <div className={`space-y-4 ${cardCls}`}>
          <div className="flex items-center justify-between text-xs text-slate-500">
            <span>Dual {dualN}-Back</span>
            <span className="font-mono tabular-nums">
              Trial {dualStep + 1} / {dualStream.length}
            </span>
          </div>
          <div className={`grid grid-cols-3 gap-2.5 p-4 ${arenaCls}`}>
            {Array.from({ length: 9 }, (_, cell) => {
              const active = dualStream[dualStep]?.pos === cell;
              return (
                <div
                  key={cell}
                  className={`flex h-20 items-center justify-center rounded-lg border transition-all duration-150 ${
                    active
                      ? 'border-sky-300 bg-sky-400/30 shadow-[0_0_24px_rgba(56,189,248,0.35)]'
                      : 'border-white/10 bg-white/[0.04]'
                  }`}
                >
                  {active && (
                    <span className="font-mono text-2xl font-bold text-white">
                      {dualStream[dualStep]?.letter}
                    </span>
                  )}
                </div>
              );
            })}
          </div>
          <div className="grid grid-cols-2 gap-3">
            <button
              type="button"
              disabled={dualStep < dualN || dualPosTapped}
              onClick={() => handleDualMatch('pos')}
              className={`min-h-[54px] rounded-md border px-4 py-3 text-sm font-semibold transition-colors ${
                dualPosTapped
                  ? 'border-emerald-600 bg-emerald-50 text-emerald-900'
                  : isLight
                    ? 'border-slate-300 bg-white text-slate-900 hover:bg-slate-50 disabled:opacity-40'
                    : 'border-sky-300/60 bg-sky-300 text-slate-950 hover:bg-sky-200 disabled:opacity-40'
              }`}
            >
              {dualPosTapped ? 'Position Marked' : 'Position Match (A)'}
            </button>
            <button
              type="button"
              disabled={dualStep < dualN || dualLetTapped}
              onClick={() => handleDualMatch('letter')}
              className={`min-h-[54px] rounded-md border px-4 py-3 text-sm font-semibold transition-colors ${
                dualLetTapped
                  ? 'border-emerald-600 bg-emerald-50 text-emerald-900'
                  : isLight
                    ? 'border-slate-300 bg-white text-slate-900 hover:bg-slate-50 disabled:opacity-40'
                    : 'border-sky-300/60 bg-sky-300 text-slate-950 hover:bg-sky-200 disabled:opacity-40'
              }`}
            >
              {dualLetTapped ? 'Letter Marked' : 'Letter Match (L)'}
            </button>
          </div>
        </div>
      )}

      {stage === 'PLAYING' && gameMode === 'n_back' && (
        <div className={`space-y-4 ${cardCls}`}>
          <div className="flex items-center justify-between text-xs text-slate-500">
            <span>{nValue}-Back Focus</span>
            <span className="font-mono tabular-nums">
              Card {nbackStep + 1} / {nbackStream.length}
            </span>
          </div>
          <div className={`flex h-44 items-center justify-center ${arenaCls}`}>
            <span className="font-display text-5xl font-bold tracking-[0.14em] text-sky-100">
              {nbackStream[nbackStep]}
            </span>
          </div>
          <button
            type="button"
            disabled={nbackStep < nValue || nbackResponded}
            onClick={handleNBackMatchTap}
            className={`min-h-[54px] w-full rounded-md border text-base font-semibold transition-colors ${
              nbackResponded
                ? 'border-emerald-600 bg-emerald-600 text-white'
                : 'border-teal-700 bg-teal-700 text-white hover:bg-teal-800 disabled:opacity-40'
            }`}
          >
            {nbackStep < nValue
              ? `Watch first ${nValue} card${nValue > 1 ? 's' : ''}…`
              : nbackResponded
                ? 'Match Recorded'
                : `Match (${nValue} step${nValue > 1 ? 's' : ''} back · Space)`}
          </button>
        </div>
      )}

      {stage === 'PLAYING' && gameMode === 'number_span' && (
        <div className={`space-y-4 ${cardCls}`}>
          <div className="flex items-center justify-between text-xs text-slate-500">
            <span>
              Round {roundsPlayed + 1} of 3 · {reverseOrder ? 'Reverse' : 'Forward'}
            </span>
            <span className="font-mono tabular-nums">{spanLength} digits</span>
          </div>
          {displayIndex >= 0 ? (
            <div className={`flex h-44 items-center justify-center ${arenaCls}`}>
              <span className="font-mono text-7xl font-bold tracking-wider text-sky-200 tabular-nums">
                {targetDigits[displayIndex]}
              </span>
            </div>
          ) : (
            <div className="space-y-4">
              <div className={`flex min-h-[64px] items-center justify-center px-4 font-mono text-3xl tracking-[0.35em] tabular-nums ${arenaCls}`}>
                {userDigits || 'Tap digits'}
              </div>
              <div className="grid grid-cols-3 gap-2">
                {['1', '2', '3', '4', '5', '6', '7', '8', '9', 'Clear', '0', 'Submit'].map((key) => (
                  <button
                    key={key}
                    type="button"
                    onClick={() => {
                      if (key === 'Clear') setUserDigits('');
                      else if (key === 'Submit') void submitNumberSpanAnswer();
                      else if (userDigits.length < 8) {
                        playGentleChime(520, 60);
                        setUserDigits((prev) => prev + key);
                      }
                    }}
                    disabled={key === 'Submit' && userDigits.length === 0}
                    className={`min-h-[50px] rounded-md border text-lg font-semibold transition-colors ${
                      key === 'Submit'
                        ? 'border-teal-700 bg-teal-700 text-white hover:bg-teal-800 disabled:opacity-40'
                        : isLight
                          ? 'border-slate-300 bg-white text-slate-900 hover:bg-slate-50'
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

      {stage === 'PLAYING' && gameMode === 'stroop' && (
        <div className={`space-y-4 ${cardCls}`}>
          <div className="flex items-center justify-between text-xs text-slate-500">
            <span>Tap the INK color (ignore word text)</span>
            <span className="font-mono tabular-nums">
              Trial {stroopIdx + 1} / {stroopTrials.length}
            </span>
          </div>
          <div className={`flex h-44 items-center justify-center ${arenaCls}`}>
            <span
              className="font-display text-5xl font-bold tracking-wider"
              style={{ color: stroopTrials[stroopIdx]?.ink.hex }}
            >
              {stroopTrials[stroopIdx]?.word}
            </span>
          </div>
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            {STROOP_COLORS.map((col) => (
              <button
                key={col.id}
                type="button"
                onClick={() => void handleStroopTap(col.id)}
                className="min-h-[52px] rounded-md border-2 bg-white px-4 py-3 text-sm font-bold tracking-wide text-slate-900 transition-transform active:scale-95"
                style={{ borderColor: col.hex, color: col.hex }}
              >
                {col.label}
              </button>
            ))}
          </div>
        </div>
      )}

      {stage === 'PLAYING' && gameMode === 'trail_making' && (
        <div className={`space-y-4 ${cardCls}`}>
          <div className="flex items-center justify-between text-xs text-slate-500">
            <span>
              Part {trailPart} · Next target:{' '}
              <strong className="font-mono text-teal-700">
                {trailNodes[trailNextIdx]?.label ?? 'Done'}
              </strong>
            </span>
            <span className="font-mono tabular-nums">
              {trailNextIdx}/{trailNodes.length} · Errors: {trailErrors}
            </span>
          </div>
          <div className={`relative h-80 w-full overflow-hidden ${arenaCls}`}>
            {trailNodes.map((node) => {
              const completed = node.index < trailNextIdx;
              return (
                <button
                  key={node.label}
                  type="button"
                  disabled={completed}
                  onClick={() => void handleTrailNodeTap(node)}
                  style={{
                    left: `${node.xPct}%`,
                    top: `${node.yPct}%`,
                    transform: 'translate(-50%, -50%)',
                  }}
                  className={`absolute flex h-12 w-12 items-center justify-center rounded-full border-2 font-mono text-base font-bold transition-all ${
                    completed
                      ? 'border-emerald-400 bg-emerald-500/25 text-emerald-200'
                      : 'border-white/70 bg-slate-800 text-white hover:border-sky-300 hover:bg-slate-700'
                  }`}
                >
                  {node.label}
                </button>
              );
            })}
          </div>
        </div>
      )}

      {stage === 'PLAYING' && gameMode === 'go_no_go' && (
        <div className={`space-y-4 ${cardCls}`}>
          <div className="flex items-center justify-between text-xs text-slate-500">
            <span>Tap on GREEN · Hold back on RED</span>
            <span className="font-mono tabular-nums">
              Trial {gngStep + 1} / {gngSequence.length}
            </span>
          </div>
          <button
            type="button"
            onClick={handleGoNoGoTap}
            disabled={gngTappedThisTrial}
            className={`flex h-52 w-full flex-col items-center justify-center gap-2 rounded-lg border-2 transition-colors ${
              gngSequence[gngStep] === 'go'
                ? 'border-emerald-500 bg-emerald-950/90 text-emerald-200'
                : 'border-rose-500 bg-rose-950/90 text-rose-200'
            }`}
          >
            <span className="font-display text-4xl font-bold tracking-wider">
              {gngSequence[gngStep] === 'go' ? 'GO · TAP' : 'NO-GO · HOLD'}
            </span>
            <span className="font-mono text-xs opacity-80">
              {gngTappedThisTrial ? 'Response recorded' : 'Tap anywhere inside box or press Space'}
            </span>
          </button>
        </div>
      )}

      {/* ================= ROUND SUMMARY ================= */}
      {stage === 'ROUND_SUMMARY' && (
        <div className={`space-y-4 text-center ${cardCls}`}>
          <Award className={`mx-auto h-10 w-10 ${isLight ? 'text-teal-700' : 'text-sky-300'}`} aria-hidden="true" />
          <h3 className="font-display text-xl font-semibold">Session Complete</h3>

          {summaryText && <p className={`text-sm ${isLight ? 'text-slate-700' : 'text-slate-200'}`}>{summaryText}</p>}

          {gameMode === 'dual_n_back' && !summaryText && (
            <div className="space-y-3">
              <p className={`text-sm ${isLight ? 'text-slate-700' : 'text-slate-200'}`}>
                Spatial: <strong className="font-mono">{dualPosHits}/{dualPosTargets}</strong> · Audio:{' '}
                <strong className="font-mono">{dualLetHits}/{dualLetTargets}</strong> · False taps:{' '}
                <strong className="font-mono">{dualFalseAlarms}</strong>
              </p>
              {!savedNotice && (
                <button
                  type="button"
                  disabled={saving}
                  onClick={() => void finishDualSave()}
                  className={primaryBtnCls}
                >
                  Save Dual {dualN}-Back Score
                </button>
              )}
            </div>
          )}

          {gameMode === 'n_back' && !summaryText && (
            <div className="space-y-3">
              <p className={`text-sm ${isLight ? 'text-slate-700' : 'text-slate-200'}`}>
                Matches found: <strong className="font-mono">{nbackHits}/{nbackTargets}</strong> · Extra taps:{' '}
                <strong className="font-mono">{nbackFalseAlarms}</strong>
              </p>
              {!savedNotice && (
                <button
                  type="button"
                  disabled={saving}
                  onClick={() => void saveNBackSummary()}
                  className={primaryBtnCls}
                >
                  Save {nValue}-Back Score
                </button>
              )}
            </div>
          )}

          {gameMode === 'go_no_go' && !summaryText && (
            <div className="space-y-3">
              <p className={`text-sm ${isLight ? 'text-slate-700' : 'text-slate-200'}`}>
                Go hits: <strong className="font-mono">{gngGoHits}/{gngGoTotal}</strong> · Impulse errors:{' '}
                <strong className="font-mono">{gngFalsePresses}</strong>
              </p>
              {!savedNotice && (
                <button
                  type="button"
                  disabled={saving}
                  onClick={() => void saveGoNoGoSummary()}
                  className={primaryBtnCls}
                >
                  Save Go / No-Go Score
                </button>
              )}
            </div>
          )}

          {gameMode === 'trail_making' && !summaryText && (
            <p className="font-mono text-sm">
              {trailElapsedS}s · {trailErrors} errors
            </p>
          )}

          {savedNotice && (
            <div className={`text-xs font-semibold ${isLight ? 'text-emerald-700' : 'text-emerald-300'}`}>
              {savedNotice}
            </div>
          )}

          <button
            type="button"
            onClick={resetToMenu}
            className={`inline-flex min-h-[44px] w-full items-center justify-center gap-2 rounded-md border px-4 py-2 text-sm font-medium ${
              isLight
                ? 'border-slate-300 bg-white text-slate-800 hover:bg-slate-50'
                : 'border-white/15 bg-white/[0.06] text-white hover:bg-white/[0.12]'
            }`}
          >
            <RotateCcw className="h-4 w-4" aria-hidden="true" />
            Run Another Drill
          </button>
        </div>
      )}
    </div>
  );
}
