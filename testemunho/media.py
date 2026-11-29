"""Utilitários FFmpeg/FFprobe."""
import hashlib, json, subprocess, threading, wave
from pathlib import Path
import numpy as np


class FFmpegError(RuntimeError):
    pass


class Cancelled(Exception):
    pass


def probe(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_streams",
                          "-show_format", str(path)], capture_output=True, text=True)
    if out.returncode:
        raise FFmpegError(f"Arquivo inválido: {path}\n{out.stderr[-500:]}")
    d = json.loads(out.stdout)
    v = next((s for s in d["streams"] if s["codec_type"] == "video"), None)
    if not v:
        raise FFmpegError(f"Sem trilha de vídeo: {path}")
    w, h = int(v["width"]), int(v["height"])
    rot = 0
    for sd in v.get("side_data_list", []):
        rot = int(sd.get("rotation", rot) or 0)
    rot = int(v.get("tags", {}).get("rotate", rot) or rot)
    if abs(rot) % 180 == 90:
        w, h = h, w
    num, den = (v.get("avg_frame_rate") or v.get("r_frame_rate") or "30/1").split("/")
    fps = float(num) / float(den) if float(den) else 30.0
    return {"duration": float(d["format"].get("duration") or v.get("duration") or 0),
            "width": w, "height": h, "fps": fps or 30.0,
            "has_audio": any(s["codec_type"] == "audio" for s in d["streams"])}


def run_ffmpeg(args, duration=None, progress=None, cancel=None):
    """Executa ffmpeg reportando progresso (0..1). cancel: callable -> bool."""
    cmd = ["ffmpeg", "-hide_banner", "-y", "-nostdin", "-progress", "pipe:1", "-nostats", *map(str, args)]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    err = []
    t = threading.Thread(target=lambda: err.extend(p.stderr), daemon=True)
    t.start()
    for line in p.stdout:
        if cancel and cancel():
            p.kill(); p.wait()
            raise Cancelled()
        if progress and duration and line.startswith("out_time_us="):
            try:
                progress(min(1.0, int(line.split("=")[1]) / 1e6 / duration))
            except ValueError:
                pass
    p.wait(); t.join()
    if p.returncode:
        raise FFmpegError("FFmpeg falhou:\n" + "".join(err[-25:]))
    return "".join(err)


def extract_audio(src, dst, sr=16000):
    run_ffmpeg(["-i", src, "-vn", "-ac", 1, "-ar", sr, "-c:a", "pcm_s16le", dst])
    return dst


def read_wav(path):
    with wave.open(str(path)) as w:
        data = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
        return data.astype(np.float32) / 32768.0, w.getframerate()


def write_wav(path, samples, sr):
    """samples: float (n,) ou (n,2) em -1..1"""
    s = np.clip(samples, -1, 1)
    ch = 1 if s.ndim == 1 else s.shape[1]
    with wave.open(str(path), "wb") as w:
        w.setnchannels(ch); w.setsampwidth(2); w.setframerate(sr)
        w.writeframes((s * 32767).astype(np.int16).tobytes())


def sample_frames(path, fps=2.0, w=160, h=90, max_frames=1200):
    """Retorna array (N,h,w,3) uint8 de quadros reduzidos."""
    cmd = ["ffmpeg", "-v", "error", "-i", str(path), "-vf",
           f"fps={fps},scale={w}:{h}:flags=area", "-frames:v", str(max_frames),
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    out = subprocess.run(cmd, capture_output=True)
    if out.returncode:
        raise FFmpegError(out.stderr.decode()[-500:])
    arr = np.frombuffer(out.stdout, dtype=np.uint8)
    return arr[: len(arr) // (w * h * 3) * w * h * 3].reshape(-1, h, w, 3)


def file_key(path):
    st = Path(path).stat()
    return hashlib.sha1(f"{Path(path).resolve()}|{st.st_size}|{st.st_mtime_ns}".encode()).hexdigest()[:12]


_FILTERS = None


def has_filter(name):
    """Verifica se o FFmpeg instalado tem o filtro (versões antigas, ex.: 4.4 do Colab, não têm todos)."""
    global _FILTERS
    if _FILTERS is None:
        out = subprocess.run(["ffmpeg", "-hide_banner", "-filters"], capture_output=True, text=True).stdout
        _FILTERS = {ln.split()[1] for ln in out.splitlines() if len(ln.split()) > 2 and "->" in ln}
    return name in _FILTERS
