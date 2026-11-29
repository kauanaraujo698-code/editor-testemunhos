"""Análise narrativa local: unidades de fala, fase da história, emoção, impacto, repetição."""
import re, unicodedata
import numpy as np

PHASES = ["antes", "virada", "depois", "chamada"]
PHASE_LABEL = {"antes": "Antes (luta)", "virada": "Virada (fé)", "depois": "Depois (vitória)",
               "chamada": "Chamada final"}


def norm(t):
    t = unicodedata.normalize("NFD", t.lower())
    return "".join(c for c in t if unicodedata.category(c) != "Mn")


LEX = {
    "antes": ["vicio", "droga", "beb", "alcool", "cocaina", "crack", "depress", "doenca", "cancer",
              "hospital", "morte", "morrer", "suicid", "tirar a minha", "tirar minha", "perdi", "sofri",
              "sofrimento", "chorava", "chorando", "fundo do poco", "sozinh", "na rua", "divida",
              "desespero", "separ", "traicao", "traiu", "angustia", "medo", "miseria", "pres",
              "violencia", "briga", "nao via", "sem saida", "destruid", "humilh", "falid", "vazio",
              "ansiedade", "panico", "insonia", "abandon", "doente", "ruim", "pior"],
    "virada": ["foi quando", "conheci", "cheguei na", "cheguei a igreja", "convid", "igreja", "universal",
               "reuniao", "reunioes", "obreir", "pastor", "bispo", "corrente", "proposito", "fogueira",
               "decidi", "entreguei", "sacrificio", "oracao", "batismo", "espirito santo", "senti a presenca",
               "comecei a ir", "comecei a participar", "aos poucos", "foi saindo", "fui entendendo", "passei a", "programa", "jornal", "tv", "radio", "palavra"],
    "depois": ["hoje", "atualmente", "restaur", "transform", "liberto", "libertad", "libertacao", "cura",
               "curad", "milagre", "vitoria", "venci", "paz", "feliz", "felicidade", "empresa", "casad",
               "nova vida", "gratid", "conquist", "prosper", "abencoad", "mudou", "renov", "salv"],
    "chamada": ["voce que", "se voce", "nao desista", "existe uma saida", "existe saida", "venha",
                "faca como eu", "voce tambem", "pode mudar", "a sua vida"],
}
EMOTION = ["chorava", "chorei", "lagrima", "suicid", "morte", "morrer", "desespero", "deus", "jesus",
           "milagre", "liberto", "restaur", "transform", "fundo do poco", "nao via", "sozinh", "filhos",
           "familia", "mae", "pai", "esposa", "marido", "vida"]
FILLERS = {"ne", "e", "entao", "tipo", "assim", "bom", "ah", "ha", "eh", "hum", "uhm", "aham", "bem",
           "olha", "nossa", "sabe", "ta", "ok", "enfim"}
STOP = FILLERS | {"o", "a", "os", "as", "um", "uma", "de", "do", "da", "dos", "das", "em", "no", "na",
                  "nos", "nas", "que", "eu", "me", "meu", "minha", "meus", "minhas", "se", "com", "por",
                  "pra", "para", "foi", "era", "eu", "mais", "mas", "muito", "isso", "ele", "ela", "lhe"}
BROLL = {
    "hospital": "imagens de hospital / corredor (sem identificar pacientes)", "rua": "rua à noite, morador de rua (silhueta)",
    "bebida": "copo/garrafa de bebida em mesa", "beb": "copo/garrafa de bebida em mesa", "droga": "ambiente escuro, mãos trêmulas (sem mostrar droga)",
    "igreja": "fachada / interior da igreja", "universal": "fachada / interior da igreja", "reuniao": "reunião na igreja, pessoas orando",
    "famil": "fotos de família do entrevistado", "filhos": "fotos dos filhos (com autorização)", "esposa": "fotos do casal",
    "empresa": "imagens da empresa / trabalho atual", "casa": "casa / lar atual", "jornal": "close de jornal / folheto", "praca": "praça pública",
    "biblia": "Bíblia aberta", "oracao": "mãos em oração", "trabalho": "rotina de trabalho atual",
}


def _hits(nt, words):
    return sum(nt.count(k) for k in words)


def _tokens(t):
    return re.findall(r"[a-z0-9]+", norm(t))


def build_units(segments, max_len=14.0, gap_split=0.6):
    """Divide a transcrição em frases (unidades) usando pontuação e pausas."""
    words = [w for s in segments for w in s["words"]]
    conf = {}
    for s in segments:
        for w in s["words"]:
            conf[id(w)] = s["avg_logprob"]
    units, cur = [], []
    for i, w in enumerate(words):
        cur.append(w)
        nxt = words[i + 1] if i + 1 < len(words) else None
        gap = (nxt["s"] - w["e"]) if nxt else 9
        dur = w["e"] - cur[0]["s"]
        if (w["w"][-1:] in ".!?" and dur > 1.0) or gap >= gap_split or dur >= max_len or not nxt:
            units.append(cur); cur = []
    out = []
    for i, ws in enumerate(units):
        out.append({"id": i, "start": ws[0]["s"], "end": ws[-1]["e"],
                    "text": " ".join(w["w"] for w in ws).strip(), "words": ws,
                    "logprob": float(np.mean([conf.get(id(w), -0.5) for w in ws]))})
    return out


def analyze(units, wav=None, sr=16000):
    """Adiciona fase, nota (0-10), impacto, flags e motivo a cada unidade."""
    n = len(units)
    if not n:
        return units
    total = units[-1]["end"] - units[0]["start"] or 1
    energies = []
    for u in units:
        if wav is not None:
            seg = wav[int(u["start"] * sr): int(u["end"] * sr)]
            energies.append(20 * np.log10(np.sqrt(np.mean(seg ** 2)) + 1e-6) if len(seg) else -60)
        else:
            energies.append(0.0)
    e = np.array(energies); ez = (e - e.mean()) / (e.std() + 1e-6)
    for i, u in enumerate(units):
        nt = norm(u["text"]); toks = _tokens(u["text"])
        pos = (u["start"] - units[0]["start"]) / total
        prior = {"antes": max(0, 1 - pos / 0.45), "virada": 1 - min(1, abs(pos - 0.5) / 0.3),
                 "depois": max(0, (pos - 0.45) / 0.55), "chamada": max(0, (pos - 0.8) / 0.2) * 0.8}
        kw = {p: _hits(nt, LEX[p]) for p in PHASES}
        sc = {p: kw[p] * 1.0 + prior[p] * 0.9 for p in PHASES}
        u["phase"] = max(sc, key=sc.get)
        dur = u["end"] - u["start"]
        content = [t for t in toks if t not in STOP]
        filler_ratio = sum(t in FILLERS for t in toks) / max(1, len(toks))
        pause_after = (units[i + 1]["start"] - u["end"]) if i + 1 < n else 1.0
        emo = _hits(nt, EMOTION)
        kws = sum(kw.values())
        flags, why = [], []
        score = 3.0 + min(3.0, kws * 0.9) + min(2.0, emo * 0.6)
        if kws: why.append(f"{kws} termo(s) narrativos")
        if emo: why.append("carga emocional")
        if ez[i] > 0.8: score += 0.6; why.append("voz mais intensa")
        if pause_after > 0.9 and dur > 1.5: score += 0.5; why.append("pausa expressiva")
        if "eu" in toks: score += 0.3
        if u["logprob"] < -1.0: score -= 1.5; flags.append("baixa_clareza"); why.append("áudio pouco claro")
        if filler_ratio > 0.45 or len(content) < 2:
            score -= 3; flags.append("dispensavel"); why.append("só muletas/vazio")
        if dur < 0.8: score -= 1
        u["impact"] = bool(3 <= len(toks) <= 18 and (kws + emo) >= 2 and "dispensavel" not in flags)
        if u["impact"]: score += 1.0; why.append("frase de impacto")
        u["content"] = sorted(set(content))
        u["score"] = round(float(np.clip(score, 0, 10)), 2)
        u["flags"] = flags
        u["reason"] = ", ".join(why) or "fala neutra"
        u["broll"] = sorted({v for k, v in BROLL.items() if k in nt})
    # repetições: sobreposição de palavras de conteúdo; marca o trecho com menos informação (empate: o posterior)
    for i in range(n):
        a = set(units[i]["content"])
        for j in range(i):
            b = set(units[j]["content"])
            inter = len(a & b)
            if inter >= 3 and inter / min(len(a), len(b)) >= 0.6:
                worse, other = (units[i], units[j]) if len(a) <= len(b) else (units[j], units[i])
                if "repetido" not in worse["flags"] and "repetido" not in other["flags"]:
                    worse["flags"].append("repetido"); worse["score"] = max(0, worse["score"] - 2)
                    worse["reason"] += f"; repete o trecho {other['id']}"
    return units


def merge_claude(units, result):
    """Combina a análise do Claude (opcional) com a local. Não altera textos."""
    by = {u["id"]: u for u in units}
    for r in result.get("unidades", []):
        u = by.get(r["id"])
        if not u:
            continue
        if r.get("fase") in PHASES:
            u["phase"] = r["fase"]
        u["score"] = round(0.5 * u["score"] + 0.5 * float(r.get("nota", u["score"])), 2)
        u["impact"] = bool(r.get("impacto", u["impact"]))
        if r.get("dispensavel") and "dispensavel" not in u["flags"]:
            u["flags"].append("dispensavel")
        if r.get("motivo"):
            u["reason"] = "IA: " + r["motivo"]
    return units
