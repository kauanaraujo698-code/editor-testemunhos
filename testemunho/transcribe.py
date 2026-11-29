"""Transcrição local com faster-whisper (timestamps por palavra). Resultado em cache."""
import json
from pathlib import Path
from .media import extract_audio, file_key, probe, read_wav
from . import config

_MODEL = {}


def _model(size):
    if size not in _MODEL:
        from faster_whisper import WhisperModel
        _MODEL[size] = WhisperModel(size, device="cpu", compute_type="int8")
    return _MODEL[size]


def transcribe(video, workdir, progress=None, model_size=None, language="pt"):
    workdir = Path(workdir)
    model_size = model_size or config.WHISPER_MODEL
    cache = workdir / f"transcricao_{file_key(video)}_{model_size}.json"
    if cache.exists():
        return json.loads(cache.read_text())
    wav = workdir / "bruto_16k.wav"
    if not wav.exists():
        extract_audio(video, wav)
    dur = probe(video)["duration"] or 1
    audio, _ = read_wav(wav)   # array 16 kHz (evita dependência de PyAV)
    segs, _ = _model(model_size).transcribe(
        audio, language=language, word_timestamps=True, vad_filter=True, beam_size=5,
        condition_on_previous_text=False)
    out = []
    for s in segs:
        out.append({
            "start": round(s.start, 3), "end": round(s.end, 3), "text": s.text.strip(),
            "avg_logprob": s.avg_logprob, "no_speech_prob": s.no_speech_prob,
            "words": [{"w": w.word.strip(), "s": round(w.start, 3), "e": round(w.end, 3),
                       "p": round(w.probability, 3)} for w in (s.words or []) if w.word.strip()],
        })
        if progress:
            progress(min(1.0, s.end / dur))
    cache.write_text(json.dumps(out, ensure_ascii=False, indent=1))
    return out
