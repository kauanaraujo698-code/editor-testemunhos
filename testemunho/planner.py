"""Montagem automática: seleção de trechos, ordem narrativa, cortes precisos, zooms e transições."""
import copy
from pathlib import Path

PAD_IN, PAD_OUT = 0.10, 0.22


def _usable(u):
    return not ({"dispensavel", "repetido"} & set(u["flags"]))


def target_duration(settings, ref_profile, units):
    if settings.get("target_duration"):
        return float(settings["target_duration"])
    spoken = sum(u["end"] - u["start"] for u in units if _usable(u))
    ref = ref_profile["duration"] if ref_profile else 90
    return float(min(spoken, max(45, min(180, ref))))


def select(units, target, hook=True):
    """Retorna (gancho, corpo). Corpo em ordem cronológica cobrindo as fases da história."""
    pool = [u for u in units if _usable(u) and u["score"] >= 3.5]
    chosen, total = {}, 0.0
    dur = lambda u: u["end"] - u["start"]
    hook_u = None
    if hook:
        cands = [u for u in pool if u["impact"] and u["phase"] in ("virada", "depois", "antes") and dur(u) <= 9]
        cands.sort(key=lambda u: -u["score"])
        if cands:
            hook_u = cands[0]; total += dur(hook_u)
    for ph in ("antes", "virada", "depois", "chamada"):   # garante o arco narrativo
        best = sorted((u for u in pool if u["phase"] == ph and u is not hook_u), key=lambda u: -u["score"])
        if best and total + dur(best[0]) + 0.3 <= target * 1.05:
            chosen[best[0]["id"]] = best[0]; total += dur(best[0]) + 0.3
    for u in sorted(pool, key=lambda u: -u["score"]):
        if u["id"] in chosen or u is hook_u:
            continue
        if total + dur(u) + 0.3 <= target:
            chosen[u["id"]] = u; total += dur(u) + 0.3
    return hook_u, sorted(chosen.values(), key=lambda u: u["start"])


def _groups(body, units):
    """Agrupa unidades consecutivas na fonte (fluxo natural da fala)."""
    nxt = {u["id"]: (units[i + 1] if i + 1 < len(units) else None) for i, u in enumerate(units)}
    groups = []
    for u in body:
        if groups and nxt.get(groups[-1][-1]["id"]) is u and u["start"] - groups[-1][-1]["end"] < 1.2:
            groups[-1].append(u)
        else:
            groups.append([u])
    return groups


def _split_words(words, shot_len):
    """Divide uma sequência de palavras em planos de ~shot_len, cortando na maior pausa próxima."""
    shots, cur = [], []
    for i, w in enumerate(words):
        cur.append(w)
        d = w["e"] - cur[0]["s"]
        rest = words[-1]["e"] - w["e"]
        if d >= shot_len and rest >= shot_len * 0.6 and i + 1 < len(words):
            gap = words[i + 1]["s"] - w["e"]
            if gap >= 0.12 or w["w"][-1:] in ",.!?" or d >= shot_len * 1.6:
                shots.append(cur); cur = []
    if cur:
        shots.append(cur)
    return shots


def build_plan(units, ref_profile, settings, all_words_end=None):
    e = (ref_profile or {}).get("edit", {"shot_len": 4.0, "zoom_amount": 0.08, "push_in": False,
                                          "transition": "dissolve"})
    target = target_duration(settings, ref_profile, units)
    hook_u, body = select(units, target, settings.get("open_with_hook", True))
    by_id = {u["id"]: i for i, u in enumerate(units)}
    clips, k = [], 0
    zoom_on = settings.get("zoom", True)
    za = e["zoom_amount"]
    state = {"close": True, "pushed": False}

    def make(group, role, transition):
        nonlocal k
        first, last = group[0], group[-1]
        prev_end = units[by_id[first["id"]] - 1]["end"] if by_id[first["id"]] > 0 else 0
        nxt = units[by_id[last["id"]] + 1]["start"] if by_id[last["id"]] + 1 < len(units) else last["end"] + 1
        out = []
        pieces = []
        for u in group:                     # planos respeitam o fim das frases
            for ws in _split_words(u["words"], e["shot_len"]):
                if pieces and (ws[-1]["e"] - ws[0]["s"] < 1.6 or pieces[-1][-1]["e"] - pieces[-1][0]["s"] < 1.6):
                    pieces[-1] = pieces[-1] + ws
                else:
                    pieces.append(ws)
        for j, ws in enumerate(pieces):
            start = ws[0]["s"] - (min(PAD_IN, max(0.02, (ws[0]["s"] - prev_end) / 2)) if j == 0 else 0)
            end = ws[-1]["e"]
            u_src = next((u for u in group if u["start"] - 0.05 <= ws[0]["s"] <= u["end"] + 0.05), first)
            emotional = u_src["score"] >= 7 and u_src["phase"] in ("antes", "virada")
            state["close"] = not state["close"]          # planos consecutivos sempre com enquadramento diferente
            base = 1.0 + (za if state["close"] else 0)
            push = zoom_on and (role == "gancho" or (emotional and e.get("push_in", True) and not state["pushed"]))
            state["pushed"] = push
            if not zoom_on:
                z0 = z1 = 1.0
            elif push:
                z0, z1 = base, base + 0.05                  # aproximação lenta (emoção)
            else:
                z0 = z1 = base
            out.append({"id": f"c{k}", "start": round(max(0, start), 3), "end": round(end, 3),
                        "words": copy.deepcopy(ws), "text": " ".join(w["w"] for w in ws),
                        "phase": u_src["phase"], "score": u_src["score"], "unit_ids": [u["id"] for u in group],
                        "role": role, "zoom0": round(z0, 3), "zoom1": round(z1, 3),
                        "transition": transition if j == 0 else "corte", "approved": True,
                        "reason": u_src["reason"], "broll": u_src.get("broll", []), "text_override": None})
            k += 1
        # folga final só no último plano do grupo (respiração), sem invadir a próxima fala
        out[-1]["end"] = round(min(out[-1]["end"] + PAD_OUT, nxt - 0.05), 3)
        for a, b in zip(out, out[1:]):      # planos contíguos: sem lacuna nem sobreposição
            a["end"] = b["start"] = round((a["end"] + b["start"]) / 2, 3)
        return out

    if hook_u:
        clips += make([hook_u], "gancho", "corte")
    prev_phase = None
    for gi, g in enumerate(_groups(body, units)):
        if gi == 0:
            tr = "fade_preto" if hook_u else "corte"
        elif g[0]["phase"] != prev_phase:
            tr = e["transition"]                      # mudança de bloco narrativo
        else:
            tr = "dissolve" if e["transition"] != "corte" else "corte"
        clips += make(g, "corpo", tr)
        prev_phase = g[-1]["phase"]
    suggestions = []
    for c in clips:
        for b in c["broll"]:
            suggestions.append({"clip": c["id"], "sugestao": b})
    return {"target": round(target, 1), "clips": clips, "broll_suggestions": suggestions,
            "hook_id": hook_u["id"] if hook_u else None}


def plan_duration(plan, trans_dur=None):
    trans_dur = trans_dur or {"corte": 0.0, "dissolve": 0.4, "fade_preto": 0.7}
    cl = [c for c in plan["clips"] if c["approved"]]
    total = sum(c["end"] - c["start"] for c in cl)
    total -= sum(trans_dur[c["transition"]] for c in cl[1:])
    return max(0.0, total)


def clip_from_unit(u, uid):
    """Cria um plano a partir de um trecho (para inclusão manual na timeline)."""
    return {"id": f"m{uid}", "start": round(max(0, u["start"] - PAD_IN), 3), "end": round(u["end"] + PAD_OUT, 3),
            "words": copy.deepcopy(u["words"]), "text": u["text"], "phase": u["phase"], "score": u["score"],
            "unit_ids": [u["id"]], "role": "corpo", "zoom0": 1.0, "zoom1": 1.0, "transition": "corte",
            "approved": True, "reason": "adicionado manualmente", "broll": u.get("broll", []), "text_override": None}


def assign_inserts(plan, images, max_ratio=0.3):
    """Distribui imagens (ex.: fotos do dia de propósito, igreja, família) pelos planos.
    1º: nome do arquivo combina com o assunto do plano; 2º: imagens gerais nos blocos virada/chamada.
    Nunca no gancho; no máximo ~30% dos planos; sem dois planos seguidos com imagem."""
    from .narrative import norm
    imgs = [p for p in images if p]
    if not imgs:
        return 0
    clips = plan["clips"]
    limit = max(1, int(len(clips) * max_ratio))
    used, count = set(), 0
    for c in clips:
        c.pop("insert", None)

    def free(i):
        return clips[i]["role"] != "gancho" and not any(
            "insert" in clips[j] for j in (i - 1, i + 1) if 0 <= j < len(clips)) and "insert" not in clips[i]

    for i, c in enumerate(clips):                       # correspondência por assunto
        if count >= limit:
            break
        subject = norm(c["text"] + " " + " ".join(c.get("broll", [])))
        for p in imgs:
            words = [w for w in norm(Path(p).stem).replace("-", "_").split("_") if len(w) > 3]
            if p not in used and words and any(w in subject for w in words) and free(i):
                c["insert"] = {"path": p, "mode": "tela_cheia", "auto": True}; used.add(p); count += 1
                break
    rest = [p for p in imgs if p not in used]
    for i, c in enumerate(clips):                       # imagens gerais do evento
        if not rest or count >= limit:
            break
        if c["phase"] in ("virada", "chamada") and free(i) and c["end"] - c["start"] >= 2.0:
            c["insert"] = {"path": rest.pop(0), "mode": "tela_cheia", "auto": True}; count += 1
    return count
