"""Testes rápidos sem mídia: python3 tests/test_core.py (ou pytest)."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from testemunho import narrative, planner, subtitles, render


def _seg(t0, text, step=0.35):
    ws = [{"w": w, "s": round(t0 + i * step, 2), "e": round(t0 + i * step + 0.3, 2), "p": 0.9} for i, w in enumerate(text.split())]
    return {"start": ws[0]["s"], "end": ws[-1]["e"], "text": text, "avg_logprob": -0.2, "no_speech_prob": 0, "words": ws}


TXT = ["Eu comecei a beber e usar drogas muito cedo.", "Bom, é, então, né.", "Eu perdi meu emprego, minha casa e minha família.",
       "Foi quando conheci a igreja e senti a presença de Deus.", "Eu perdi emprego, casa, família, tudo.",
       "Hoje eu fui liberto e minha família foi restaurada.", "Se você está passando por isso, não desista."]


def units():
    t, segs = 0.0, []
    for x in TXT:
        segs.append(_seg(t, x)); t = segs[-1]["end"] + 1.0
    return narrative.analyze(narrative.build_units(segs))


def test_narrativa():
    u = units()
    assert "dispensavel" in u[1]["flags"]
    assert ("repetido" in u[2]["flags"]) != ("repetido" in u[4]["flags"])   # só um dos dois repetidos
    assert u[0]["phase"] == "antes" and u[3]["phase"] == "virada" and u[5]["phase"] == "depois" and u[6]["phase"] == "chamada"


def test_plano_sem_inventar_falas():
    u = units()
    plan = planner.build_plan(u, None, {"target_duration": 15, "open_with_hook": True, "zoom": True})
    src = {w["w"] for x in u for w in x["words"]}
    for c in plan["clips"]:
        assert all(w["w"] in src for w in c["words"])            # só palavras transcritas
        assert c["end"] > c["start"]
    body = [c for c in plan["clips"] if c["role"] == "corpo"]
    assert body == sorted(body, key=lambda c: c["start"])       # corpo em ordem cronológica
    ids = [i for c in plan["clips"] for i in c["unit_ids"]]
    assert 1 not in ids and not (2 in ids and 4 in ids)         # sem muleta / repetição
    for a, b in zip(plan["clips"], plan["clips"][1:]):
        assert (a["zoom1"], a["zoom0"]) != (b["zoom0"], b["zoom0"]) or b["transition"] != "corte"


def test_legendas():
    u = units()
    plan = planner.build_plan(u, None, {"target_duration": 30})
    tl, t = [], 0.0
    for c in plan["clips"]:
        d = c["end"] - c["start"]; tl.append((c, t, t + d)); t += d
    ass = subtitles.build_ass(tl, 1080, 1920, {"subtitle_uppercase": True})
    assert "Dialogue:" in ass and "DEUS" in ass and "\\c&H004EC1F2" in ass


def test_cor_limitada():
    f = render.color_filter({"mean": [100, 100, 100], "std": [40, 40, 40], "saturation": 0.3},
                            {"mean": [200, 120, 20], "std": [80, 40, 10], "saturation": 0.9}, 1.0)
    assert "+125.0" in f and "+75.0" in f and "*1.250" in f and "*0.850" in f   # deslocamento ±25 e contraste limitados


def test_iluminacao_e_voz():
    f = render.light_filter({"auto_light": True, "exposure": 0.2, "contrast": 10, "temperature": 40, "shadows": 10, "highlights": -10},
                            {"brightness": 60})
    assert "eq=gamma=" in f and "exposure=exposure=0.20" in f and "colortemperature=temperature=5500" in f and "curves=" in f
    a = render._audio_chain(3.0, {"voice_pitch": -3, "voice_formant": "alterar"})
    assert "rubberband=pitch=0.8409:formant=shifted" in a


def test_recorte_para_efeitos():
    from testemunho import vision_fx
    assert vision_fx.crop_for({"width": 1920, "height": 1080}, 1080, 1920, 0.5) == (606, 1080, 657, 0)
    assert vision_fx.crop_for({"width": 1920, "height": 1080}, 1920, 1080) == (1920, 1080, 0, 0)


def test_imagens_inseridas():
    u = units()
    plan = planner.build_plan(u, None, {"target_duration": 30, "open_with_hook": True})
    n = planner.assign_inserts(plan, ["/x/igreja_fachada.jpg", "/x/santa_ceia.jpg"])
    cl = plan["clips"]
    assert n >= 1 and not any(c.get("insert") for c in cl if c["role"] == "gancho")
    assert any("igreja" in c.get("insert", {}).get("path", "") and "igreja" in c["text"].lower() for c in cl)
    assert not any(cl[i].get("insert") and cl[i + 1].get("insert") for i in range(len(cl) - 1))


if __name__ == "__main__":
    for k, v in list(globals().items()):
        if k.startswith("test_"):
            v(); print("ok", k)
