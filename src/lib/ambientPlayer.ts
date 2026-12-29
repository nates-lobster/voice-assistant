/**
 * Lightweight zero-dependency Web Audio API synthesizer for calming companion music.
 * Plays gentle piano chords, soft rain noise, ocean waves, or warm string pads
 * completely offline with zero external media URLs or autoplay breakage.
 */

export interface AmbientTrack {
  id: string;
  title: string;
  artist?: string;
  mood: string;
  description?: string;
  duration_s: number;
  audio_url?: string;
}

export const DEFAULT_AMBIENT_TRACKS: AmbientTrack[] = [
  {
    id: 'morning_piano',
    title: 'Morning Piano',
    artist: 'Calm Companion Audio',
    mood: 'piano',
    description: 'Soft, unhurried solo piano chords.',
    duration_s: 240,
  },
  {
    id: 'soft_rain',
    title: 'Windowpane Rain',
    artist: 'Calm Companion Audio',
    mood: 'rain',
    description: 'Gentle steady rain with warm low tones.',
    duration_s: 300,
  },
  {
    id: 'ocean_breeze',
    title: 'Quiet Tide',
    artist: 'Calm Companion Audio',
    mood: 'nature',
    description: 'Slow rolling waves and airy pads.',
    duration_s: 270,
  },
  {
    id: 'warm_strings',
    title: 'Afternoon Strings',
    artist: 'Calm Companion Audio',
    mood: 'calm',
    description: 'Mellow acoustic chords for relaxing or reading.',
    duration_s: 255,
  },
];

// Gentle pentatonic/major-7 chord progressions (Hz)
const PIANO_CHORDS: number[][] = [
  [261.63, 329.63, 392.0, 493.88], // Cmaj7
  [220.0, 261.63, 329.63, 392.0],  // Am7
  [174.61, 220.0, 261.63, 329.63], // Fmaj7
  [196.0, 246.94, 293.66, 392.0],  // G6
];

const STRING_CHORDS: number[][] = [
  [293.66, 369.99, 440.0], // D
  [246.94, 293.66, 369.99], // Bm
  [196.0, 246.94, 293.66], // G
  [220.0, 277.18, 329.63], // A
];

class AmbientAudioEngine {
  private ctx: AudioContext | null = null;
  private masterGain: GainNode | null = null;
  private loopTimer: number | null = null;
  private noiseSource: AudioBufferSourceNode | null = null;
  private padOscs: OscillatorNode[] = [];
  private activeMood: string | null = null;
  private volume = 0.35;
  private step = 0;

  private ensureContext(): AudioContext | null {
    if (typeof window === 'undefined') return null;
    if (!this.ctx) {
      const AudioCtx = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
      if (!AudioCtx) return null;
      this.ctx = new AudioCtx();
      this.masterGain = this.ctx.createGain();
      this.masterGain.gain.value = this.volume;
      this.masterGain.connect(this.ctx.destination);
    }
    if (this.ctx.state === 'suspended') {
      void this.ctx.resume().catch(() => {});
    }
    return this.ctx;
  }

  public setVolume(value: number): void {
    this.volume = Math.max(0, Math.min(1, value));
    if (this.masterGain && this.ctx) {
      this.masterGain.gain.setTargetAtTime(this.volume, this.ctx.currentTime, 0.08);
    }
  }

  public stop(): void {
    this.activeMood = null;
    if (this.loopTimer !== null) {
      window.clearInterval(this.loopTimer);
      this.loopTimer = null;
    }
    if (this.noiseSource) {
      try {
        this.noiseSource.stop();
        this.noiseSource.disconnect();
      } catch {
        // already stopped
      }
      this.noiseSource = null;
    }
    for (const osc of this.padOscs) {
      try {
        osc.stop();
        osc.disconnect();
      } catch {
        // already stopped
      }
    }
    this.padOscs = [];
  }

  public start(mood: string): void {
    const normalized = mood.toLowerCase();
    if (this.activeMood === normalized) return;
    this.stop();
    const ctx = this.ensureContext();
    if (!ctx || !this.masterGain) return;
    this.activeMood = normalized;
    this.step = 0;

    if (normalized === 'rain') {
      this.startNoiseBed(ctx, 680, 0.22);
      this.playChordPulse(ctx, [174.61, 261.63, 329.63], 3.8, 'sine', 0.045);
      this.loopTimer = window.setInterval(() => {
        if (this.activeMood !== 'rain' || !this.ctx) return;
        const chord = PIANO_CHORDS[this.step % PIANO_CHORDS.length];
        this.playChordPulse(this.ctx, chord.slice(0, 3), 4.6, 'sine', 0.04);
        this.step += 1;
      }, 5200);
      return;
    }

    if (normalized === 'nature' || normalized === 'ocean') {
      this.startOceanWaves(ctx);
      this.loopTimer = window.setInterval(() => {
        if (this.activeMood !== normalized || !this.ctx) return;
        const chord = PIANO_CHORDS[this.step % PIANO_CHORDS.length];
        this.playChordPulse(this.ctx, chord.slice(0, 2), 6.0, 'sine', 0.03);
        this.step += 1;
      }, 6800);
      return;
    }

    if (normalized === 'calm' || normalized === 'strings') {
      this.playChordPulse(ctx, STRING_CHORDS[0], 5.4, 'triangle', 0.055);
      this.step = 1;
      this.loopTimer = window.setInterval(() => {
        if (this.activeMood !== normalized || !this.ctx) return;
        const chord = STRING_CHORDS[this.step % STRING_CHORDS.length];
        this.playChordPulse(this.ctx, chord, 5.4, 'triangle', 0.055);
        this.step += 1;
      }, 4800);
      return;
    }

    // Default: morning piano gentle arpeggio
    this.playPianoBar(ctx, PIANO_CHORDS[0]);
    this.step = 1;
    this.loopTimer = window.setInterval(() => {
      if (this.activeMood !== normalized || !this.ctx) return;
      this.playPianoBar(this.ctx, PIANO_CHORDS[this.step % PIANO_CHORDS.length]);
      this.step += 1;
    }, 3600);
  }

  private playPianoBar(ctx: AudioContext, notes: number[]): void {
    notes.forEach((freq, idx) => {
      const startAt = ctx.currentTime + idx * 0.48;
      this.scheduleNote(ctx, freq, startAt, 2.8, 'sine', 0.14 - idx * 0.015);
    });
  }

  private playChordPulse(
    ctx: AudioContext,
    notes: number[],
    duration: number,
    type: OscillatorType,
    peakGain: number
  ): void {
    notes.forEach((freq) => {
      this.scheduleNote(ctx, freq, ctx.currentTime, duration, type, peakGain, 1.4);
    });
  }

  private scheduleNote(
    ctx: AudioContext,
    freq: number,
    startAt: number,
    duration: number,
    type: OscillatorType,
    peakGain: number,
    attack = 0.06
  ): void {
    if (!this.masterGain) return;
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = type;
    osc.frequency.setValueAtTime(freq, startAt);

    gain.gain.setValueAtTime(0.0001, startAt);
    gain.gain.linearRampToValueAtTime(peakGain, startAt + attack);
    gain.gain.exponentialRampToValueAtTime(0.0001, startAt + duration);

    osc.connect(gain);
    gain.connect(this.masterGain);
    osc.start(startAt);
    osc.stop(startAt + duration + 0.05);
  }

  private startNoiseBed(ctx: AudioContext, cutoffHz: number, level: number): void {
    if (!this.masterGain) return;
    const bufferSize = ctx.sampleRate * 3;
    const buffer = ctx.createBuffer(1, bufferSize, ctx.sampleRate);
    const data = buffer.getChannelData(0);
    let lastOut = 0;
    for (let i = 0; i < bufferSize; i++) {
      const white = Math.random() * 2 - 1;
      // Gentle pink/brown filtered rain texture
      lastOut = (lastOut + 0.04 * white) / 1.04;
      data[i] = lastOut * 2.4;
    }
    const source = ctx.createBufferSource();
    source.buffer = buffer;
    source.loop = true;

    const filter = ctx.createBiquadFilter();
    filter.type = 'lowpass';
    filter.frequency.value = cutoffHz;

    const gain = ctx.createGain();
    gain.gain.value = level;

    source.connect(filter);
    filter.connect(gain);
    gain.connect(this.masterGain);
    source.start();
    this.noiseSource = source;
  }

  private startOceanWaves(ctx: AudioContext): void {
    if (!this.masterGain) return;
    const bufferSize = ctx.sampleRate * 4;
    const buffer = ctx.createBuffer(1, bufferSize, ctx.sampleRate);
    const data = buffer.getChannelData(0);
    let lastOut = 0;
    for (let i = 0; i < bufferSize; i++) {
      const white = Math.random() * 2 - 1;
      lastOut = (lastOut + 0.025 * white) / 1.025;
      data[i] = lastOut * 2.8;
    }
    const source = ctx.createBufferSource();
    source.buffer = buffer;
    source.loop = true;

    const filter = ctx.createBiquadFilter();
    filter.type = 'lowpass';
    filter.frequency.value = 460;

    const gain = ctx.createGain();
    gain.gain.value = 0.24;

    // Slow LFO wave swell (~0.11 Hz)
    const lfo = ctx.createOscillator();
    const lfoGain = ctx.createGain();
    lfo.frequency.value = 0.11;
    lfoGain.gain.value = 0.14;
    lfo.connect(lfoGain);
    lfoGain.connect(gain.gain);
    lfo.start();

    source.connect(filter);
    filter.connect(gain);
    gain.connect(this.masterGain);
    source.start();

    this.noiseSource = source;
    this.padOscs = [lfo];
  }
}

export const ambientPlayer = new AmbientAudioEngine();
