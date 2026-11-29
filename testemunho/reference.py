"""Análise visual/sonora local do vídeo de referência -> perfil de edição."""
import json, re
from pathlib import Path
import numpy as np
from .media import probe, run_ffmpeg, sample_frames, extract_audio, read_wav, file_key


def color_stats(frames):
    f = frames.reshape(-1, 3).astype(np.float32)
    mean, std = f.mean(0), f.std(0)
    mx, mn = f.max(1), f.min(1)
    sat = float(np.mean((mx - mn) / (mx + 1e-6)))
    luma = f @ np.array([0.2126, 0.7152, 0.0722], np.float32)
    return {"mean": mean.round(2).tolist(), "std": std.round(2).tolist(), "saturation": round(sat, 3),
            "brightness": round(float(luma.mean()), 1), "contrast": round(float(luma.std()), 1),
            "warmth": round(float(mean[0] - mean[2]), 1)}


def _scene_cuts(path, thr=0.30):
    log = run_ffmpeg(["-i", path, "-an", "-vf", f"scale=320:-2,select='gt(scene,{thr})',showinfo",
                      "-f", "null", "-"])
    return [float(x) for x in re.findall(r"pts_time:([\d.]+)", log)]


def _black(path):
    log = run_ffmpeg(["-i", path, "-an", "-vf", "scale=320:-2,blackdetect=d=0.08:pix_th=0.12", "-f", "null", "-"])
    return [(float(a), float(b)) for a, b in re.findall(r"black_start:([\d.]+) black_end:([\d.]+)", log)]


def _caption_band(frames):
    """Estima a faixa com texto sobreposto (densidade de bordas horizontais alta e estável)."""
    g = frames.mean(3)
    edges = np.abs(np.diff(g, axis=2)) > 40
    rows = edges.mean((0, 2))
    bands = np.array_split(rows, 10)
    d = np.array([b.mean() for b in bands])
    med = np.median(d) + 1e-4
    k = int(d.argmax())
    if d[k] < 2.0 * med or d[k] < 0.01:
        return None
    return "superior" if k <= 2 else ("centro" if k <= 6 else "inferior")


def _audio_profile(path, workdir):
    wav = Path(workdir) / "ref_16k.wav"
    if not wav.exists():
        extract_audio(path, wav)
    x, sr = read_wav(wav)
    if len(x) < sr:
        return {"has_music_bed": False, "bpm": 72, "bed_db": -60}
    hop = int(sr * 0.05)
    frames = x[: len(x) // hop * hop].reshape(-1, hop)
    rms_db = 20 * np.log10(np.sqrt((frames ** 2).mean(1)) + 1e-6)
    p20, p95 = np.percentile(rms_db, 20), np.percentile(rms_db, 95)
    # tempo: autocorrelação do envelope de onsets
    env = np.maximum(0, np.diff(np.sqrt((frames ** 2).mean(1))))
    env = env - env.mean()
    ac = np.correlate(env, env, "full")[len(env) - 1:]
    lags = np.arange(len(ac)) * 0.05
    sel = (lags >= 60 / 140) & (lags <= 60 / 60)
    bpm = float(60 / lags[sel][ac[sel].argmax()]) if sel.any() and ac[sel].max() > 0 else 72.0
    return {"has_music_bed": bool(p20 > -45 and (p95 - p20) < 22), "bpm": round(bpm, 1),
            "bed_db": round(float(p20), 1), "peak_db": round(float(p95), 1)}


def analyze_reference(path, workdir, progress=None):
    workdir = Path(workdir)
    cache = workdir / f"referencia_{file_key(path)}.json"
    if cache.exists():
        return json.loads(cache.read_text())
    p = progress or (lambda v: None)
    info = probe(path); dur = info["duration"] or 1
    p(0.05)
    cuts = _scene_cuts(path); p(0.35)
    blacks = _black(path); p(0.5)
    fr = sample_frames(path, fps=4, w=160, h=90); p(0.75)
    bounds = [0.0] + cuts + [dur]
    shots = np.diff(bounds)
    shots = shots[shots > 0.2]
    # movimento dentro dos planos (exclui quadros de corte)
    diffs = np.abs(np.diff(fr.astype(np.int16), axis=0)).mean((1, 2, 3)) if len(fr) > 1 else np.zeros(1)
    cut_idx = {int(c * 4) for c in cuts} | {int(c * 4) - 1 for c in cuts}
    inshot = np.array([d for i, d in enumerate(diffs) if i not in cut_idx and i + 1 not in cut_idx] or [0])
    motion = float(np.clip(np.median(inshot) / 12.0, 0, 1))
    # dissolves: sequências de >=3 diferenças moderadas consecutivas
    moderate = (diffs > 6) & (diffs < 30)
    dissolves = sum(1 for i in range(len(moderate) - 2) if moderate[i:i + 3].all() and (i == 0 or not moderate[i - 1]))
    fades = sum(1 for a, b in blacks if 0.1 < a < dur - 1.5)
    audio = _audio_profile(path, workdir); p(0.95)
    med = float(np.median(shots)) if len(shots) else dur
    transition = "fade_preto" if fades >= 1 else ("dissolve" if dissolves > max(2, len(cuts) * 0.4) else "corte")
    prof = {
        "duration": round(dur, 2), "width": info["width"], "height": info["height"],
        "vertical": info["height"] > info["width"],
        "cuts": len(cuts), "cuts_per_min": round(len(cuts) / dur * 60, 1),
        "shot_avg": round(float(shots.mean()) if len(shots) else dur, 2), "shot_median": round(med, 2),
        "fades_to_black": fades, "dissolves": int(dissolves), "motion": round(motion, 3),
        "color": color_stats(fr), "caption_position": _caption_band(fr), "audio": audio,
        # parâmetros de edição derivados
        "edit": {
            "shot_len": round(float(np.clip(med * 1.3, 3.0, 8.0)), 2),
            "zoom_amount": round(0.06 + 0.08 * motion, 3),
            "push_in": motion > 0.15,
            "transition": transition,
            "caption_position": _caption_band(fr) or "inferior",
            "music_bpm": audio["bpm"],
        },
    }
    cache.write_text(json.dumps(prof, ensure_ascii=False, indent=1))
    p(1.0)
    return prof


def raw_color_stats(path, workdir):
    cache = Path(workdir) / f"cor_bruto_{file_key(path)}.json"
    if cache.exists():
        return json.loads(cache.read_text())
    st = color_stats(sample_frames(path, fps=0.5, w=160, h=90, max_frames=300))
    cache.write_text(json.dumps(st))
    return st


def keyframes(path, out_dir, n=6, width=512):
    """Extrai n quadros representativos (para a análise opcional via Claude)."""
    dur = probe(path)["duration"]
    out = []
    for i in range(n):
        t = dur * (i + 0.5) / n
        f = Path(out_dir) / f"ref_kf_{i}.jpg"
        run_ffmpeg(["-ss", f"{t:.2f}", "-i", path, "-frames:v", 1, "-vf", f"scale={width}:-2", "-q:v", 4, f])
        out.append(f)
    return out


def describe(prof):
    e = prof["edit"]; c = prof["color"]; a = prof["audio"]
    tr = {"corte": "cortes secos", "dissolve": "dissolves (fusões)", "fade_preto": "fades para preto entre blocos"}
    tone = "quente" if c["warmth"] > 12 else ("fria" if c["warmth"] < -12 else "neutra")
    return "\n".join([
        f"Duração: {prof['duration']:.0f}s · {'vertical' if prof['vertical'] else 'horizontal'} {prof['width']}x{prof['height']}",
        f"Ritmo: {prof['cuts']} cortes ({prof['cuts_per_min']}/min) · plano médio {prof['shot_avg']}s (mediana {prof['shot_median']}s)",
        f"Transições: {tr[e['transition']]} · fades p/ preto: {prof['fades_to_black']} · fusões: {prof['dissolves']}",
        f"Movimento de câmera/zoom: {'alto' if prof['motion'] > 0.4 else 'moderado' if prof['motion'] > 0.15 else 'baixo'} ({prof['motion']})",
        f"Cor: tonalidade {tone} (R-B {c['warmth']}), brilho {c['brightness']}, contraste {c['contrast']}, saturação {c['saturation']}",
        f"Legendas/texto na tela: {prof['caption_position'] or 'não detectado'}",
        f"Áudio: {'trilha contínua de fundo' if a['has_music_bed'] else 'sem trilha contínua detectada'} · ~{a['bpm']} BPM",
        f"→ Perfil aplicado: plano-alvo {e['shot_len']}s, zoom {int(e['zoom_amount']*100)}%, transição '{e['transition']}'",
    ])
