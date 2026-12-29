import { useEffect, useRef } from 'react';
import {
  ANIMATION_VARIANTS,
  createBasePose,
  easePoseToward,
  lerp,
  resolveMascotPalette,
  sampleStatePose,
  type MascotColorTheme,
  type MascotPalette,
} from '../lib/mascotRig';
import type { SessionState } from '../types';

export interface JellyMascotProps {
  state: SessionState;
  scene?: string;
  size?: number;
  colorTheme?: MascotColorTheme | MascotPalette;
  variantIndex?: number;
  interactive?: boolean;
  ariaLabel?: string;
  onTap?: () => void;
  className?: string;
}

function lerpRgb(
  a: [number, number, number],
  b: [number, number, number],
  t: number
): [number, number, number] {
  return [lerp(a[0], b[0], t), lerp(a[1], b[1], t), lerp(a[2], b[2], t)];
}

function rgbStr(c: [number, number, number], alpha = 1): string {
  return `rgba(${Math.round(c[0])}, ${Math.round(c[1])}, ${Math.round(c[2])}, ${alpha})`;
}

/**
 * Draws a single continuous morphing eye that seamlessly blends between:
 * - Closed curved sleeping arc (`curve > 0, open -> 0`)
 * - Happy upward crescent (`curve < 0, open -> 0`)
 * - Tall pill (`w < h, open -> 1, curve -> 0`)
 * - Swollen round orb (`w ≈ h, open -> 1`)
 * - Wide expressive oval (`w > h, open -> 1`)
 * Zero hard cutoffs between expressions!
 */
function drawMorphEye(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  w: number,
  h: number,
  curve: number,
  open: number,
  tilt: number
) {
  ctx.save();
  ctx.translate(x, y);
  if (tilt) ctx.rotate(tilt);

  const clampedOpen = Math.max(0, Math.min(1, open));
  const halfW = Math.max(2, w / 2);
  const halfH = Math.max(2, h / 2);

  // Curved arc mode blends cleanly into filled pill/round shape via open factor.
  const arcWeight = Math.max(0, Math.min(1, 1 - clampedOpen));
  const fillWeight = Math.max(0, Math.min(1, clampedOpen * 1.15));

  if (fillWeight > 0.04) {
    // Draw rounded capsule / circle scaled vertically by openness.
    const effH = Math.max(w * 0.16, h * clampedOpen);
    const rx = halfW;
    const ry = Math.max(1.5, effH / 2);
    const r = Math.min(rx, ry);
    ctx.globalAlpha *= Math.min(1, fillWeight);
    ctx.beginPath();
    ctx.moveTo(-rx + r, -ry);
    ctx.lineTo(rx - r, -ry);
    ctx.quadraticCurveTo(rx, -ry, rx, -ry + r);
    ctx.lineTo(rx, ry - r);
    ctx.quadraticCurveTo(rx, ry, rx - r, ry);
    ctx.lineTo(-rx + r, ry);
    ctx.quadraticCurveTo(-rx, ry, -rx, ry - r);
    ctx.lineTo(-rx, -ry + r);
    ctx.quadraticCurveTo(-rx, -ry, -rx + r, -ry);
    ctx.closePath();
    ctx.fill();
  }

  if (arcWeight > 0.04) {
    const strokeW = Math.max(3, Math.min(halfW * 0.62, halfH * 0.65 + 4));
    const bow = curve * halfW * 0.72;
    ctx.globalAlpha = 1;
    ctx.lineWidth = strokeW;
    ctx.lineCap = 'round';
    ctx.beginPath();
    ctx.moveTo(-halfW, -bow * 0.25);
    ctx.quadraticCurveTo(0, bow * 0.95, halfW, -bow * 0.25);
    ctx.stroke();
  }

  ctx.restore();
}

/**
 * Draws a single continuous morphing mouth that smoothly blends between
 * line-stroke smiles and open capsule/oval speaking shapes.
 */
function drawMorphMouth(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  w: number,
  h: number,
  curve: number,
  fillAmt: number,
  tilt: number
) {
  ctx.save();
  ctx.translate(x, y);
  if (tilt) ctx.rotate(tilt);

  const halfW = Math.max(2, w / 2);
  const f = Math.max(0, Math.min(1, fillAmt));

  if (f > 0.08) {
    const effH = Math.max(3, h * f);
    const rx = halfW;
    const ry = effH / 2;
    const r = Math.min(rx, ry);
    ctx.save();
    ctx.globalAlpha *= f;
    // Soft deep teal inner cavity makes mouth articulation read clearly on bright jelly bodies.
    ctx.fillStyle = 'rgba(8, 32, 54, 0.72)';
    ctx.beginPath();
    ctx.moveTo(-rx + r, -ry);
    ctx.lineTo(rx - r, -ry);
    ctx.quadraticCurveTo(rx, -ry, rx, -ry + r);
    ctx.lineTo(rx, ry - r);
    ctx.quadraticCurveTo(rx, ry, rx - r, ry);
    ctx.lineTo(-rx + r, ry);
    ctx.quadraticCurveTo(-rx, ry, -rx, ry - r);
    ctx.lineTo(-rx, -ry + r);
    ctx.quadraticCurveTo(-rx, -ry, -rx + r, -ry);
    ctx.closePath();
    ctx.fill();
    // Subtle inner highlight lip so it still belongs to the glossy character.
    ctx.lineWidth = Math.max(1.8, rx * 0.14);
    ctx.strokeStyle = 'rgba(255, 255, 255, 0.55)';
    ctx.stroke();
    ctx.restore();
  }

  if (1 - f > 0.08) {
    const strokeAlpha = 1 - f;
    ctx.save();
    ctx.globalAlpha *= strokeAlpha;
    ctx.lineWidth = Math.max(2.6, w * 0.19);
    ctx.lineCap = 'round';
    const bow = curve * halfW * 0.65;
    ctx.beginPath();
    ctx.moveTo(-halfW, -bow * 0.2);
    ctx.quadraticCurveTo(0, bow, halfW, -bow * 0.2);
    ctx.stroke();
    ctx.restore();
  }

  ctx.restore();
}

export function JellyMascot({
  state,
  scene = 'active',
  size = 290,
  colorTheme = 'auto',
  variantIndex,
  interactive = true,
  ariaLabel,
  onTap,
  className = '',
}: JellyMascotProps) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const stateRef = useRef<SessionState>(state);
  const sceneRef = useRef<string>(scene);
  const colorThemeRef = useRef<MascotColorTheme | MascotPalette>(colorTheme);
  const variantOverrideRef = useRef<number | undefined>(variantIndex);
  const prevStateRef = useRef<SessionState>(state);
  const impulseQueueRef = useRef<Array<{ angle: number; force: number; hop?: number; sideKick?: number }>>([]);
  const pointerRef = useRef<{ x: number; y: number; active: boolean }>({
    x: 0,
    y: 0,
    active: false,
  });

  const wakeStartedRef = useRef<boolean>(false);

  useEffect(() => {
    if (prevStateRef.current !== state) {
      const wasSleeping = prevStateRef.current === 'idle' || prevStateRef.current === 'ended';
      if (wasSleeping && state !== 'idle' && state !== 'ended') {
        // Trigger slow organic wake-up sequence instead of a sudden jump.
        wakeStartedRef.current = true;
        impulseQueueRef.current.push({ angle: -Math.PI / 2, force: 3.2, hop: 0.14 });
      } else if (state === 'hearing') {
        impulseQueueRef.current.push({ angle: -Math.PI / 2, force: 5.8, hop: 0.34 });
      } else if (state === 'connecting') {
        wakeStartedRef.current = true;
        impulseQueueRef.current.push({ angle: -Math.PI / 2, force: 3.4, hop: 0.18 });
      } else if (state === 'processing') {
        impulseQueueRef.current.push({ angle: -Math.PI / 2, force: 4.0, hop: 0.2 });
      } else if (state === 'responding') {
        impulseQueueRef.current.push({ angle: -Math.PI / 2, force: 4.6, hop: 0.22 });
      } else if (state === 'paused' || state === 'idle') {
        impulseQueueRef.current.push({ angle: Math.PI / 2, force: -4.2, hop: 0 });
      } else {
        impulseQueueRef.current.push({ angle: -Math.PI / 2, force: 3.5, hop: 0.14 });
      }
      prevStateRef.current = state;
    }
    stateRef.current = state;
    sceneRef.current = scene;
    colorThemeRef.current = colorTheme;
    variantOverrideRef.current = variantIndex;
  }, [state, scene, colorTheme, variantIndex]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    const reducedMotion =
      typeof window !== 'undefined' &&
      window.matchMedia('(prefers-reduced-motion: reduce)').matches;

    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = Math.round(size * dpr);
    canvas.height = Math.round(size * dpr);

    const N = 28;
    const disp = new Float32Array(N);
    const vel = new Float32Array(N);

    const initPal = resolveMascotPalette(stateRef.current, colorThemeRef.current);
    let curLight: [number, number, number] = [...initPal.bodyLight];
    let curMid: [number, number, number] = [...initPal.bodyMid];
    let curDeep: [number, number, number] = [...initPal.bodyDeep];
    let curGlow: [number, number, number] = [...initPal.glow];

    const pose = createBasePose();
    // Snap initial pose without startup jump.
    const startTarget = sampleStatePose(stateRef.current, variantOverrideRef.current ?? 0, 0, reducedMotion);
    Object.assign(pose, startTarget);

    let gazeX = 0;
    let gazeY = 0;
    let targetGazeX = 0;
    let targetGazeY = 0;
    let nextGazeAt = 0.8;
    let blinkAmount = 0;
    let nextBlinkAt = 2.0;
    let blinkTimer = 0;
    let doubleBlinkPending = false;
    let autoVariant = 0;
    let nextVariantAt = 6.0;
    let lastObservedState: SessionState = stateRef.current;

    // Gravity vertical dynamics + horizontal momentum sway.
    let liftY = 0;
    let liftVy = 0;
    let impactSquash = 0;
    let impactVel = 0;
    let swayX = 0;
    let swayVx = 0;
    let nextEnergeticHopAt = 0.85;

    const zParticles = [
      { phase: 0.0, drift: 0 },
      { phase: 0.34, drift: 1.4 },
      { phase: 0.67, drift: 2.8 },
    ];
    const sparkParticles = [
      { angle: -2.2, phase: 0.0 },
      { angle: -1.57, phase: 0.33 },
      { angle: -0.95, phase: 0.66 },
    ];

    let rafId = 0;
    let lastTime = performance.now();
    let elapsed = 0;
    let wakeProgress = stateRef.current === 'idle' ? 0 : 1;
    let wakeRipple = 0;

    const baseR = size * 0.34;
    const cx0 = size / 2;
    const floorY = size * 0.85;
    const gravity = size * 5.2;

    const renderFrame = (now: number) => {
      const dt = Math.min(0.045, Math.max(0.001, (now - lastTime) / 1000));
      lastTime = now;
      if (!reducedMotion) elapsed += dt;

      const activeState = stateRef.current;
      const activeScene = sceneRef.current;
      const isNeutral = activeScene === 'assessment_neutral';

      if (activeState !== lastObservedState) {
        autoVariant = 0;
        const list = ANIMATION_VARIANTS[activeState] ?? ANIMATION_VARIANTS.idle;
        nextVariantAt = elapsed + list[0].durationS;
        // Delay next periodic hop so it never stacks onto a state-transition lift.
        nextEnergeticHopAt = elapsed + 1.25;
        lastObservedState = activeState;
      } else if (variantOverrideRef.current === undefined && elapsed >= nextVariantAt) {
        const list = ANIMATION_VARIANTS[activeState] ?? ANIMATION_VARIANTS.idle;
        autoVariant = (autoVariant + 1) % list.length;
        nextVariantAt = elapsed + list[autoVariant].durationS;
      }

      const activeVariant = variantOverrideRef.current ?? autoVariant;

      if (wakeStartedRef.current) {
        wakeStartedRef.current = false;
        wakeProgress = 0;
        wakeRipple = 1;
      }
      if (activeState === 'idle') {
        wakeProgress = Math.max(0, wakeProgress - dt * 1.4);
      } else if (activeState === 'connecting') {
        wakeProgress = Math.min(1, wakeProgress + dt / 2.2);
      } else {
        wakeProgress = Math.min(1, wakeProgress + dt / 1.4);
      }
      if (wakeRipple > 0) wakeRipple = Math.max(0, wakeRipple - dt * 0.55);

      // Slow organic color shift keeps avatar identity cohesive across states.
      const targetPal = resolveMascotPalette(activeState, colorThemeRef.current);
      const colorSpeed = reducedMotion ? 1 : Math.min(1, dt * 1.15);
      curLight = lerpRgb(curLight, targetPal.bodyLight, colorSpeed);
      curMid = lerpRgb(curMid, targetPal.bodyMid, colorSpeed);
      curDeep = lerpRgb(curDeep, targetPal.bodyDeep, colorSpeed);
      curGlow = lerpRgb(curGlow, targetPal.glow, colorSpeed);

      // Sample continuous target pose and ease smoothly (zero cuts between any two states).
      const targetPose = sampleStatePose(
        activeState,
        activeVariant,
        elapsed,
        reducedMotion,
        wakeProgress
      );
      easePoseToward(pose, targetPose, dt, reducedMotion);

      // Apply queued hop/poke/state impulses smoothly.
      while (impulseQueueRef.current.length > 0) {
        const imp = impulseQueueRef.current.shift()!;
        if (!reducedMotion && imp.hop && imp.hop > 0) {
          liftVy = Math.max(liftVy, size * 0.88 * imp.hop);
          impactSquash -= 0.08 * imp.hop;
        }
        if (!reducedMotion && imp.sideKick) {
          swayVx += size * imp.sideKick * 1.1;
        }
        for (let i = 0; i < N; i++) {
          const theta = (i / N) * Math.PI * 2;
          const diff = Math.cos(theta - imp.angle);
          if (diff > -0.2) {
            vel[i] += diff * imp.force * 1.1;
          } else {
            vel[i] -= Math.abs(diff) * imp.force * 0.35;
          }
        }
      }

      // Gentle rhythmic state bounces (never stacking mid-air).
      if (!reducedMotion && !isNeutral && elapsed >= nextEnergeticHopAt) {
        if (activeState === 'responding' && liftY <= 1 && Math.abs(liftVy) < size * 0.05) {
          liftVy = size * (0.36 + Math.random() * 0.14);
          nextEnergeticHopAt = elapsed + 0.62 + Math.random() * 0.3;
        } else if (activeState === 'processing' && liftY <= 1 && Math.abs(liftVy) < size * 0.05) {
          liftVy = size * (0.24 + Math.random() * 0.08);
          nextEnergeticHopAt = elapsed + 1.05 + Math.random() * 0.35;
        } else if (activeState === 'connecting' && wakeProgress > 0.78 && liftY <= 1 && Math.abs(liftVy) < size * 0.05) {
          liftVy = size * 0.24;
          nextEnergeticHopAt = elapsed + 1.9;
        } else if (activeState === 'hearing' && liftY <= 1 && Math.abs(liftVy) < size * 0.05) {
          liftVy = size * 0.28;
          nextEnergeticHopAt = elapsed + 1.8;
        } else if (activeState === 'listening' && liftY <= 1 && Math.abs(liftVy) < size * 0.05) {
          liftVy = size * 0.12;
          nextEnergeticHopAt = elapsed + 3.4 + Math.random() * 1.4;
        } else {
          nextEnergeticHopAt = elapsed + 0.6;
        }
      }

      // Gravity integration + softly damped elastic floor landing.
      if (!reducedMotion) {
        liftVy -= gravity * dt;
        liftY += liftVy * dt;
        if (liftY < 0) {
          const impactSpeed = Math.abs(liftVy);
          liftY = 0;
          if (impactSpeed > size * 0.34) {
            const strength = Math.min(0.8, impactSpeed / (size * 1.7));
            impactVel += strength * 4.2;
            for (let i = 0; i < N; i++) {
              const theta = (i / N) * Math.PI * 2;
              const sideFactor = Math.abs(Math.cos(theta));
              const bottomFactor = Math.max(0, Math.sin(theta));
              vel[i] += (sideFactor * 14 - bottomFactor * 10) * strength;
            }
            liftVy = impactSpeed * 0.18;
          } else {
            liftVy = 0;
          }
        }
        const sqForce = -105 * impactSquash - 14.5 * impactVel;
        impactVel += sqForce * dt;
        impactSquash = Math.max(-0.16, Math.min(0.2, impactSquash + impactVel * dt));

        // Soft horizontal momentum spring when looking around.
        const swayTarget = gazeX * size * 0.022;
        swayVx += (-65 * (swayX - swayTarget) - 12.5 * swayVx) * dt;
        swayX += swayVx * dt;

        // Smooth radial jelly spring-mass ring wobble.
        const k = 92;
        const damp = 9.8;
        const neighborK = 48;
        for (let i = 0; i < N; i++) {
          const theta = (i / N) * Math.PI * 2;
          const wave =
            Math.sin(elapsed * pose.wobbleFreq + theta * 2) * (size * pose.wobbleAmp * 0.8) +
            Math.cos(elapsed * (pose.wobbleFreq * 0.68) - theta * 3) * (size * pose.wobbleAmp * 0.45);
          const prev = disp[(i - 1 + N) % N];
          const next = disp[(i + 1) % N];
          vel[i] += (-k * (disp[i] - wave) + neighborK * (prev + next - 2 * disp[i]) - damp * vel[i]) * dt;
        }
        for (let i = 0; i < N; i++) disp[i] += vel[i] * dt;
      } else {
        liftY = 0;
        liftVy = 0;
        impactSquash = 0;
        swayX = 0;
        disp.fill(0);
      }

      // Dynamic wide look-around gaze range!
      const ptr = pointerRef.current;
      if (activeState === 'idle') {
        targetGazeX = 0;
        targetGazeY = 0.24;
      } else if (activeState === 'paused') {
        targetGazeX = Math.sin(elapsed * 0.45) * 0.16;
        targetGazeY = 0.22;
      } else if (isNeutral) {
        targetGazeX = Math.sin(elapsed * 0.5) * 0.16;
        targetGazeY = 0;
      } else if (ptr.active) {
        targetGazeX = Math.max(-1, Math.min(1, ptr.x));
        targetGazeY = Math.max(-0.9, Math.min(0.9, ptr.y));
      } else if (activeState === 'processing') {
        if (elapsed >= nextGazeAt) {
          targetGazeX = (Math.random() > 0.5 ? 1 : -1) * (0.55 + Math.random() * 0.42);
          targetGazeY = -0.58 + Math.random() * 0.35;
          nextGazeAt = elapsed + 0.62 + Math.random() * 0.72;
        }
      } else if (elapsed >= nextGazeAt) {
        // Active playful look-around across the full orb face!
        targetGazeX = (Math.random() * 2 - 1) * 0.92;
        targetGazeY = (Math.random() * 2 - 1) * 0.52;
        nextGazeAt = elapsed + 0.95 + Math.random() * 1.45;
      }

      const gazeEase = reducedMotion ? 1 : Math.min(1, dt * 8.2);
      gazeX = lerp(gazeX, targetGazeX, gazeEase);
      gazeY = lerp(gazeY, targetGazeY, gazeEase);

      // Lively natural blinks (with occasional cute double-blink!).
      if (!reducedMotion && activeState !== 'idle' && activeState !== 'ended') {
        if (blinkTimer > 0) {
          blinkTimer = Math.max(0, blinkTimer - dt);
          blinkAmount = Math.sin((blinkTimer / 0.15) * Math.PI);
          if (blinkTimer === 0 && doubleBlinkPending) {
            doubleBlinkPending = false;
            blinkTimer = 0.14;
          }
        } else {
          blinkAmount = 0;
          if (elapsed >= nextBlinkAt) {
            blinkTimer = 0.15;
            doubleBlinkPending = Math.random() < 0.24;
            nextBlinkAt = elapsed + 1.85 + Math.random() * 2.4;
          }
        }
      } else {
        blinkAmount = 0;
      }

      // Compute final squashed/stretched body transform.
      const airStretch = reducedMotion
        ? 0
        : Math.max(-0.16, Math.min(0.16, Math.abs(liftVy) / (size * 4.8)));
      const effSx = pose.scaleX + impactSquash * 0.88 - airStretch * 0.45;
      const effSy = Math.max(0.54, pose.scaleY - impactSquash * 0.74 + airStretch * 0.65);
      const airborneFactor = Math.max(0, 1 - liftY / (baseR * 0.85));
      const groundedFlat = pose.flatBottom * airborneFactor;

      const cx = cx0 + swayX;
      const cy = floorY - liftY - baseR * effSy * (1 - groundedFlat * 0.14);

      ctx.save();
      ctx.scale(dpr, dpr);
      ctx.clearRect(0, 0, size, size);

      // Ambient halo colored by the unified ocean-teal identity palette.
      const haloBoost =
        activeState === 'idle' ? 0.14 : activeState === 'responding' || activeState === 'hearing' ? 0.34 : 0.26;
      const haloGrad = ctx.createRadialGradient(cx, cy, baseR * 0.35, cx, cy, baseR * 1.56);
      haloGrad.addColorStop(0, rgbStr(curGlow, haloBoost));
      haloGrad.addColorStop(0.58, rgbStr(curGlow, haloBoost * 0.36));
      haloGrad.addColorStop(1, rgbStr(curGlow, 0));
      ctx.fillStyle = haloGrad;
      ctx.beginPath();
      ctx.arc(cx, cy, baseR * 1.56, 0, Math.PI * 2);
      ctx.fill();

      // Gentle expanding aura rings & orbiting thinking arc convey state without text labels.
      if (!reducedMotion && (wakeRipple > 0.02 || activeState === 'hearing' || activeState === 'responding' || activeState === 'processing')) {
        if (wakeRipple > 0.02) {
          const rProg = 1 - wakeRipple;
          ctx.save();
          ctx.beginPath();
          ctx.arc(cx, cy, baseR * (0.98 + rProg * 0.56), 0, Math.PI * 2);
          ctx.strokeStyle = rgbStr(curLight, wakeRipple * 0.42);
          ctx.lineWidth = 2.5;
          ctx.stroke();
          ctx.restore();
        }
        if (activeState === 'processing') {
          const orbitR = baseR * 1.24;
          const headAngle = elapsed * 2.9;
          ctx.save();
          // Subtle base ring track
          ctx.beginPath();
          ctx.arc(cx, cy, orbitR, 0, Math.PI * 2);
          ctx.strokeStyle = rgbStr(curLight, 0.14);
          ctx.lineWidth = 3;
          ctx.stroke();
          // Smooth spinning thinking arc
          ctx.beginPath();
          ctx.arc(cx, cy, orbitR, headAngle, headAngle + Math.PI * 0.62);
          ctx.strokeStyle = rgbStr(curLight, 0.72);
          ctx.lineWidth = 4.5;
          ctx.lineCap = 'round';
          ctx.stroke();
          // Orbiting luminous bead at arc tip
          const beadX = cx + Math.cos(headAngle + Math.PI * 0.62) * orbitR;
          const beadY = cy + Math.sin(headAngle + Math.PI * 0.62) * orbitR;
          ctx.beginPath();
          ctx.arc(beadX, beadY, Math.max(4, baseR * 0.055), 0, Math.PI * 2);
          ctx.fillStyle = 'rgba(255, 255, 255, 0.92)';
          ctx.fill();
          ctx.restore();
        }
        if (activeState === 'hearing' || activeState === 'responding') {
          const rate = activeState === 'responding' ? 1.3 : 0.72;
          for (let k = 0; k < 2; k++) {
            const p = ((elapsed * rate + k * 0.5) % 1 + 1) % 1;
            ctx.save();
            ctx.beginPath();
            ctx.arc(cx, cy, baseR * (1.02 + p * 0.44), 0, Math.PI * 2);
            ctx.strokeStyle = rgbStr(curLight, Math.sin(p * Math.PI) * 0.28);
            ctx.lineWidth = 2.4;
            ctx.stroke();
            ctx.restore();
          }
        }
      }

      // Ground contact shadow shrinking smoothly with height.
      const shadowScale = Math.max(0.38, 1 - liftY / (size * 0.85));
      const shadowAlpha = Math.max(0.14, 0.5 - liftY / (size * 0.75));
      const shadowGrad = ctx.createRadialGradient(
        cx,
        floorY + 2,
        2,
        cx,
        floorY + 2,
        baseR * effSx * 0.94 * shadowScale
      );
      shadowGrad.addColorStop(0, `rgba(2, 6, 23, ${shadowAlpha.toFixed(3)})`);
      shadowGrad.addColorStop(1, 'rgba(2, 6, 23, 0)');
      ctx.fillStyle = shadowGrad;
      ctx.beginPath();
      ctx.ellipse(
        cx,
        floorY + 2,
        baseR * effSx * 0.94 * shadowScale,
        baseR * 0.13 * shadowScale,
        0,
        0,
        Math.PI * 2
      );
      ctx.fill();

      // Build gravity-sagged spring-mass contour points with horizontal lean.
      const pts: Array<{ x: number; y: number }> = [];
      for (let i = 0; i < N; i++) {
        const theta = (i / N) * Math.PI * 2;
        const sinT = Math.sin(theta);
        const cosT = Math.cos(theta);
        const r = baseR + disp[i];
        const lowerSag = sinT > 0 ? sinT * groundedFlat : 0;
        const upperLean = sinT < 0 ? -sinT * (pose.leanX + gazeX * 0.045) * baseR * 0.9 : 0;

        const x = cx + cosT * r * effSx * (1 + lowerSag * 0.18) + upperLean;
        let y = cy + sinT * r * effSy;

        if (sinT > 0 && groundedFlat > 0.01) {
          const cf = floorY - liftY;
          y = lerp(y, Math.min(y, cf), Math.pow(sinT, 1.45) * groundedFlat * 0.88);
          if (y > cf) y = cf;
        }
        pts.push({ x, y });
      }

      const drawBlobPath = () => {
        ctx.beginPath();
        const last = pts[N - 1];
        const first = pts[0];
        ctx.moveTo((last.x + first.x) / 2, (last.y + first.y) / 2);
        for (let i = 0; i < N; i++) {
          const cur = pts[i];
          const nxt = pts[(i + 1) % N];
          ctx.quadraticCurveTo(cur.x, cur.y, (cur.x + nxt.x) / 2, (cur.y + nxt.y) / 2);
        }
        ctx.closePath();
      };

      // Translucent jelly volume fill.
      drawBlobPath();
      const bodyGrad = ctx.createRadialGradient(
        cx - baseR * 0.28 * effSx,
        cy - baseR * 0.34 * effSy,
        baseR * 0.06,
        cx + baseR * 0.08,
        cy + baseR * 0.18,
        baseR * Math.max(effSx, effSy) * 1.2
      );
      bodyGrad.addColorStop(0, rgbStr(curLight, 0.96));
      bodyGrad.addColorStop(0.54, rgbStr(curMid, 0.93));
      bodyGrad.addColorStop(1, rgbStr(curDeep, 0.97));
      ctx.fillStyle = bodyGrad;
      ctx.fill();

      ctx.save();
      drawBlobPath();
      ctx.clip();

      // Glossy specular jelly highlights.
      ctx.beginPath();
      ctx.ellipse(
        cx - baseR * 0.34 * effSx,
        cy - baseR * 0.42 * effSy,
        baseR * 0.28 * effSx,
        baseR * 0.12 * effSy,
        -0.52,
        0,
        Math.PI * 2
      );
      ctx.fillStyle = 'rgba(255, 255, 255, 0.26)';
      ctx.fill();

      ctx.beginPath();
      ctx.arc(cx - baseR * 0.09 * effSx, cy - baseR * 0.54 * effSy, baseR * 0.045, 0, Math.PI * 2);
      ctx.fillStyle = 'rgba(255, 255, 255, 0.24)';
      ctx.fill();

      // Subsurface caustic glow near base.
      const caustic = ctx.createRadialGradient(
        cx,
        floorY - liftY - baseR * 0.06,
        baseR * 0.08,
        cx,
        floorY - liftY - baseR * 0.18,
        baseR * 0.85 * effSx
      );
      caustic.addColorStop(0, rgbStr(curLight, 0.32));
      caustic.addColorStop(1, rgbStr(curLight, 0));
      ctx.fillStyle = caustic;
      ctx.fillRect(cx - baseR * 1.4, cy - baseR * 0.2, baseR * 2.8, baseR * 1.6);

      // Pseudo-3D spherical wrap for expressive wide-range look-around!
      const lookSpanX = baseR * 0.38;
      const lookSpanY = baseR * 0.23;
      const faceCx = cx + gazeX * lookSpanX + pose.leanX * baseR * 0.3;
      const faceCy = cy + pose.faceY * baseR * effSy + gazeY * lookSpanY;
      const spacing = baseR * pose.eyeSpread * Math.min(1.14, effSx) * (1 - Math.abs(gazeX) * 0.12);

      // Far-eye subtle foreshortening when turning head far left or right.
      const perspL = 1 - Math.max(0, -gazeX) * 0.22;
      const perspR = 1 - Math.max(0, gazeX) * 0.22;

      const blinkFactor = 1 - blinkAmount * 0.92;
      ctx.fillStyle = targetPal.feature;
      ctx.strokeStyle = targetPal.feature;
      ctx.lineCap = 'round';
      ctx.lineJoin = 'round';

      drawMorphEye(
        ctx,
        faceCx - spacing,
        faceCy,
        baseR * pose.eyeWL * perspL,
        baseR * pose.eyeHL,
        pose.eyeCurveL,
        pose.eyeOpenL * blinkFactor,
        pose.eyeTiltL + gazeX * 0.08
      );
      drawMorphEye(
        ctx,
        faceCx + spacing,
        faceCy,
        baseR * pose.eyeWR * perspR,
        baseR * pose.eyeHR,
        pose.eyeCurveR,
        pose.eyeOpenR * blinkFactor,
        pose.eyeTiltR + gazeX * 0.08
      );

      // Continuous morphing mouth.
      drawMorphMouth(
        ctx,
        faceCx + pose.mouthX * baseR,
        faceCy + pose.mouthY * baseR * effSy,
        baseR * pose.mouthW,
        baseR * pose.mouthH,
        pose.mouthCurve,
        pose.mouthFill,
        pose.mouthTilt
      );

      ctx.restore();

      // Subtle glossy rim stroke.
      drawBlobPath();
      ctx.strokeStyle = 'rgba(255, 255, 255, 0.18)';
      ctx.lineWidth = 1.5;
      ctx.stroke();

      // Smoothly faded sleeping 'z' wisps.
      if (pose.sleepZAlpha > 0.03 && !reducedMotion) {
        ctx.save();
        ctx.font = `600 ${Math.round(baseR * 0.23)}px system-ui, -apple-system, sans-serif`;
        ctx.textAlign = 'center';
        ctx.textBaseline = 'middle';
        for (const p of zParticles) {
          const prog = (((elapsed * 0.27 + p.phase) % 1) + 1) % 1;
          const alpha = Math.sin(prog * Math.PI) * 0.58 * pose.sleepZAlpha;
          const zx = cx + baseR * 0.72 + Math.sin(prog * Math.PI * 2 + p.drift) * 6 + prog * 18;
          const zy = cy - baseR * 0.42 - prog * baseR * 0.78;
          const zScale = 0.72 + prog * 0.46;
          ctx.save();
          ctx.translate(zx, zy);
          ctx.scale(zScale, zScale);
          ctx.fillStyle = `rgba(226, 232, 240, ${alpha.toFixed(3)})`;
          ctx.fillText('z', 0, 0);
          ctx.restore();
        }
        ctx.restore();
      }

      // High-contrast bouncing thought bubbles clearly signal active thinking.
      if (pose.thinkDotsAlpha > 0.03 && !reducedMotion) {
        const dotBaseX = cx + baseR * 0.56;
        const dotBaseY = cy - baseR * 0.78;
        for (let i = 0; i < 3; i++) {
          const wave = Math.sin(elapsed * 5.8 - i * 0.9);
          const r = baseR * (0.068 + i * 0.026);
          const alpha = (0.55 + (wave * 0.5 + 0.5) * 0.45) * pose.thinkDotsAlpha;
          ctx.save();
          ctx.fillStyle = rgbStr(curLight, alpha);
          ctx.shadowColor = rgbStr(curGlow, 0.55 * pose.thinkDotsAlpha);
          ctx.shadowBlur = 10;
          ctx.beginPath();
          ctx.arc(
            dotBaseX + i * baseR * 0.2,
            dotBaseY - i * baseR * 0.14 + wave * 6.5,
            r,
            0,
            Math.PI * 2
          );
          ctx.fill();
          ctx.restore();
        }
      }

      // Smoothly faded playful energy sparks (wake, delight, excited chatter).
      if (pose.sparkAlpha > 0.04 && !reducedMotion) {
        for (const sp of sparkParticles) {
          const prog = (((elapsed * 0.85 + sp.phase) % 1) + 1) % 1;
          const dist = baseR * (1.05 + prog * 0.36);
          const sx = cx + Math.cos(sp.angle) * dist;
          const sy = cy + Math.sin(sp.angle) * dist;
          const alpha = Math.sin(prog * Math.PI) * 0.62 * pose.sparkAlpha;
          ctx.fillStyle = rgbStr(curLight, alpha);
          ctx.beginPath();
          ctx.arc(sx, sy, baseR * (0.038 * (1 - prog * 0.5)), 0, Math.PI * 2);
          ctx.fill();
        }
      }

      ctx.restore();
      rafId = requestAnimationFrame(renderFrame);
    };

    rafId = requestAnimationFrame(renderFrame);
    return () => cancelAnimationFrame(rafId);
  }, [size]);

  const handlePointerMove = (e: React.PointerEvent<HTMLCanvasElement>) => {
    const rect = e.currentTarget.getBoundingClientRect();
    const nx = ((e.clientX - rect.left) / rect.width - 0.5) * 2;
    const ny = ((e.clientY - rect.top) / rect.height - 0.5) * 2;
    pointerRef.current = { x: nx, y: ny, active: true };
  };

  const handlePointerLeave = () => {
    pointerRef.current = { x: 0, y: 0, active: false };
  };

  const triggerTap = (dx = 0, dy = -1) => {
    impulseQueueRef.current.push({
      angle: Math.atan2(dy, dx),
      force: -12,
      hop: stateRef.current === 'idle' ? 0.65 : 0.45,
    });
    if (onTap) onTap();
  };

  const handlePointerDown = (e: React.PointerEvent<HTMLCanvasElement>) => {
    const rect = e.currentTarget.getBoundingClientRect();
    const dx = e.clientX - (rect.left + rect.width / 2);
    const dy = e.clientY - (rect.top + rect.height / 2);
    triggerTap(dx, dy);
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLCanvasElement>) => {
    if (!interactive) return;
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault();
      triggerTap();
    }
  };

  return (
    <canvas
      ref={canvasRef}
      style={{ width: size, height: size }}
      tabIndex={interactive ? 0 : -1}
      onPointerMove={handlePointerMove}
      onPointerLeave={handlePointerLeave}
      onPointerDown={handlePointerDown}
      onKeyDown={handleKeyDown}
      role={interactive ? 'button' : 'img'}
      aria-label={ariaLabel ?? `Companion mascot, ${state}`}
      className={`select-none touch-none rounded-full focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-sky-300/70 ${
        interactive ? 'cursor-pointer' : ''
      } ${className}`}
    />
  );
}
