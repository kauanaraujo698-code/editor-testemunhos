"""Versão web do Editor Inteligente de Testemunhos (Gradio).
Roda no Google Colab, Hugging Face Spaces ou localmente:  python3 web_app.py"""
import os, shutil, sys, time
from pathlib import Path
import gradio as gr
from testemunho import config, pipeline, planner, reference
from testemunho.narrative import PHASE_LABEL

COLS = ["Usar", "Início (s)", "Fim (s)", "Fase", "Legenda (pode corrigir a grafia)", "Imagem inserida"]


def _path(f):
    return f if isinstance(f, str) else (getattr(f, "name", None) or (f or {}).get("path") if f else None)


def _settings(p, dur, fmt, hook, zoom, subs, upper, color, light, bg_mode, bg_img, face_blur, light_face, pitch, anon,
              music, mvol, sfx, logo, logo_pos, event, ev_imgs, card_on, title, cta, addr, hours, card_bg):
    s = p["settings"]
    s.update(target_duration=float(dur or 0), format=fmt, resolution=1080, open_with_hook=hook, zoom=zoom,
             subtitles=subs, subtitle_uppercase=upper, color_match=color, light_preset=light,
             bg_mode=bg_mode, bg_image=_path(bg_img) or "", face_blur=face_blur, face_light=light_face / 100,
             voice_pitch=float(pitch), voice_formant="alterar" if anon else "preservar",
             music_path=_path(music) or "", music_volume=mvol / 100, sfx=sfx,
             logo_path=_path(logo) or "", logo_pos=logo_pos, event_preset=event or "",
             event_images=[_path(x) for x in (ev_imgs or [])], auto_inserts=True)
    s.update(config.LIGHT_PRESETS.get(light, {}))
    s["end_card"].update(enabled=card_on, title=title, cta=cta, line1=addr, line2=hours, bg_image=_path(card_bg) or "",
                         show_logo=True)
    pipeline.save(p)


def _table(p):
    return [[c["approved"], round(c["start"], 2), round(c["end"], 2), PHASE_LABEL.get(c["phase"], c["phase"]),
             c.get("text_override") or c["text"], Path(c["insert"]["path"]).name if c.get("insert") else ""]
            for c in p["plan"]["clips"]]


def analyze(raw, ref, *opts, progress=gr.Progress()):
    raw, ref = _path(raw), _path(ref)
    if not raw:
        raise gr.Error("Envie o vídeo bruto do testemunho.")
    p = pipeline.new_project(time.strftime("web_%Y%m%d_%H%M%S"), raw, ref)
    _settings(p, *opts)
    logs = []
    log = logs.append
    pipeline.analyze_raw(p, lambda v: progress(0.7 * v, desc="Transcrevendo e analisando a fala…"), log)
    pipeline.analyze_ref(p, lambda v: progress(0.7 + 0.25 * v, desc="Analisando a referência…"), log)
    pipeline.build_edit(p, log)
    trechos = "\n".join(f"{u['start']:6.1f}s  [{PHASE_LABEL[u['phase']]}] nota {u['score']:.1f}"
                        f"{'  ★impacto' if u['impact'] else ''}{'  (' + ', '.join(u['flags']) + ')' if u['flags'] else ''}  {u['text']}"
                        for u in p["units"])
    apoio = "\n".join(f"{s['clip']}: {s['sugestao']}" for s in p["plan"]["broll_suggestions"]) or "—"
    ref_txt = reference.describe(p["ref_profile"]) if p.get("ref_profile") else "Sem referência (perfil padrão)."
    return p["dir"], _table(p), "\n".join(logs), ref_txt, trechos, apoio, gr.update(interactive=True)


def render(pdir, table, quality, *opts, progress=gr.Progress()):
    if not pdir:
        raise gr.Error("Primeiro clique em '1 · Analisar e montar edição'.")
    p = pipeline.load(pdir)
    _settings(p, *opts)
    rows = table.values.tolist() if hasattr(table, "values") else table
    clips = p["plan"]["clips"]
    for c, r in zip(clips, rows):
        c["approved"] = bool(r[0])
        txt = str(r[4]).strip()
        c["text_override"] = txt if txt and txt != c["text"] else None
    pipeline.save(p)
    preview = quality.startswith("Prévia")
    out = Path(pdir) / ("previa.mp4" if preview else f"testemunho_{p['settings']['format'].replace(':', 'x')}_1080p.mp4")
    logs = []
    r = pipeline.export(p, out, preview=preview, progress=lambda v: progress(v, desc="Renderizando…"), log=logs.append)
    return str(out), str(out), "\n".join(logs)


with gr.Blocks(title="Editor Inteligente de Testemunhos") as app:
    gr.Markdown("# Editor Inteligente de Testemunhos\nEnvie o vídeo bruto e um vídeo de referência. A IA transcreve, "
                "escolhe os melhores trechos e monta a edição no estilo da referência — **sem inventar falas**.")
    pdir = gr.State("")
    with gr.Row():
        raw = gr.Video(label="Vídeo BRUTO do testemunho", sources=["upload"])
        ref = gr.Video(label="Vídeo de REFERÊNCIA (opcional)", sources=["upload"])
    with gr.Accordion("Ajustes de edição", open=True):
        with gr.Row():
            dur = gr.Slider(0, 300, 60, step=5, label="Duração alvo (s) — 0 = automática")
            fmt = gr.Radio(["9:16", "16:9"], value="9:16", label="Formato")
        with gr.Row():
            hook = gr.Checkbox(True, label="Abrir com frase de impacto")
            zoom = gr.Checkbox(True, label="Zooms e alternância de planos")
            subs = gr.Checkbox(True, label="Legendas")
            upper = gr.Checkbox(True, label="Legendas em caixa alta")
            color = gr.Checkbox(True, label="Cor baseada na referência")
    with gr.Accordion("Imagem, fundo, rosto e voz", open=False):
        with gr.Row():
            light = gr.Dropdown(list(config.LIGHT_PRESETS), value="Natural", label="Iluminação")
            light_face = gr.Slider(0, 100, 0, label="Luz no rosto")
        with gr.Row():
            bg_mode = gr.Dropdown([("Original", "nenhum"), ("Desfocar fundo (IA)", "desfocar"), ("Trocar por imagem (IA)", "imagem"),
                                   ("Chroma key (fundo verde)", "chroma")], value="nenhum", label="Fundo")
            bg_img = gr.Image(type="filepath", label="Imagem de fundo", height=140)
        with gr.Row():
            face_blur = gr.Checkbox(False, label="Desfocar rosto")
            pitch = gr.Slider(-6, 6, 0, step=1, label="Tom da voz (semitons)")
            anon = gr.Checkbox(False, label="Voz anônima (altera timbre)")
    with gr.Accordion("Trilha, logo, dia de propósito e encerramento", open=False):
        with gr.Row():
            music = gr.Audio(type="filepath", label="Trilha (opcional; sem ela é gerada uma trilha ambiente original)")
            mvol = gr.Slider(0, 60, 22, label="Volume da trilha")
            sfx = gr.Checkbox(True, label="Efeitos sonoros sutis")
        with gr.Row():
            logo = gr.Image(type="filepath", label="Logo (PNG transparente)", height=140)
            logo_pos = gr.Dropdown([("Superior direita", "sup_dir"), ("Superior esquerda", "sup_esq"),
                                    ("Inferior direita", "inf_dir"), ("Inferior esquerda", "inf_esq")], value="sup_dir", label="Posição do logo")
            event = gr.Dropdown([""] + list(config.EVENT_PRESETS), value="", label="Dia de propósito")
        ev_imgs = gr.File(file_count="multiple", file_types=["image"],
                          label="Imagens do propósito / igreja (o nome do arquivo orienta: ex. igreja_fachada.jpg)")
        card_on = gr.Checkbox(False, label="Finalizar com cartela")
        with gr.Row():
            title = gr.Textbox(label="Título (igreja ou propósito)")
            cta = gr.Textbox(label="Chamada")
        with gr.Row():
            addr = gr.Textbox(label="Endereço")
            hours = gr.Textbox(label="Dia e horários", placeholder="Ex.: Domingo · 7h · 9h30 · 12h · 18h")
        card_bg = gr.Image(type="filepath", label="Imagem de fundo da cartela (opcional)", height=140)

        def fill(ev):
            d = config.EVENT_PRESETS.get(ev)
            return (gr.update(value=d["title"]), gr.update(value=d["cta"]), gr.update(value=True)) if d else (gr.update(), gr.update(), gr.update())
        event.change(fill, event, [title, cta, card_on])

    opts = [dur, fmt, hook, zoom, subs, upper, color, light, bg_mode, bg_img, face_blur, light_face, pitch, anon,
            music, mvol, sfx, logo, logo_pos, event, ev_imgs, card_on, title, cta, addr, hours, card_bg]
    btn1 = gr.Button("1 · Analisar e montar edição", variant="primary")
    table = gr.Dataframe(headers=COLS, datatype=["bool", "number", "number", "str", "str", "str"], interactive=True,
                         label="Timeline (desmarque 'Usar' para rejeitar um plano; corrija a grafia da legenda se precisar)", wrap=True)
    with gr.Row():
        quality = gr.Radio(["Prévia rápida (540p)", "Final 1080p"], value="Prévia rápida (540p)", label="Qualidade")
        btn2 = gr.Button("2 · Renderizar vídeo", variant="primary", interactive=False)
    with gr.Row():
        video = gr.Video(label="Edição")
        with gr.Column():
            dl = gr.File(label="Baixar vídeo")
            log = gr.Textbox(label="Registro", lines=8)
    with gr.Accordion("Análises", open=False):
        ref_txt = gr.Textbox(label="Perfil da referência", lines=8)
        trechos = gr.Textbox(label="Trechos do testemunho", lines=12)
        apoio = gr.Textbox(label="Sugestões de imagens de apoio", lines=5)
    btn1.click(analyze, [raw, ref] + opts, [pdir, table, log, ref_txt, trechos, apoio, btn2])
    btn2.click(render, [pdir, table, quality] + opts, [video, dl, log])

if __name__ == "__main__":
    share = "--share" in sys.argv or "google.colab" in sys.modules or os.environ.get("COLAB_RELEASE_TAG")
    app.queue().launch(share=bool(share), server_name="0.0.0.0", allowed_paths=[str(config.APP_DIR)])
