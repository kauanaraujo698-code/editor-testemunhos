"""Efeitos por quadro (local, MediaPipe + OpenCV): desfoque de rosto, troca/desfoque de fundo,
chroma key e luz no rosto. Processa só os trechos usados na edição."""
import subprocess, threading, urllib.request
import numpy as np
from . import config
from .media import Cancelled, FFmpegError

MODELS = {
    "face": ("blaze_face_short_range.tflite",
             "https://storage.googleapis.com/mediapipe-models/face_detector/blaze_face_short_range/float16/latest/blaze_face_short_range.tflite"),
    "seg": ("selfie_segmenter.tflite",
            "https://storage.googleapis.com/mediapipe-models/image_segmenter/selfie_segmenter/float16/latest/selfie_segmenter.tflite"),
}
BG_MODES = ["nenhum", "desfocar", "imagem", "cor", "chroma"]


def needs_fx(s):
    return bool(s.get("face_blur") or s.get("bg_mode", "nenhum") != "nenhum" or s.get("face_light", 0) > 0)


def model_path(key):
    name, url = MODELS[key]
    p = config.MODELS_DIR / name
    if not p.exists():
        tmp = p.with_suffix(".part")
        urllib.request.urlretrieve(url, tmp)
        tmp.rename(p)
    return str(p)


def _cover(img, W, H):
    import cv2
    h, w = img.shape[:2]
    s = max(W / w, H / h)
    r = cv2.resize(img, (int(w * s + 0.5), int(h * s + 0.5)), interpolation=cv2.INTER_AREA)
    y, x = (r.shape[0] - H) // 2, (r.shape[1] - W) // 2
    return r[y:y + H, x:x + W]


class FX:
    def __init__(self, s, W, H):
        import cv2, mediapipe as mp
        from mediapipe.tasks.python import vision, BaseOptions
        self.cv2, self.mp, self.s, self.W, self.H = cv2, mp, s, W, H
        self.mode = s.get("bg_mode", "nenhum")
        self.face = self.seg = None
        if s.get("face_blur") or s.get("face_light", 0) > 0:
            self.face = vision.FaceDetector.create_from_options(vision.FaceDetectorOptions(
                base_options=BaseOptions(model_asset_path=model_path("face")), min_detection_confidence=0.45))
        if self.mode in ("desfocar", "imagem", "cor"):
            self.seg = vision.ImageSegmenter.create_from_options(vision.ImageSegmenterOptions(
                base_options=BaseOptions(model_asset_path=model_path("seg")), output_confidence_masks=True,
                running_mode=vision.RunningMode.VIDEO))
        self.bg = None
        if self.mode == "imagem" and s.get("bg_image"):
            img = cv2.imread(s["bg_image"])
            if img is None:
                raise ValueError(f"Imagem de fundo inválida: {s['bg_image']}")
            self.bg = _cover(cv2.cvtColor(img, cv2.COLOR_BGR2RGB), W, H).astype(np.float32)
        elif self.mode == "cor" or (self.mode == "chroma" and not s.get("bg_image")):
            h = s.get("bg_color", "#1a1a1a").lstrip("#")
            self.bg = np.empty((H, W, 3), np.float32); self.bg[:] = [int(h[i:i + 2], 16) for i in (0, 2, 4)]
        elif self.mode == "chroma":
            self.bg = _cover(cv2.cvtColor(cv2.imread(s["bg_image"]), cv2.COLOR_BGR2RGB), W, H).astype(np.float32)
        self.prev_mask = None
        self.boxes, self.miss = [], 0

    # ---------- rostos ----------
    def _detect(self, img, ox=0, oy=0):
        r = self.face.detect(self.mp.Image(image_format=self.mp.ImageFormat.SRGB, data=np.ascontiguousarray(img)))
        return [(b.origin_x + ox, b.origin_y + oy, b.width, b.height) for b in (d.bounding_box for d in r.detections)]

    def faces(self, f):
        H, W = f.shape[:2]
        found = []
        for (x, y, w, h) in self.boxes:                       # rastreamento: busca perto do último rosto
            m = int(max(w, h) * 1.6); cx, cy = x + w // 2, y + h // 2
            x0, y0 = max(0, cx - m), max(0, cy - m)
            found += self._detect(f[y0:min(H, cy + m), x0:min(W, cx + m)], x0, y0)
        if not found:
            found = self._detect(f)
        if not found:                                          # rostos pequenos: varredura em blocos
            t = min(W, H) // 2
            for y0 in range(0, H - t + 1, t // 2):
                for x0 in range(0, W - t + 1, t // 2):
                    found += self._detect(f[y0:y0 + t, x0:x0 + t], x0, y0)
            found = _nms(found)
        if found:
            if self.boxes and len(found) == len(self.boxes):   # suaviza tremulação
                found = [tuple(int(0.6 * a + 0.4 * b) for a, b in zip(n, o)) for n, o in zip(sorted(found), sorted(self.boxes))]
            self.boxes, self.miss = found, 0
        else:
            self.miss += 1
            if self.miss > 20:
                self.boxes = []
        return self.boxes

    def _ellipse(self, shape, boxes, grow=1.45, feather=0.25):
        cv2 = self.cv2
        m = np.zeros(shape[:2], np.float32)
        for (x, y, w, h) in boxes:
            cv2.ellipse(m, (int(x + w / 2), int(y + h * 0.45)), (int(w * grow / 2), int(h * grow * 0.62)), 0, 0, 360, 1.0, -1)
        k = int(max([w for _, _, w, _ in boxes] + [10]) * feather) | 1
        return cv2.GaussianBlur(m, (k, k), 0)[..., None]

    # ---------- quadro ----------
    def process(self, f, ts_ms):
        cv2, s = self.cv2, self.s
        out = f.astype(np.float32)
        boxes = self.faces(f) if self.face else []
        if self.mode == "chroma":
            hsv = cv2.cvtColor(f, cv2.COLOR_RGB2HSV).astype(np.float32)
            key = cv2.cvtColor(np.uint8([[[int(s.get("chroma_color", "#00b140").lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)]]]),
                               cv2.COLOR_RGB2HSV)[0, 0].astype(np.float32)
            dh = np.abs(hsv[..., 0] - key[0]); dh = np.minimum(dh, 180 - dh)
            tol = 8 + 30 * s.get("chroma_tol", 0.5)
            bgm = np.clip((tol - dh) / 6, 0, 1) * np.clip((hsv[..., 1] - 50) / 40, 0, 1)
            m = cv2.GaussianBlur(1 - bgm, (5, 5), 0)[..., None]
            g = out[..., 1:2]; out[..., 1:2] = np.minimum(g, (out[..., 0:1] + out[..., 2:3]) / 2 + 10)  # remove reflexo verde
            out = out * m + self.bg * (1 - m)
        elif self.seg:
            r = self.seg.segment_for_video(self.mp.Image(image_format=self.mp.ImageFormat.SRGB, data=np.ascontiguousarray(f)), int(ts_ms))
            m = r.confidence_masks[0].numpy_view().reshape(f.shape[:2]).astype(np.float32)
            if self.prev_mask is not None:
                m = 0.65 * m + 0.35 * self.prev_mask          # estabilidade temporal
            self.prev_mask = m
            m = np.clip((m - 0.35) / 0.3, 0, 1)
            m = cv2.GaussianBlur(m, (9, 9), 0)[..., None]
            if self.mode == "desfocar":
                small = cv2.resize(f, (self.W // 4, self.H // 4), interpolation=cv2.INTER_AREA)
                sig = 2 + 10 * s.get("bg_blur", 0.6)
                bg = cv2.resize(cv2.GaussianBlur(small, (0, 0), sig), (self.W, self.H), interpolation=cv2.INTER_LINEAR).astype(np.float32)
            else:
                bg = self.bg
            out = out * m + bg * (1 - m)
        if boxes and s.get("face_light", 0) > 0:               # luz suave direcionada ao rosto
            yy, xx = np.ogrid[:self.H, :self.W]
            g = np.zeros((self.H, self.W), np.float32)
            for (x, y, w, h) in boxes:
                cx, cy, sg = x + w / 2, y + h / 2, max(w, h) * 1.3
                g = np.maximum(g, np.exp(-(((xx - cx) ** 2 + (yy - cy) ** 2) / (2 * sg * sg))))
            k = s["face_light"]
            out = out * (1 + 0.35 * k * g[..., None]) + 8 * k * g[..., None] * np.array([1.0, 0.8, 0.55], np.float32)
        if boxes and s.get("face_blur"):
            m = self._ellipse(f.shape, boxes)
            src = np.clip(out, 0, 255).astype(np.uint8)
            w = max(b[2] for b in boxes)
            px = cv2.resize(cv2.resize(src, (max(1, self.W // max(4, w // 10)), max(1, self.H // max(4, w // 10))),
                                       interpolation=cv2.INTER_AREA), (self.W, self.H), interpolation=cv2.INTER_NEAREST)
            blur = cv2.GaussianBlur(px, (0, 0), max(3, w / 12)).astype(np.float32)
            out = out * (1 - m) + blur * m
        return np.clip(out, 0, 255).astype(np.uint8)

    def close(self):
        for d in (self.face, self.seg):
            if d:
                d.close()


def _nms(boxes):
    keep = []
    for b in sorted(boxes, key=lambda b: -b[2] * b[3]):
        if all(_iou(b, k) < 0.3 for k in keep):
            keep.append(b)
    return keep


def _iou(a, b):
    x0, y0 = max(a[0], b[0]), max(a[1], b[1]); x1, y1 = min(a[0] + a[2], b[0] + b[2]), min(a[1] + a[3], b[1] + b[3])
    i = max(0, x1 - x0) * max(0, y1 - y0)
    return i / (a[2] * a[3] + b[2] * b[3] - i + 1e-6)


def crop_for(info, W, H, fx=0.5):
    """Retângulo da fonte que aparece no quadro final (mesma proporção W:H)."""
    w0, h0 = info["width"], info["height"]
    if w0 / h0 > W / H:
        cw, ch = int(h0 * W / H) // 2 * 2, h0
    else:
        cw, ch = w0, int(w0 * H / W) // 2 * 2
    return cw, ch, int((w0 - cw) * fx), (h0 - ch) // 2


def proc_size(info, crop=None):
    w, h = (crop[0], crop[1]) if crop else (info["width"], info["height"])
    s = min(1.0, 1920 / max(w, h))
    return int(w * s) // 2 * 2, int(h * s) // 2 * 2


def pipe_range(src, start, dur, info, settings, writer, cancel=None, fps=30, crop=None):
    """Decodifica [start, start+dur] de src, aplica FX e escreve quadros RGB no stdin de `writer`."""
    W, H = proc_size(info, crop)
    cf = f"crop={crop[0]}:{crop[1]}:{crop[2]}:{crop[3]}," if crop else ""
    rd = subprocess.Popen(["ffmpeg", "-v", "error", "-ss", f"{start:.3f}", "-i", str(src), "-t", f"{dur:.3f}",
                           "-vf", f"{cf}fps={fps},scale={W}:{H}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    err = []
    threading.Thread(target=lambda: err.append(rd.stderr.read()), daemon=True).start()
    fx = FX(settings, W, H)
    n, size = 0, W * H * 3
    try:
        while True:
            if cancel and cancel():
                raise Cancelled()
            buf = rd.stdout.read(size)
            if len(buf) < size:
                break
            frame = np.frombuffer(buf, np.uint8).reshape(H, W, 3)
            writer.stdin.write(fx.process(frame, n * 1000 / fps).tobytes())
            n += 1
    finally:
        fx.close(); rd.stdout.close(); rd.wait()
    if rd.returncode not in (0, None) and not n:
        raise FFmpegError(b"".join(err).decode()[-500:])
    return W, H, n


def still(src, t, info, settings):
    """Processa um único quadro (para pré-visualização rápida)."""
    W, H = proc_size(info)
    out = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.3f}", "-i", str(src), "-frames:v", "1",
                          "-vf", f"scale={W}:{H}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True)
    f = np.frombuffer(out.stdout, np.uint8)[: W * H * 3].reshape(H, W, 3)
    if not needs_fx(settings):
        return f
    fx = FX(settings, W, H)
    try:
        return fx.process(f, 0)
    finally:
        fx.close()
