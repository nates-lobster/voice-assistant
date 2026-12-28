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

export const MASCOT_STATE_PALETTES: Record<SessionState, MascotPalette> = {
  idle: {
    id: 'idle',
    label: 'Sleep Slate',
    bodyLight: [120, 138, 164],
    bodyMid: [58, 74, 96],
    bodyDeep: [30, 41, 59],
    glow: [100, 116, 139],
    feature: 'rgba(226, 232, 240, 0.8)',
    ambientGlow: 'rgba(100, 116, 139, 0.14)',
  },
  connecting: {
    id: 'connecting',
    label: 'Sky',
    bodyLight: [125, 211, 252],
    bodyMid: [14, 165, 233],
    bodyDeep: [12, 74, 110],
    glow: [56, 189, 248],
    feature: 'rgba(248, 250, 252, 0.98)',
    ambientGlow: 'rgba(56, 189, 248, 0.20)',
  },
  listening: MASCOT_COLOR_THEMES.sage,
  hearing: {
    id: 'hearing',
    label: 'Teal',
    bodyLight: [94, 234, 212],
    bodyMid: [20, 184, 166],
    bodyDeep: [17, 94, 89],
    glow: [45, 212, 191],
    feature: 'rgba(255, 255, 255, 0.98)',
    ambientGlow: 'rgba(45, 212, 191, 0.22)',
  },
  processing: MASCOT_COLOR_THEMES.amber,
  responding: MASCOT_COLOR_THEMES.ocean,
  paused: MASCOT_COLOR_THEMES.slate,
  ended: {
    id: 'ended',
    label: 'Seafoam Slate',
    bodyLight: [148, 197, 204],
    bodyMid: [51, 92, 103],
    bodyDeep: [23, 37, 54],
    glow: [100, 149, 163],
    feature: 'rgba(241, 245, 249, 0.94)',
    ambientGlow: 'rgba(100, 149, 163, 0.16)',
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
    wobbleAmp: 0.008,
    wobbleFreq: 2.2,
    sleepZAlpha: 0,
    thinkDotsAlpha: 0,
    sparkAlpha: 0,
  };
}

export function lerp(a: number, b: number, t: number): number {
  return a + (b - a) * t;
}

export function sampleStatePose(
  state: SessionState,
  variantIndex: number,
  t: number,
  reducedMotion: boolean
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
    p.wobbleAmp = 0.005;
    p.wobbleFreq = 1.1;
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
    const bounce = s(4.2);
    p.scaleX = 0.96 + bounce * 0.045;
    p.scaleY = 1.05 - bounce * 0.045;
    p.flatBottom = 0.2;
    p.eyeWL = 0.24;
    p.eyeWR = 0.24;
    p.eyeHL = 0.36;
    p.eyeHR = 0.36;
    p.mouthW = 0.15;
    p.mouthH = 0.1;
    p.mouthFill = 0.55;
    p.mouthCurve = 0.65;
    p.wobbleAmp = 0.015;
    p.wobbleFreq = 4.6;
    p.sparkAlpha = reducedMotion ? 0 : 0.75;

    if (v.id === 'stretch_pop') {
      p.scaleX = 0.92;
      p.scaleY = 1.12;
      p.eyeWL = 0.28;
      p.eyeWR = 0.28;
      p.eyeHL = 0.3;
      p.eyeHR = 0.3;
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
    p.wobbleAmp = 0.009;
    p.wobbleFreq = 2.4;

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
    p.wobbleAmp = 0.014;
    p.wobbleFreq = 4.9;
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
    const tp = s(3.2);
    p.scaleX = 1.03 + tp * 0.05;
    p.scaleY = 0.97 - tp * 0.045;
    p.flatBottom = 0.28;
    p.eyeWL = 0.21;
    p.eyeWR = 0.25;
    p.eyeHL = 0.24;
    p.eyeHR = 0.36;
    p.eyeTiltL = 0.14;
    p.eyeTiltR = -0.06;
    p.mouthW = 0.13;
    p.mouthH = 0.058;
    p.mouthFill = 0.85;
    p.mouthX = s(1.1) * 0.08;
    p.mouthTilt = -0.1;
    p.wobbleAmp = 0.017;
    p.wobbleFreq = 3.5;
    p.thinkDotsAlpha = reducedMotion ? 0 : 1;

    if (v.id === 'side_scan') {
      p.leanX = s(2.0) * 0.095;
      p.eyeWL = 0.23;
      p.eyeWR = 0.23;
      p.eyeHL = 0.25;
      p.eyeHR = 0.25;
    } else if (v.id === 'idea_bounce') {
      const pop = Math.max(0, c(3.6));
      p.eyeWL = 0.26 + pop * 0.05;
      p.eyeWR = 0.26 + pop * 0.05;
      p.eyeHL = 0.28 + pop * 0.04;
      p.eyeHR = 0.28 + pop * 0.04;
      p.sparkAlpha = pop * 0.85;
    }
    return p;
  }

  if (state === 'responding') {
    const syllA = Math.max(0, Math.sin(t * 10.6));
    const syllB = Math.max(0, Math.sin(t * 6.1 + 1.1));
    const env = 0.48 + 0.52 * Math.sin(t * 2.6);
    const talk = reducedMotion ? 0.55 : Math.min(1, (syllA * 0.7 + syllB * 0.52) * env);

    p.scaleX = 0.96 - talk * 0.045;
    p.scaleY = 1.04 + talk * 0.07;
    p.flatBottom = 0.16;
    p.leanX = s(2.3) * 0.06;
    p.eyeWL = 0.22 + (1 - talk) * 0.04;
    p.eyeWR = 0.22 + (1 - talk) * 0.04;
    p.eyeHL = 0.32 - talk * 0.05;
    p.eyeHR = 0.32 - talk * 0.05;
    p.mouthW = 0.18 + talk * 0.15;
    p.mouthH = 0.06 + talk * 0.16;
    p.mouthFill = 1;
    p.mouthCurve = 0.35;
    p.mouthY = 0.28;
    p.wobbleAmp = 0.016;
    p.wobbleFreq = 7.4;

    if (v.id === 'warm_story') {
      p.eyeCurveL = -0.2;
      p.eyeCurveR = -0.2;
      p.leanX = s(1.6) * 0.075;
    } else if (v.id === 'excited_hop') {
      p.eyeWL = 0.29;
      p.eyeWR = 0.29;
      p.eyeHL = 0.3;
      p.eyeHR = 0.3;
      p.sparkAlpha = reducedMotion ? 0 : 0.45 + talk * 0.45;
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
    p.mouthFill = 0.8;
    p.mouthCurve = 0;
    p.wobbleAmp = 0.004;
    p.wobbleFreq = 1.2;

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
  const slow = reducedMotion ? 1 : Math.min(1, dt * 4.8);
  const med = reducedMotion ? 1 : Math.min(1, dt * 7.0);
  const fast = reducedMotion ? 1 : Math.min(1, dt * 13.0);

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

  current.mouthW = lerp(current.mouthW, target.mouthW, fast);
  current.mouthH = lerp(current.mouthH, target.mouthH, fast);
  current.mouthCurve = lerp(current.mouthCurve, target.mouthCurve, med);
  current.mouthFill = lerp(current.mouthFill, target.mouthFill, fast);
  current.mouthX = lerp(current.mouthX, target.mouthX, med);
  current.mouthY = lerp(current.mouthY, target.mouthY, med);
  current.mouthTilt = lerp(current.mouthTilt, target.mouthTilt, med);

  current.wobbleAmp = lerp(current.wobbleAmp, target.wobbleAmp, slow);
  current.wobbleFreq = lerp(current.wobbleFreq, target.wobbleFreq, slow);

  current.sleepZAlpha = lerp(current.sleepZAlpha, target.sleepZAlpha, slow);
  current.thinkDotsAlpha = lerp(current.thinkDotsAlpha, target.thinkDotsAlpha, slow);
  current.sparkAlpha = lerp(current.sparkAlpha, target.sparkAlpha, slow);
}
