"""Orquestração do projeto (usado pela interface e pela linha de comando)."""
import copy, json, re, time
from pathlib import Path
from . import config, narrative, planner, reference, render, transcribe, claude_ai
from .media import probe, read_wav

Log = print


def new_project(name, raw, ref):
    slug = re.sub(r"[^\w-]+", "_", name).strip("_") or time.strftime("projeto_%Y%m%d_%H%M%S")
    d = config.PROJECTS_DIR / slug
    d.mkdir(parents=True, exist_ok=True)
    p = {"name": name, "dir": str(d), "raw": str(Path(raw).resolve()), "ref": str(Path(ref).resolve()) if ref else "",
         "settings": copy.deepcopy(config.DEFAULT_SETTINGS), "units": [], "plan": None, "ref_profile": None,
         "raw_color": None, "claude": {}}
    save(p)
    return p


def save(p):
    Path(p["dir"], "projeto.json").write_text(json.dumps(p, ensure_ascii=False, indent=1))


def load(path):
    path = Path(path)
    p = json.loads((path / "projeto.json" if path.is_dir() else path).read_text())
    s = copy.deepcopy(config.DEFAULT_SETTINGS)
    card = {**s["end_card"], **p.get("settings", {}).get("end_card", {})}
    s.update(p.get("settings", {})); s["end_card"] = card; p["settings"] = s
    return p


def analyze_raw(p, progress=None, log=Log):
    probe(p["raw"])
    log("Transcrevendo o testemunho (Whisper local)…")
    segs = transcribe.transcribe(p["raw"], p["dir"], progress=progress)
    units = narrative.build_units(segs)
    wav, sr = read_wav(Path(p["dir"]) / "bruto_16k.wav")
    narrative.analyze(units, wav, sr)
    if p["settings"].get("use_claude") and claude_ai.available():
        log("Refinando análise narrativa com Claude (1 chamada)…")
        try:
            res = claude_ai.analyze_narrative(units, p["dir"])
            narrative.merge_claude(units, res)
            p["claude"]["resumo"] = res.get("resumo", "")
        except Exception as e:  # análise local continua válida
            log(f"Claude indisponível ({e}); mantendo análise local.")
    p["units"] = units
    p["raw_color"] = reference.raw_color_stats(p["raw"], p["dir"])
    save(p)
    log(f"{len(units)} trechos identificados; {sum(u['impact'] for u in units)} frases de impacto; "
        f"{sum('repetido' in u['flags'] for u in units)} repetições; {sum('dispensavel' in u['flags'] for u in units)} dispensáveis.")
    return units


def analyze_ref(p, progress=None, log=Log):
    if not p.get("ref"):
        log("Sem referência: usando perfil padrão.")
        return None
    log("Analisando a referência (cortes, cor, movimento, áudio)…")
    prof = reference.analyze_reference(p["ref"], p["dir"], progress)
    if p["settings"].get("use_claude") and claude_ai.available():
        log("Interpretando estilo da referência com Claude (1 chamada, 6 quadros)…")
        try:
            frames = reference.keyframes(p["ref"], p["dir"])
            st = claude_ai.analyze_reference_style(frames, prof, p["dir"])
            prof["ai_style"] = st
            p["settings"]["subtitle_uppercase"] = bool(st.get("legenda_maiusculas", True))
        except Exception as e:
            log(f"Claude indisponível ({e}); mantendo análise local.")
    p["ref_profile"] = prof
    save(p)
    log(reference.describe(prof))
    return prof


def build_edit(p, log=Log):
    if not p["units"]:
        raise ValueError("Analise o vídeo bruto primeiro.")
    p["plan"] = planner.build_plan(p["units"], p.get("ref_profile"), p["settings"])
    if p["settings"].get("auto_inserts") and p["settings"].get("event_images"):
        n = planner.assign_inserts(p["plan"], p["settings"]["event_images"])
        log(f"{n} imagem(ns) de apoio inseridas automaticamente.")
    save(p)
    log(f"Primeira edição: {len(p['plan']['clips'])} planos, ~{planner.plan_duration(p['plan']):.1f}s "
        f"(alvo {p['plan']['target']}s).")
    return p["plan"]


def export(p, out, fmt=None, res=None, preview=False, progress=None, cancel=None, log=Log):
    fmt = fmt or p["settings"]["format"]; res = res or p["settings"]["resolution"]
    log(f"Renderizando {'prévia' if preview else 'exportação'} {fmt} {'540p' if preview else f'{res}p'}…")
    r = render.render(p, out, fmt, res, preview, progress, cancel)
    log(f"Pronto: {r['path']} ({r['duration']:.1f}s, {r['size'][0]}x{r['size'][1]})")
    return r
