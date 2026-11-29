"""Legendas ASS sincronizadas por palavra, com destaque de palavras-chave."""
from .narrative import norm

KEYWORDS = {"deus", "jesus", "liberto", "libertacao", "livre", "vida", "familia", "hoje", "transformou",
            "transformada", "transformado", "milagre", "cura", "curado", "curada", "vitoria", "salvacao", "fe",
            "restaurada", "restaurado", "paz", "saida", "esperanca", "nova", "chorava", "morte", "drogas",
            "vicio", "depressao", "sozinho", "sozinha", "rua", "tudo", "nunca", "universal", "espirito"}


WEAK = {"a", "o", "as", "os", "de", "do", "da", "e", "em", "no", "na", "que", "com", "um", "uma", "pra",
        "para", "por", "eu", "meu", "minha", "se", "mas", "nao", "ao", "dos", "das", "foi", "era"}


def _ass_color(hexrgb, alpha=0):
    h = hexrgb.lstrip("#")
    return f"&H{alpha:02X}{h[4:6]}{h[2:4]}{h[0:2]}".upper()


def _ts(t):
    t = max(0, t)
    return f"{int(t // 3600)}:{int(t % 3600 // 60):02d}:{t % 60:05.2f}"


def clip_words(c):
    """Palavras do plano (texto editado pelo usuário redistribui o tempo uniformemente)."""
    if c.get("text_override"):
        toks = c["text_override"].split()
        a, b = c["words"][0]["s"], c["words"][-1]["e"]
        step = (b - a) / max(1, len(toks))
        return [{"w": w, "s": a + i * step, "e": a + (i + 1) * step} for i, w in enumerate(toks)]
    return c["words"]


def chunks(words, max_words, max_chars):
    out, cur = [], []
    for i, w in enumerate(words):
        cur.append(w)
        txt = " ".join(x["w"] for x in cur)
        gap = words[i + 1]["s"] - w["e"] if i + 1 < len(words) else 9
        weak = norm(w["w"]).strip(".,!?") in WEAK and i + 1 < len(words) and gap < 0.3
        hard = w["w"][-1:] in ".!?" or gap > 0.45
        orphan = i + 1 < len(words) and gap < 0.3 and words[i + 1]["w"][-1:] in ".!?" and len(words[i + 1]["w"]) < 9
        weak = weak or orphan
        if hard or ((len(cur) >= max_words or len(txt) >= max_chars) and not (weak and len(cur) < max_words + 2)):
            out.append(cur); cur = []
    if cur:
        out.append(cur)
    return out


def build_ass(timeline, W, H, settings, position="inferior"):
    """timeline: lista de (clip, tl_start). Retorna o conteúdo .ass."""
    vertical = H > W
    font = settings.get("subtitle_font", "DejaVu Sans")
    upper = settings.get("subtitle_uppercase", True)
    hi = _ass_color(settings.get("highlight_color", "#F2C14E"))
    size = int(H * (0.040 if vertical else 0.055))
    margin_v = int(H * (0.27 if vertical else 0.08))
    align = 2
    if position == "centro":
        align, margin_v = 5, 0
    elif position == "superior":
        align, margin_v = 8, int(H * 0.10)
    max_words, max_chars = (4, 22) if vertical else (7, 40)
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{font},{size},&H00FFFFFF,&H00FFFFFF,&H00101010,&H96000000,-1,0,0,0,100,100,{1 if upper else 0},0,1,{max(2, size // 18)},{max(1, size // 28)},{align},{int(W*0.08)},{int(W*0.08)},{margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events = []
    for c, tl0, tl_end in timeline:
        ws = clip_words(c)
        for ch in chunks(ws, max_words, max_chars):
            s = tl0 + (ch[0]["s"] - c["start"])
            e = tl0 + (ch[-1]["e"] - c["start"]) + 0.25
            s, e = max(tl0, s), min(tl_end, e)
            if e - s < 0.2:
                continue
            parts = []
            for w in ch:
                t = w["w"].upper() if upper else w["w"]
                t = t.replace("{", "(").replace("}", ")")
                key = norm(w["w"]).strip(".,!?;:\"'")
                parts.append(f"{{\\c{hi}}}{t}{{\\c&H00FFFFFF&}}" if key in KEYWORDS else t)
            events.append([s, e, " ".join(parts)])
    events.sort()
    for a, b in zip(events, events[1:]):       # sem sobreposição
        a[1] = min(a[1], b[0])
    lines = [f"Dialogue: 0,{_ts(s)},{_ts(e)},Default,,0,0,0,,{{\\fad(90,70)}}{t}" for s, e, t in events if e - s > 0.15]
    return head + "\n".join(lines) + "\n"
