import type { SessionState } from '../types';

export interface MascotPalette {
  id: string;
  label: string;
  bodyLight: [number, number, number];
  bodyMid: [number, number, number];
  bodyDeep: [number, number, number];
  glow: [number, number, number];
  feature: string;
  ambientGlow: string;
}

export type MascotColorTheme =
  | 'auto'
  | 'ocean'
  | 'sage'
  | 'amber'
  | 'lavender'
  | 'coral'
  | 'slate';

/**
 * Decoupled color layer: any animation or state can be rendered in any palette
 * without touching animation math or timing.
 */
export const MASCOT_COLOR_THEMES: Record<Exclude<MascotColorTheme, 'auto'>, MascotPalette> = {
  ocean: {
    id: 'ocean',
    label: 'Ocean',
    bodyLight: [147, 197, 253],
    bodyMid: [59, 130, 246],
    bodyDeep: [30, 58, 138],
    glow: [96, 165, 250],
    feature: 'rgba(255, 255, 255, 0.98)',
    ambientGlow: 'rgba(96, 165, 250, 0.22)',
  },
  sage: {
    id: 'sage',
    label: 'Sage',
    bodyLight: [110, 231, 183],
    bodyMid: [16, 185, 129],
    bodyDeep: [6, 78, 59],
    glow: [52, 211, 153],
    feature: 'rgba(248, 250, 252, 0.96)',
    ambientGlow: 'rgba(52, 211, 153, 0.19)',
  },
  amber: {
    id: 'amber',
    label: 'Amber',
    bodyLight: [253, 230, 138],
    bodyMid: [245, 158, 11],
    bodyDeep: [120, 53, 15],
    glow: [251, 191, 36],
    feature: 'rgba(255, 251, 235, 0.98)',
    ambientGlow: 'rgba(251, 191, 36, 0.20)',
  },
  lavender: {
    id: 'lavender',
    label: 'Lavender',
    bodyLight: [216, 180, 254],
    bodyMid: [139, 92, 246],
    bodyDeep: [76, 29, 149],
    glow: [167, 139, 250],
    feature: 'rgba(250, 245, 255, 0.98)',
    ambientGlow: 'rgba(167, 139, 250, 0.22)',
  },
  coral: {
    id: 'coral',
    label: 'Coral',
    bodyLight: [253, 186, 166],
    bodyMid: [244, 114, 102],
    bodyDeep: [136, 40, 52],
    glow: [251, 146, 134],
    feature: 'rgba(255, 247, 245, 0.98)',
    ambientGlow: 'rgba(251, 146, 134, 0.22)',
  },
  slate: {
    id: 'slate',
    label: 'Slate',
    bodyLight: [148, 163, 184],
    bodyMid: [71, 85, 105],
    bodyDeep: [30, 41, 59],
    glow: [100, 116, 139],
    feature: 'rgba(226, 232, 240, 0.88)',
    ambientGlow: 'rgba(100, 116, 139, 0.14)',
  },
};

/**
 * Unified identity palette: the companion stays the same calm ocean-teal character
 * across every state, shifting only subtly in brightness, warmth, and glow intensity
 * instead of jumping between unrelated colors.
 */
export const MASCOT_STATE_PALETTES: Record<SessionState, MascotPalette> = {
  idle: {
    id: 'idle',
    label: 'Restful Ocean',
    bodyLight: [108, 152, 184],
    bodyMid: [44, 86, 122],
    bodyDeep: [18, 40, 68],
    glow: [68, 122, 168],
    feature: 'rgba(226, 240, 250, 0.82)',
    ambientGlow: 'rgba(56, 114, 162, 0.14)',
  },
  connecting: {
    id: 'connecting',
    label: 'Waking Ocean',
    bodyLight: [138, 198, 224],
    bodyMid: [46, 128, 178],
    bodyDeep: [18, 56, 98],
    glow: [82, 174, 218],
    feature: 'rgba(244, 250, 255, 0.96)',
    ambientGlow: 'rgba(72, 166, 214, 0.22)',
  },
  listening: {
    id: 'listening',
    label: 'Calm Ocean',
    bodyLight: [128, 212, 224],
    bodyMid: [34, 146, 178],
    bodyDeep: [14, 68, 98],
    glow: [64, 188, 212],
    feature: 'rgba(248, 253, 255, 0.98)',
    ambientGlow: 'rgba(58, 182, 206, 0.22)',
  },
  hearing: {
    id: 'hearing',
    label: 'Bright Aqua',
    bodyLight: [148, 232, 234],
    bodyMid: [38, 168, 188],
    bodyDeep: [14, 78, 102],
    glow: [78, 214, 224],
    feature: 'rgba(255, 255, 255, 0.99)',
    ambientGlow: 'rgba(72, 206, 218, 0.26)',
  },
  processing: {
    id: 'processing',
    label: 'Thoughtful Indigo',
    bodyLight: [152, 202, 240],
    bodyMid: [54, 124, 196],
    bodyDeep: [24, 52, 114],
    glow: [96, 162, 232],
    feature: 'rgba(246, 250, 255, 0.98)',
    ambientGlow: 'rgba(88, 152, 224, 0.24)',
  },
  responding: {
    id: 'responding',
    label: 'Luminous Ocean',
    bodyLight: [140, 226, 238],
    bodyMid: [32, 162, 198],
    bodyDeep: [14, 70, 112],
    glow: [74, 206, 232],
    feature: 'rgba(255, 255, 255, 0.99)',
    ambientGlow: 'rgba(68, 198, 226, 0.26)',
  },
  paused: {
    id: 'paused',
    label: 'Quiet Ocean',
    bodyLight: [118, 158, 182],
    bodyMid: [48, 92, 122],
    bodyDeep: [20, 44, 68],
    glow: [74, 124, 158],
    feature: 'rgba(226, 240, 248, 0.88)',
    ambientGlow: 'rgba(68, 118, 154, 0.14)',
  },
  ended: {
    id: 'ended',
    label: 'Dusk Ocean',
    bodyLight: [122, 174, 196],
    bodyMid: [42, 102, 134],
    bodyDeep: [18, 48, 74],
    glow: [72, 140, 172],
    feature: 'rgba(238, 246, 252, 0.94)',
    ambientGlow: 'rgba(68, 132, 166, 0.16)',
  },
};

export function resolveMascotPalette(
  state: SessionState,
  colorTheme: MascotColorTheme | MascotPalette = 'auto'
): MascotPalette {
  if (typeof colorTheme === 'object') return colorTheme;
  if (colorTheme !== 'auto' && colorTheme in MASCOT_COLOR_THEMES) {
    return MASCOT_COLOR_THEMES[colorTheme];
  }
  return MASCOT_STATE_PALETTES[state] ?? MASCOT_STATE_PALETTES.idle;
}

/**
 * Single unified continuous pose vector.
 * Every state and variant outputs this exact shape so transitions blend seamlessly
 * with zero hard visual cuts between eye types, mouth shapes, or postures.
 */
export interface MascotPose {
  // Body posture
  scaleX: number;
  scaleY: number;
  flatBottom: number;
  leanX: number; // subtle side lean in radians
  // Eye geometry (relative to baseR)
  eyeWL: number;
  eyeHL: number;
  eyeWR: number;
  eyeHR: number;
  eyeCurveL: number; // -1 = happy upward arch, 0 = straight pill/round, +1 = sleepy downward curve
  eyeCurveR: number;
  eyeOpenL: number; // 0 = thin closed stroke/curve, 1 = full shape
  eyeOpenR: number;
  eyeTiltL: number;
  eyeTiltR: number;
  eyeSpread: number;
  faceY: number; // offset from body center (negative = higher)
  // Mouth geometry (relative to baseR)
  mouthW: number;
  mouthH: number; // filled capsule height when mouthOpen > 0.3
  mouthCurve: number; // -1 = slight pout/thought, 0 = flat, +1 = warm smile
  mouthFill: number; // 0 = line stroke smile, 1 = open filled pill/oval mouth
  mouthX: number;
  mouthY: number;
  mouthTilt: number;
  // Energy & wobble targets
  wobbleAmp: number;
  wobbleFreq: number;
  // Smoothly faded ambient overlays
  sleepZAlpha: number;
  thinkDotsAlpha: number;
  sparkAlpha: number;
}

export interface AnimationVariantMeta {
  id: string;
  label: string;
  durationS: number;
}

export const ANIMATION_VARIANTS: Record<SessionState, AnimationVariantMeta[]> = {
  idle: [
    { id: 'deep_breath', label: 'Deep Breath', durationS: 9 },
    { id: 'dream_twitch', label: 'Dream Twitch', durationS: 7 },
    { id: 'cozy_sigh', label: 'Cozy Sigh', durationS: 8 },
  ],
  connecting: [
    { id: 'wake_leap', label: 'Wake Leap', durationS: 4.5 },
    { id: 'stretch_pop', label: 'Stretch Pop', durationS: 4.5 },
  ],
  listening: [
    { id: 'attentive_bob', label: 'Attentive', durationS: 7 },
    { id: 'curious_look', label: 'Curious Look', durationS: 6.5 },
    { id: 'eager_lean', label: 'Eager Lean', durationS: 6 },
  ],
  hearing: [
    { id: 'perk_up', label: 'Perk Up', durationS: 4.5 },
    { id: 'round_wonder', label: 'Wide Wonder', durationS: 4.5 },
    { id: 'happy_nod', label: 'Happy Nod', durationS: 4.5 },
  ],
  processing: [
    { id: 'sky_ponder', label: 'Sky Ponder', durationS: 6 },
    { id: 'side_scan', label: 'Side Scan', durationS: 5.5 },
    { id: 'idea_bounce', label: 'Idea Bounce', durationS: 5 },
  ],
  responding: [
    { id: 'lively_chat', label: 'Lively Chat', durationS: 6.5 },
    { id: 'warm_story', label: 'Warm Story', durationS: 7 },
    { id: 'excited_hop', label: 'Excited Hop', durationS: 5.5 },
  ],
  paused: [
    { id: 'resting_settle', label: 'Resting', durationS: 8 },
    { id: 'sleepy_droop', label: 'Sleepy Droop', durationS: 7 },
  ],
  ended: [
    { id: 'warm_crescent', label: 'Warm Goodbye', durationS: 6 },
    { id: 'cozy_bow', label: 'Cozy Bow', durationS: 6 },
  ],
};

export function createBasePose(): MascotPose {
  return {
    scaleX: 1.0,
    scaleY: 1.0,
    flatBottom: 0.36,
    leanX: 0,
    eyeWL: 0.175,
    eyeHL: 0.34,
    eyeWR: 0.175,
    eyeHR: 0.34,
    eyeCurveL: 0,
    eyeCurveR: 0,
    eyeOpenL: 1,
    eyeOpenR: 1,
    eyeTiltL: 0,
    eyeTiltR: 0,
    eyeSpread: 0.36,
    faceY: -0.07,
    mouthW: 0.17,
    mouthH: 0.06,
    mouthCurve: 0.45,
    mouthFill: 0,
    mouthX: 0,
    mouthY: 0.29,
    mouthTilt: 0,
    wobbleAmp: 0,
    wobbleFreq: 0,
    sleepZAlpha: 0,
    thinkDotsAlpha: 0,
    sparkAlpha: 0,
  };
}

export function lerp(a: number, b: number, t: number): number {
  return a + (b - a) * t;
}

function smoothstep(edge0: number, edge1: number, x: number): number {
  const u = Math.max(0, Math.min(1, (x - edge0) / Math.max(0.0001, edge1 - edge0)));
  return u * u * (3 - 2 * u);
}

export function sampleStatePose(
  state: SessionState,
  variantIndex: number,
  t: number,
  reducedMotion: boolean,
  wakeProgress = 1,
  audioLevel?: number
): MascotPose {
  const variants = ANIMATION_VARIANTS[state] ?? ANIMATION_VARIANTS.idle;
  const v = variants[Math.abs(variantIndex) % variants.length];
  const p = createBasePose();
  const s = (freq: number, phase = 0) => (reducedMotion ? 0 : Math.sin(t * freq + phase));
  const c = (freq: number, phase = 0) => (reducedMotion ? 1 : Math.cos(t * freq + phase));

  if (state === 'idle') {
    const br = s(1.18);
    p.scaleX = 1.25 - br * 0.055;
    p.scaleY = 0.67 + br * 0.075;
    p.flatBottom = 0.96;
    p.eyeWL = 0.27;
    p.eyeWR = 0.27;
    p.eyeHL = 0.04;
    p.eyeHR = 0.04;
    p.eyeCurveL = 0.95;
    p.eyeCurveR = 0.95;
    p.eyeOpenL = 0;
    p.eyeOpenR = 0;
    p.faceY = -0.02;
    p.mouthW = 0.065 + (br + 1) * 0.018;
    p.mouthH = 0.042 + (br + 1) * 0.02;
    p.mouthFill = 1;
    p.mouthCurve = 0;
    p.mouthY = 0.22;
    p.wobbleAmp = 0;
    p.wobbleFreq = 0;
    p.sleepZAlpha = reducedMotion ? 0 : 1;

    if (v.id === 'dream_twitch') {
      const twitch = Math.max(0, s(3.8, 0.7)) * Math.max(0, s(0.65));
      p.leanX = twitch * 0.07;
      p.eyeCurveL = 0.95 - twitch * 0.45;
      p.mouthCurve = twitch * 0.45;
    } else if (v.id === 'cozy_sigh') {
      const sigh = s(0.85);
      p.scaleX = 1.28 - sigh * 0.08;
      p.scaleY = 0.64 + sigh * 0.1;
      p.mouthH = 0.055 + Math.max(0, sigh) * 0.045;
    }
    return p;
  }

  if (state === 'connecting') {
    // Choreographed slow wake-up sequence (0 -> 1 over ~2.2s) to gracefully fill latency.
    const w = reducedMotion ? 1 : Math.max(0, Math.min(1, wakeProgress));
    const stir = smoothstep(0.0, 0.35, w);
    const stretch = Math.sin(smoothstep(0.2, 0.72, w) * Math.PI);
    const openEyes = smoothstep(0.38, 0.86, w);
    const flutter = w > 0.18 && w < 0.48 ? Math.max(0, Math.sin((w - 0.18) * 18)) * 0.28 : 0;
    const yawn = Math.sin(smoothstep(0.28, 0.62, w) * Math.PI);
    const settleBob = w >= 0.85 ? s(2.6) * 0.03 : 0;

    p.scaleX = lerp(1.25, 1.0, stir) - stretch * 0.12 - settleBob;
    p.scaleY = lerp(0.67, 1.0, stir) + stretch * 0.16 + settleBob;
    p.flatBottom = lerp(0.96, 0.26, stir);
    p.leanX = Math.sin(w * Math.PI * 2) * 0.035 * (1 - w * 0.5);

    const eyeOpen = Math.max(0, Math.min(1, openEyes + flutter * (1 - openEyes)));
    p.eyeWL = lerp(0.27, 0.21, openEyes);
    p.eyeWR = lerp(0.27, 0.21, openEyes);
    p.eyeHL = lerp(0.06, 0.36, openEyes);
    p.eyeHR = lerp(0.06, 0.36, openEyes);
    p.eyeCurveL = lerp(0.92, 0, openEyes);
    p.eyeCurveR = lerp(0.92, 0, openEyes);
    p.eyeOpenL = eyeOpen;
    p.eyeOpenR = Math.max(0, eyeOpen - flutter * 0.18);
    p.faceY = lerp(-0.02, -0.08, stir) - stretch * 0.04;

    p.mouthW = lerp(0.08, 0.18, openEyes) + yawn * 0.04;
    p.mouthH = 0.045 + yawn * 0.11;
    p.mouthFill = yawn > 0.25 ? lerp(0.2, 0.95, yawn) : lerp(0.85, 0, openEyes);
    p.mouthCurve = lerp(0.1, 0.65, openEyes);
    p.mouthY = lerp(0.22, 0.28, stir);

    p.wobbleAmp = 0;
    p.wobbleFreq = 0;
    p.sleepZAlpha = reducedMotion ? 0 : Math.max(0, 1 - w * 2.5);
    p.sparkAlpha = reducedMotion ? 0 : smoothstep(0.55, 0.95, w) * 0.55;

    if (v.id === 'stretch_pop' && w > 0.75) {
      p.scaleX = 0.96;
      p.scaleY = 1.08 + s(3.2) * 0.03;
    }
    return p;
  }

  if (state === 'listening') {
    const br = s(2.1);
    p.scaleX = 1.02 - br * 0.03;
    p.scaleY = 0.98 + br * 0.038;
    p.flatBottom = 0.32;
    p.eyeWL = 0.19;
    p.eyeWR = 0.19;
    p.eyeHL = 0.35;
    p.eyeHR = 0.35;
    p.mouthW = 0.18;
    p.mouthCurve = 0.55;
    p.mouthFill = 0;
    p.wobbleAmp = 0;
    p.wobbleFreq = 0;

    if (v.id === 'curious_look') {
      const tilt = s(1.4) * 0.09;
      p.leanX = tilt;
      p.eyeTiltL = tilt * 0.8;
      p.eyeTiltR = tilt * 0.8;
      p.eyeWL = 0.23;
      p.eyeWR = 0.2;
      p.eyeHL = 0.32;
      p.eyeHR = 0.37;
    } else if (v.id === 'eager_lean') {
      p.scaleX = 1.05;
      p.scaleY = 0.97 + br * 0.04;
      p.eyeWL = 0.24;
      p.eyeWR = 0.24;
      p.eyeHL = 0.32;
      p.eyeHR = 0.32;
      p.mouthCurve = 0.78;
    }
    return p;
  }

  if (state === 'hearing') {
    const perk = s(5.0);
    p.scaleX = 1.03 - perk * 0.035;
    p.scaleY = 0.98 + perk * 0.045;
    p.flatBottom = 0.22;
    // Swell eyes noticeably rounder with delight/attention!
    p.eyeWL = 0.28;
    p.eyeWR = 0.28;
    p.eyeHL = 0.34;
    p.eyeHR = 0.34;
    p.eyeTiltL = -0.06;
    p.eyeTiltR = 0.06;
    p.mouthW = 0.22;
    p.mouthCurve = 0.92;
    p.mouthFill = 0;
    p.wobbleAmp = 0;
    p.wobbleFreq = 0;
    p.sparkAlpha = reducedMotion ? 0 : 0.6;

    if (v.id === 'round_wonder') {
      p.eyeWL = 0.32;
      p.eyeWR = 0.32;
      p.eyeHL = 0.32;
      p.eyeHR = 0.32;
      p.mouthW = 0.11;
      p.mouthH = 0.11;
      p.mouthFill = 0.9;
      p.mouthCurve = 0.2;
    } else if (v.id === 'happy_nod') {
      p.leanX = s(2.8) * 0.065;
      p.eyeCurveL = -0.22;
      p.eyeCurveR = -0.22;
    }
    return p;
  }

  if (state === 'processing') {
    const breathe = s(2.1);
    const wonder = Math.sin(t * 1.65);
    p.scaleX = 1.02 + breathe * 0.025;
    p.scaleY = 0.98 - breathe * 0.022;
    p.flatBottom = 0.24;
    p.leanX = wonder * 0.08;
    p.eyeWL = 0.22;
    p.eyeWR = 0.25;
    p.eyeHL = 0.25;
    p.eyeHR = 0.35;
    p.eyeTiltL = 0.16;
    p.eyeTiltR = -0.08;
    p.faceY = -0.1 + s(1.9) * 0.02;
    // Calm closed pondering expression — never chews or talks while thinking.
    p.mouthW = 0.125;
    p.mouthH = 0.032;
    p.mouthFill = 0;
    p.mouthCurve = -0.14;
    p.mouthX = s(1.1) * 0.045;
    p.mouthTilt = -0.08;
    p.wobbleAmp = 0;
    p.wobbleFreq = 0;
    p.thinkDotsAlpha = reducedMotion ? 0 : 1;

    if (v.id === 'side_scan') {
      p.leanX = s(2.0) * 0.095;
      p.eyeWL = 0.24;
      p.eyeWR = 0.24;
      p.eyeHL = 0.26;
      p.eyeHR = 0.26;
    } else if (v.id === 'idea_bounce') {
      const pop = Math.max(0, c(3.2));
      p.eyeWL = 0.26 + pop * 0.045;
      p.eyeWR = 0.26 + pop * 0.045;
      p.eyeHL = 0.28 + pop * 0.04;
      p.eyeHR = 0.28 + pop * 0.04;
      p.sparkAlpha = pop * 0.85;
    }
    return p;
  }

  if (state === 'responding') {
    let talk = 0;
    if (typeof audioLevel === 'number') {
      const clamped = Math.max(0, Math.min(1, audioLevel));
      talk = reducedMotion ? (clamped > 0.02 ? 0.5 : 0) : clamped <= 0.025 ? 0 : Math.min(1, clamped * 1.15);
    } else {
      // Offline preview cadence when no live speech audio stream is connected.
      const syllA = Math.max(0, Math.sin(t * 10.8));
      const syllB = Math.max(0, Math.sin(t * 6.4 + 1.1));
      const pauseGate = Math.max(0, Math.min(1, 0.52 + 0.58 * Math.sin(t * 2.3)));
      talk = reducedMotion ? 0.55 : Math.min(1, (syllA * 0.72 + syllB * 0.52) * pauseGate);
    }
    const vowelRound = reducedMotion ? 0 : Math.sin(t * 6.2);

    p.scaleX = 0.97 - talk * 0.045;
    p.scaleY = 1.03 + talk * 0.065;
    p.flatBottom = 0.16;
    p.leanX = s(2.2) * 0.065;
    p.faceY = -0.08 - talk * 0.025;
    p.eyeWL = 0.21 + (1 - talk) * 0.03;
    p.eyeWR = 0.21 + (1 - talk) * 0.03;
    p.eyeHL = 0.34 - talk * 0.035;
    p.eyeHR = 0.34 - talk * 0.035;
    if (talk <= 0.025) {
      p.mouthW = 0.17;
      p.mouthH = 0.032;
      p.mouthFill = 0;
      p.mouthCurve = 0.48;
      p.mouthY = 0.28;
    } else {
      p.mouthW = 0.16 + talk * 0.19 - Math.max(0, vowelRound) * 0.05 * talk;
      p.mouthH = 0.04 + talk * 0.26;
      p.mouthFill = Math.max(0.26, Math.min(1, talk * 1.45));
      p.mouthCurve = 0.4;
      p.mouthY = 0.285 + talk * 0.025;
    }
    p.wobbleAmp = 0;
    p.wobbleFreq = 0;
    p.thinkDotsAlpha = 0;

    if (v.id === 'warm_story') {
      p.eyeCurveL = -0.22;
      p.eyeCurveR = -0.22;
      p.leanX = s(1.7) * 0.075;
    } else if (v.id === 'excited_hop') {
      p.eyeWL = 0.27;
      p.eyeWR = 0.27;
      p.eyeHL = 0.31;
      p.eyeHR = 0.31;
      p.sparkAlpha = reducedMotion ? 0 : 0.4 + talk * 0.45;
    }
    return p;
  }

  if (state === 'paused') {
    const br = s(1.3);
    p.scaleX = 1.12 - br * 0.025;
    p.scaleY = 0.82 + br * 0.03;
    p.flatBottom = 0.72;
    p.eyeWL = 0.2;
    p.eyeWR = 0.2;
    p.eyeHL = 0.13;
    p.eyeHR = 0.13;
    p.eyeCurveL = 0.22;
    p.eyeCurveR = 0.22;
    p.mouthW = 0.14;
    p.mouthH = 0.042;
    p.mouthFill = 0;
    p.mouthCurve = 0.12;
    p.wobbleAmp = 0;
    p.wobbleFreq = 0;

    if (v.id === 'sleepy_droop') {
      p.eyeCurveL = 0.55;
      p.eyeCurveR = 0.55;
      p.eyeOpenL = 0.45;
      p.eyeOpenR = 0.45;
      p.flatBottom = 0.82;
    }
    return p;
  }

  // 'ended' — warm happy goodbye crescents
  const sway = s(1.8);
  p.scaleX = 1.06 - sway * 0.025;
  p.scaleY = 0.93 + sway * 0.03;
  p.flatBottom = 0.46;
  p.leanX = sway * 0.06;
  p.eyeWL = 0.26;
  p.eyeWR = 0.26;
  p.eyeHL = 0.05;
  p.eyeHR = 0.05;
  p.eyeCurveL = -0.95;
  p.eyeCurveR = -0.95;
  p.eyeOpenL = 0;
  p.eyeOpenR = 0;
  p.mouthW = 0.2;
  p.mouthCurve = 0.85;
  p.mouthFill = 0;
  p.sparkAlpha = reducedMotion ? 0 : 0.45;

  if (v.id === 'cozy_bow') {
    p.scaleX = 1.12;
    p.scaleY = 0.87;
    p.faceY = 0.02;
  }
  return p;
}

export function easePoseToward(current: MascotPose, target: MascotPose, dt: number, reducedMotion: boolean): void {
  const slow = reducedMotion ? 1 : Math.min(1, dt * 5.4);
  const med = reducedMotion ? 1 : Math.min(1, dt * 8.0);
  const fast = reducedMotion ? 1 : Math.min(1, dt * 14.0);
  const mouthFast = reducedMotion ? 1 : Math.min(1, dt * 26.0);

  current.scaleX = lerp(current.scaleX, target.scaleX, slow);
  current.scaleY = lerp(current.scaleY, target.scaleY, slow);
  current.flatBottom = lerp(current.flatBottom, target.flatBottom, slow);
  current.leanX = lerp(current.leanX, target.leanX, med);

  current.eyeWL = lerp(current.eyeWL, target.eyeWL, med);
  current.eyeHL = lerp(current.eyeHL, target.eyeHL, med);
  current.eyeWR = lerp(current.eyeWR, target.eyeWR, med);
  current.eyeHR = lerp(current.eyeHR, target.eyeHR, med);
  current.eyeCurveL = lerp(current.eyeCurveL, target.eyeCurveL, med);
  current.eyeCurveR = lerp(current.eyeCurveR, target.eyeCurveR, med);
  current.eyeOpenL = lerp(current.eyeOpenL, target.eyeOpenL, fast);
  current.eyeOpenR = lerp(current.eyeOpenR, target.eyeOpenR, fast);
  current.eyeTiltL = lerp(current.eyeTiltL, target.eyeTiltL, med);
  current.eyeTiltR = lerp(current.eyeTiltR, target.eyeTiltR, med);
  current.eyeSpread = lerp(current.eyeSpread, target.eyeSpread, med);
  current.faceY = lerp(current.faceY, target.faceY, med);

  current.mouthW = lerp(current.mouthW, target.mouthW, mouthFast);
  current.mouthH = lerp(current.mouthH, target.mouthH, mouthFast);
  current.mouthCurve = lerp(current.mouthCurve, target.mouthCurve, med);
  current.mouthFill = lerp(current.mouthFill, target.mouthFill, mouthFast);
  current.mouthX = lerp(current.mouthX, target.mouthX, med);
  current.mouthY = lerp(current.mouthY, target.mouthY, mouthFast);
  current.mouthTilt = lerp(current.mouthTilt, target.mouthTilt, med);

  current.wobbleAmp = 0;
  current.wobbleFreq = 0;

  current.sleepZAlpha = lerp(current.sleepZAlpha, target.sleepZAlpha, slow);
  current.thinkDotsAlpha =
    target.thinkDotsAlpha === 0
      ? 0
      : lerp(current.thinkDotsAlpha, target.thinkDotsAlpha, fast);
  current.sparkAlpha = lerp(current.sparkAlpha, target.sparkAlpha, slow);
}
