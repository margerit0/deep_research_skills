"""
Original Minimal Ambient Electronica Soundtrack & Synced UI Sound Design
for Deep Research Agent · 星图工作台 v9 (60.0s, 48kHz Stereo 16-bit PCM).
"""

import os
import wave
import numpy as np

SR = 48000
DURATION = 60.0
N = int(SR * DURATION)


def midi_to_hz(m: float) -> float:
    return 440.0 * (2.0 ** ((m - 69.0) / 12.0))


def add_stereo(buf: np.ndarray, sig: np.ndarray, start_s: float, pan: float = 0.0, gain: float = 1.0):
    i0 = int(start_s * SR)
    if i0 >= N or i0 + len(sig) <= 0:
        return
    src_start = max(0, -i0)
    dst_start = max(0, i0)
    length = min(len(sig) - src_start, N - dst_start)
    if length <= 0:
        return
    seg = sig[src_start : src_start + length] * gain
    # Equal-power pan (-1 left .. +1 right)
    ang = (pan + 1.0) * 0.25 * np.pi
    buf[dst_start : dst_start + length, 0] += seg * np.cos(ang)
    buf[dst_start : dst_start + length, 1] += seg * np.sin(ang)


def warm_pad_note(freq: float, dur: float) -> np.ndarray:
    n = int(dur * SR)
    t = np.arange(n, dtype=np.float64) / SR
    # Smooth FM Rhodes / glass pad harmonics with gentle chorus detune
    det1 = np.sin(2 * np.pi * freq * 1.0018 * t)
    det2 = np.sin(2 * np.pi * freq * 0.9982 * t)
    h2 = 0.24 * np.sin(2 * np.pi * freq * 2.0 * t + 0.35 * np.sin(2 * np.pi * 1.2 * t))
    h3 = 0.08 * np.sin(2 * np.pi * freq * 3.0 * t)
    raw = 0.44 * det1 + 0.44 * det2 + h2 + h3
    # Silky attack and release
    atk = min(int(0.45 * SR), n // 3)
    rel = min(int(0.9 * SR), n // 2)
    env = np.ones(n, dtype=np.float64)
    if atk > 0:
        env[:atk] = 0.5 - 0.5 * np.cos(np.linspace(0, np.pi, atk))
    if rel > 0:
        env[-rel:] = 0.5 + 0.5 * np.cos(np.linspace(0, np.pi, rel))
    return raw * env


def crystal_pluck(freq: float, dur: float = 0.85) -> np.ndarray:
    n = int(dur * SR)
    t = np.arange(n, dtype=np.float64) / SR
    # Bell-like Apple Keynote glass mallet tone
    mod = 1.6 * np.exp(-t * 9.5) * np.sin(2 * np.pi * freq * 2.0 * t)
    sig = (
        0.72 * np.sin(2 * np.pi * freq * t + mod)
        + 0.22 * np.sin(2 * np.pi * freq * 2.0 * t) * np.exp(-t * 6.0)
        + 0.08 * np.sin(2 * np.pi * freq * 4.0 * t) * np.exp(-t * 14.0)
    )
    atk = int(0.005 * SR)
    env = np.exp(-t * 4.2)
    env[:atk] *= np.linspace(0.0, 1.0, atk)
    return sig * env


def soft_sub_bass(freq: float, dur: float) -> np.ndarray:
    n = int(dur * SR)
    t = np.arange(n, dtype=np.float64) / SR
    sig = 0.85 * np.sin(2 * np.pi * freq * t) + 0.15 * np.sin(2 * np.pi * freq * 2.0 * t)
    atk = int(0.06 * SR)
    rel = int(0.35 * SR)
    env = np.ones(n, dtype=np.float64)
    env[:atk] = np.linspace(0.0, 1.0, atk)
    if rel < n:
        env[-rel:] = np.linspace(1.0, 0.0, rel)
    return sig * env


def soft_kick() -> np.ndarray:
    n = int(0.18 * SR)
    t = np.arange(n, dtype=np.float64) / SR
    f = 46.0 + 78.0 * np.exp(-t * 36.0)
    phase = 2 * np.pi * np.cumsum(f) / SR
    env = np.exp(-t * 18.0)
    env[: int(0.003 * SR)] *= np.linspace(0, 1, int(0.003 * SR))
    return np.sin(phase) * env


def crisp_hat(rng: np.random.Generator, dur: float = 0.045) -> np.ndarray:
    n = int(dur * SR)
    t = np.arange(n, dtype=np.float64) / SR
    noise = rng.standard_normal(n)
    # Simple high-pass difference filter for airy shimmer
    hp = np.diff(noise, prepend=0.0)
    hp = np.diff(hp, prepend=0.0)
    return hp * np.exp(-t * 68.0) * 0.16


def soft_key_click(rng: np.random.Generator) -> np.ndarray:
    n = int(0.028 * SR)
    t = np.arange(n, dtype=np.float64) / SR
    tone = np.sin(2 * np.pi * 1650.0 * t) * np.exp(-t * 170.0)
    tap = rng.standard_normal(n) * np.exp(-t * 240.0) * 0.25
    return (tone * 0.6 + tap) * 0.35


def airy_whoosh(rng: np.random.Generator, dur: float = 0.55) -> np.ndarray:
    n = int(dur * SR)
    t = np.arange(n, dtype=np.float64) / SR
    noise = rng.standard_normal(n)
    # Moving-average smooth bandpass feel
    k = 18
    smooth = np.convolve(noise, np.ones(k) / k, mode="same")
    hp = smooth - np.convolve(smooth, np.ones(64) / 64, mode="same")
    env = np.sin(np.pi * (t / dur)) ** 1.7
    shimmer = np.sin(2 * np.pi * np.linspace(380, 760, n) * t) * 0.08 * env
    return hp * env * 0.45 + shimmer


def ui_chime(notes_midi: list[float], step: float = 0.07) -> np.ndarray:
    total = int((step * len(notes_midi) + 0.9) * SR)
    out = np.zeros(total, dtype=np.float64)
    for idx, m in enumerate(notes_midi):
        p = crystal_pluck(midi_to_hz(m), 0.85)
        i0 = int(idx * step * SR)
        out[i0 : i0 + len(p)] += p * (0.85 ** idx)
    return out


def apply_stereo_reverb(buf: np.ndarray) -> np.ndarray:
    # Clean multi-tap algorithmic studio shimmer reverb (zero muddiness)
    wet = np.zeros_like(buf)
    taps = [
        (0.043, 0.22, 0),
        (0.071, 0.18, 1),
        (0.113, 0.15, 0),
        (0.157, 0.13, 1),
        (0.223, 0.10, 0),
        (0.311, 0.08, 1),
        (0.419, 0.06, 0),
    ]
    for delay_s, g, swap in taps:
        d = int(delay_s * SR)
        if swap:
            wet[d:, 0] += buf[:-d, 1] * g
            wet[d:, 1] += buf[:-d, 0] * g
        else:
            wet[d:, 0] += buf[:-d, 0] * g
            wet[d:, 1] += buf[:-d, 1] * g
    # Soften reverb highs slightly
    for ch in range(2):
        wet[:, ch] = np.convolve(wet[:, ch], [0.25, 0.5, 0.25], mode="same")
    return buf * 0.84 + wet * 0.36


def build_soundtrack(out_path: str):
    rng = np.random.default_rng(20261211)
    music = np.zeros((N, 2), dtype=np.float64)
    sfx = np.zeros((N, 2), dtype=np.float64)

    # 112 BPM -> beat = 0.5357s; 1 bar (4 beats) = 2.1428s
    # Bright, uplifting C-major / A-minor Apple Keynote harmonic progression
    chords = [
        # (bar_start_s, dur_s, root_midi, pad_notes, arp_notes, intensity)
        (0.0, 3.5, 41, [53, 60, 64, 67], [69, 72, 76, 79], 0.35),   # Fmaj9 Awakening
        (3.5, 3.5, 43, [55, 62, 64, 67], [71, 74, 79, 83], 0.45),   # G6
        (7.0, 4.0, 45, [57, 64, 67, 71], [72, 76, 79, 84], 0.65),   # Am9 Workflow Canvas
        (11.0, 4.0, 41, [53, 60, 64, 69], [72, 76, 79, 81], 0.72),  # Fmaj9
        (15.0, 3.5, 48, [60, 64, 67, 71], [76, 79, 83, 84], 0.78),  # Cmaj7 Routing & Skills
        (18.5, 3.5, 43, [55, 62, 67, 71], [74, 79, 83, 86], 0.82),  # Gmaj9
        (22.0, 4.5, 41, [53, 60, 64, 69], [76, 79, 81, 84], 0.95),  # Fmaj9 Parallel Hero Climax 1
        (26.5, 4.5, 43, [55, 62, 67, 71], [74, 79, 83, 86], 0.98),  # G6
        (31.0, 4.0, 45, [57, 64, 67, 71], [72, 76, 79, 83], 0.58),  # Am9 Inbox Breath
        (35.0, 4.0, 41, [53, 60, 64, 69], [72, 76, 81, 84], 0.72),  # Fmaj9 Resume lift
        (39.0, 4.0, 48, [60, 64, 67, 71], [76, 79, 83, 88], 0.92),  # Cmaj9 Report Review Climax 2
        (43.0, 4.0, 43, [55, 62, 67, 71], [74, 79, 83, 86], 0.95),  # G6
        (47.0, 4.0, 41, [53, 60, 64, 69], [72, 76, 79, 84], 0.88),  # Fmaj9 Skill Evolution
        (51.0, 4.0, 43, [55, 62, 67, 71], [74, 79, 83, 86], 0.85),  # G6
        (55.0, 5.0, 48, [60, 64, 67, 71, 74], [76, 79, 84], 0.55),  # Cmaj9 Warm Brand Outro
    ]

    for start_s, dur_s, root, pads, arps, inten in chords:
        # Warm Rhodes pad layer
        for idx, m in enumerate(pads):
            pan = -0.35 + (idx / max(1, len(pads) - 1)) * 0.7
            sig = warm_pad_note(midi_to_hz(m), dur_s + 0.45)
            add_stereo(music, sig, start_s, pan=pan, gain=0.095 * (0.65 + 0.35 * inten))

        # Deep warm sub bass
        bass = soft_sub_bass(midi_to_hz(root), dur_s)
        add_stereo(music, bass, start_s, pan=0.0, gain=0.16 * inten)

        # Delicate melodic crystal arpeggio (16th-note pulse)
        step = 0.25 if start_s < 55.0 else 0.5
        t_cur = start_s
        step_i = 0
        while t_cur < start_s + dur_s - 0.05:
            if start_s >= 55.0 and step_i >= 3:
                break
            note = arps[step_i % len(arps)]
            # Gentle melodic variation on odd bars
            if step_i % 8 == 7:
                note += 2
            pan = np.sin(step_i * 0.85) * 0.42
            vel = (0.75 if step_i % 4 == 0 else 0.48) * (0.55 + 0.45 * inten)
            add_stereo(music, crystal_pluck(midi_to_hz(note), 0.75), t_cur, pan=pan, gain=0.085 * vel)
            t_cur += step
            step_i += 1

    # Subtle modern electronic rhythm bed (only in active chapters: S2..S7, breathing in S5)
    beat = 0.5
    t_b = 7.0
    kick_wav = soft_kick()
    while t_b < 54.8:
        in_breath = 31.0 <= t_b < 34.5
        is_hero = (22.0 <= t_b < 31.0) or (39.0 <= t_b < 54.8)
        idx = int(round((t_b - 7.0) / beat))
        if not in_breath:
            if idx % 2 == 0:
                add_stereo(music, kick_wav, t_b, pan=0.0, gain=0.22 if is_hero else 0.14)
            # Soft off-beat shimmer hi-hat
            add_stereo(music, crisp_hat(rng), t_b + beat * 0.5, pan=0.22 if idx % 2 else -0.22, gain=0.14 if is_hero else 0.09)
        t_b += beat

    # ---------------- Synced Precision UI & Transition SFX ----------------
    # Scene 01 awakening shimmer
    add_stereo(sfx, ui_chime([72, 76, 79, 84], 0.11), 0.25, pan=0.0, gain=0.16)

    # Subtle Apple keyboard micro-clicks during Scene 01 typing (1.3s .. 4.9s)
    for k in range(28):
        tk = 1.32 + k * 0.125 + (k % 3) * 0.01
        add_stereo(sfx, soft_key_click(rng), tk, pan=-0.12 + (k % 5) * 0.06, gain=0.14)

    # Send click confirm & ripple at 5.38s
    add_stereo(sfx, ui_chime([76, 83], 0.065), 5.38, pan=0.18, gain=0.2)

    # Seamless glass whoosh transitions between scenes
    for tr_t in [6.85, 14.85, 21.85, 30.85, 38.85, 46.85, 54.85]:
        add_stereo(sfx, airy_whoosh(rng, 0.58), tr_t, pan=0.0, gain=0.2)

    # Scene 02 node drop & validation pass chimes
    add_stereo(sfx, ui_chime([74, 79], 0.06), 8.4, pan=0.15, gain=0.14)
    add_stereo(sfx, ui_chime([76, 81], 0.06), 9.2, pan=-0.1, gain=0.14)
    add_stereo(sfx, ui_chime([79, 84, 88], 0.075), 10.65, pan=0.2, gain=0.18)

    # Scene 03 progressive Skills load chimes
    add_stereo(sfx, ui_chime([76, 81, 84], 0.065), 17.05, pan=0.35, gain=0.17)
    add_stereo(sfx, ui_chime([79, 83, 88], 0.065), 17.85, pan=0.35, gain=0.17)

    # Scene 05 inbox clarification submit confirm & 100% checkpoint resume
    add_stereo(sfx, ui_chime([74, 79, 86], 0.07), 34.4, pan=0.2, gain=0.2)

    # Scene 06 laser verification pass chimes
    add_stereo(sfx, ui_chime([76, 81], 0.055), 40.6, pan=-0.2, gain=0.13)
    add_stereo(sfx, ui_chime([79, 84], 0.055), 42.1, pan=-0.1, gain=0.14)
    add_stereo(sfx, ui_chime([79, 84, 88, 91], 0.065), 43.8, pan=0.1, gain=0.2)

    # Scene 07 four evolution gates subtle crystal pings
    for idx, gt in enumerate([47.85, 48.55, 49.25, 49.95]):
        add_stereo(sfx, crystal_pluck(midi_to_hz(76 + idx * 2), 0.55), gt, pan=-0.35 if idx % 2 == 0 else 0.35, gain=0.12)

    # Scene 08 final warm crystalline brand resolve
    add_stereo(sfx, ui_chime([72, 76, 79, 84, 88], 0.11), 55.3, pan=0.0, gain=0.2)

    # Mix + Studio Reverb + Master Polish
    mix = apply_stereo_reverb(music) + sfx * 0.92

    # Gentle master fade-in (0.3s) & warm fade-out (57.8s..60.0s)
    fi = int(0.3 * SR)
    fo = int(2.2 * SR)
    mix[:fi] *= np.linspace(0.0, 1.0, fi)[:, None]
    mix[-fo:] *= (0.5 + 0.5 * np.cos(np.linspace(0, np.pi, fo)))[:, None]

    # Soft tanh mastering limiter -> clean -1.2 dBFS peak
    peak = np.max(np.abs(mix))
    if peak > 1e-6:
        mix = mix / peak * 0.95
    mix = np.tanh(mix * 1.15) / np.tanh(1.15) * 0.87

    pcm = np.clip(mix * 32767.0, -32768, 32767).astype(np.int16)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with wave.open(out_path, "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(pcm.tobytes())

    rms_db = 20.0 * np.log10(np.sqrt(np.mean(mix ** 2)) + 1e-9)
    peak_db = 20.0 * np.log10(np.max(np.abs(mix)) + 1e-9)
    print(f"Generated {out_path} ({DURATION:.1f}s, {SR}Hz stereo, RMS={rms_db:.1f} dBFS, Peak={peak_db:.1f} dBFS)")


if __name__ == "__main__":
    here = os.path.dirname(os.path.abspath(__file__))
    out = os.path.normpath(os.path.join(here, "..", "cache", "soundtrack.wav"))
    build_soundtrack(out)
