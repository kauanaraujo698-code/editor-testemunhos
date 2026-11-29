"""Trilha sonora: biblioteca local analisada + geração procedural (livre de direitos) e efeitos sonoros."""
import json
from pathlib import Path
import numpy as np
from . import config
from .media import extract_audio, read_wav, write_wav, file_key

EXT = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac", ".opus"}
SR = 44100


def library():
    return sorted(p for p in config.MUSIC_DIR.glob("**/*") if p.suffix.lower() in EXT)


def analyze_track(path):
    cache = config.MUSIC_DIR / ".cache" / f"{file_key(path)}.json"
    cache.parent.mkdir(exist_ok=True)
    if cache.exists():
        return json.loads(cache.read_text())
    tmp = cache.with_suffix(".wav")
    extract_audio(path, tmp, sr=11025)
    x, sr = read_wav(tmp); tmp.unlink()
    hop = int(sr * 0.05)
    fr = x[: len(x) // hop * hop].reshape(-1, hop)
    rms = np.sqrt((fr ** 2).mean(1))
    env = np.maximum(0, np.diff(rms)); env -= env.mean()
    ac = np.correlate(env, env, "full")[len(env) - 1:] if len(env) < 20000 else np.correlate(env[:20000], env[:20000], "full")[19999:]
    lags = np.arange(len(ac)) * 0.05
    sel = (lags >= 60 / 150) & (lags <= 1.0)
    bpm = float(60 / lags[sel][ac[sel].argmax()]) if sel.any() else 80.0
    spec = np.abs(np.fft.rfft(x[: sr * 60]))
    freqs = np.fft.rfftfreq(len(x[: sr * 60]), 1 / sr)
    d = {"path": str(path), "duration": len(x) / sr, "bpm": round(bpm, 1),
         "energy": round(float(20 * np.log10(rms.mean() + 1e-6)), 1),
         "brightness": round(float((spec * freqs).sum() / (spec.sum() + 1e-9)), 1)}
    cache.write_text(json.dumps(d))
    return d


def choose_track(bpm_target=72.0):
    """Escolhe a faixa da biblioteca mais adequada (andamento próximo, timbre suave/emocional)."""
    best, best_cost = None, 1e9
    for p in library():
        try:
            a = analyze_track(p)
        except Exception:
            continue
        cost = abs(a["bpm"] - bpm_target) / 20 + max(0, a["brightness"] - 1800) / 1500 + max(0, a["energy"] + 12) / 10
        if cost < best_cost:
            best, best_cost = p, cost
    return best


def _reverb(x, seconds=2.2, mix=0.35, seed=1):
    rng = np.random.default_rng(seed)
    n = int(SR * seconds)
    ir = rng.standard_normal(n) * np.exp(-np.linspace(0, 7, n))
    ir /= np.abs(ir).sum() / 8
    m = len(x) + n - 1
    nfft = 1 << (m - 1).bit_length()
    wet = np.fft.irfft(np.fft.rfft(x, nfft) * np.fft.rfft(ir, nfft), nfft)[: len(x)]
    return (1 - mix) * x + mix * wet / (np.abs(wet).max() + 1e-9) * np.abs(x).max()


def generate_pad(dst, duration, bpm=68.0, seed=0):
    """Trilha ambiente emocional procedural: pad + piano suave, progressão I–V–vi–IV (Dó maior)."""
    rng = np.random.default_rng(seed)
    beat = 60.0 / max(50, min(bpm, 90))
    chord_len = beat * 8
    prog = [[48, 55, 60, 64, 67], [43, 55, 59, 62, 67], [45, 57, 60, 64, 69], [41, 53, 57, 60, 65]]
    n = int(SR * (duration + 3))
    t = np.arange(n) / SR
    L = np.zeros(n); R = np.zeros(n)
    hz = lambda m: 440 * 2 ** ((m - 69) / 12)
    k = 0
    while k * chord_len < duration + 3:
        s0 = int(k * chord_len * SR); s1 = min(n, int((k + 1) * chord_len * SR + 2.5 * SR))
        tt = t[s0:s1] - t[s0]
        env = np.minimum(1, tt / 2.0) * np.exp(-np.maximum(0, tt - chord_len) / 0.8)
        for m in prog[k % 4]:
            f = hz(m)
            for det, ch in ((0.997, L), (1.003, R)):
                ch[s0:s1] += env * (np.sin(2 * np.pi * f * det * tt) + 0.3 * np.sin(4 * np.pi * f * det * tt)) * 0.05
        # piano: arpejo suave na região aguda
        notes = prog[k % 4][2:] + [prog[k % 4][2] + 12]
        for b in range(8):
            if b % 2 and rng.random() < 0.5:
                continue
            m = notes[b % len(notes)] + 12
            p0 = s0 + int(b * beat * SR); p1 = min(n, p0 + int(SR * 3))
            if p0 >= n:
                break
            tp = t[p0:p1] - t[p0]
            f = hz(m)
            tone = (np.sin(2 * np.pi * f * tp) + 0.4 * np.sin(4 * np.pi * f * tp) * np.exp(-tp * 3)) * np.exp(-tp * 1.6) * np.minimum(1, tp / 0.005)
            pan = 0.35 + 0.3 * rng.random()
            L[p0:p1] += tone * 0.06 * (1 - pan); R[p0:p1] += tone * 0.06 * pan
        k += 1
    # sub grave suave
    out = np.stack([_reverb(L, seed=1), _reverb(R, seed=2)], 1)[: int(SR * duration)]
    fade = int(SR * 2)
    out[:fade] *= np.linspace(0, 1, fade)[:, None]; out[-fade:] *= np.linspace(1, 0, fade)[:, None]
    out /= np.abs(out).max() + 1e-9
    write_wav(dst, out * 0.7, SR)
    return dst


def generate_sfx(dst, kind="whoosh", seed=3):
    rng = np.random.default_rng(seed)
    if kind == "whoosh":
        n = int(SR * 0.9); tt = np.arange(n) / SR
        noise = rng.standard_normal(n)
        cutoff = 0.02 + 0.25 * np.sin(np.pi * tt / tt[-1]) ** 2   # varredura do filtro
        y = np.zeros(n); acc = 0.0
        for i in range(n):
            acc += cutoff[i] * (noise[i] - acc); y[i] = acc
        y *= np.sin(np.pi * tt / tt[-1]) ** 2
    else:  # impacto grave
        n = int(SR * 1.6); tt = np.arange(n) / SR
        f = 55 * np.exp(-tt * 1.2) + 30
        y = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-tt * 2.5)
        y += rng.standard_normal(n) * np.exp(-tt * 25) * 0.3
    y = y / (np.abs(y).max() + 1e-9) * 0.8
    write_wav(dst, np.stack([y, y], 1), SR)
    return dst
