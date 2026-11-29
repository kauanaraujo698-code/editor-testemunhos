"""Renderização com FFmpeg: planos individuais (efeitos de visão, corte, zoom, cor, luz, voz, imagens inseridas)
-> montagem com transições + cartela final, legendas, logo, trilha com ducking, efeitos sonoros e loudness,
em um único encode final."""
import math, os, shutil, subprocess, textwrap, threading
from pathlib import Path
from . import config, music, vision_fx
from .media import probe, run_ffmpeg, FFmpegError, Cancelled, has_filter
from .subtitles import build_ass

TD = {"corte": 0.0, "dissolve": 0.4, "fade_preto": 0.7}
XF = {"dissolve": "fade", "fade_preto": "fadeblack"}
LOGO_POS = {"sup_dir": ("W-w-{m}", "{m}"), "sup_esq": ("{m}", "{m}"), "inf_dir": ("W-w-{m}", "H-h-{m}"),
            "inf_esq": ("{m}", "H-h-{m}")}


def output_size(fmt, res, preview=False):
    if preview:
        return (540, 960) if fmt == "9:16" else (960, 540)
    return config.RESOLUTIONS[fmt][res]


def supported_resolutions(fmt, raw_info):
    """1080p sempre; resoluções maiores só quando o material de origem tem detalhe suficiente."""
    W0, H0 = raw_info["width"], raw_info["height"]
    return [r for r, (w, h) in config.RESOLUTIONS[fmt].items() if r == 1080 or max(w / W0, h / H0) <= 1.05]


def font_file(family, bold=True):
    out = subprocess.run(["fc-match", "-f", "%{file}", f"{family}:{'bold' if bold else 'regular'}"], capture_output=True, text=True)
    return out.stdout.strip() or "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"


def color_filter(raw_stats, ref_color, strength):
    if not raw_stats or not ref_color or strength <= 0:
        return ""
    ex = []
    for i, ch in enumerate("rgb"):
        ms, ss = raw_stats["mean"][i], max(1.0, raw_stats["std"][i])
        mr, sr = ref_color["mean"][i], ref_color["std"][i]
        k = min(1.25, max(0.85, 1 + strength * (sr / ss - 1)))
        tgt = ms + max(-25, min(25, strength * (mr - ms)))
        ex.append(f"{ch}='clip((val-{ms:.1f})*{k:.3f}+{tgt:.1f},0,255)'")
    sat = min(1.25, max(0.85, 1 + strength * (ref_color["saturation"] / max(0.05, raw_stats["saturation"]) - 1)))
    return f"lutrgb={':'.join(ex)},eq=saturation={sat:.3f}:contrast=1.04"


def light_filter(s, raw_stats=None):
    """Iluminação: exposição automática + exposição, contraste, temperatura, sombras e realces."""
    f = []
    if s.get("auto_light") and raw_stats:
        b = max(0.05, min(0.95, raw_stats["brightness"] / 255))
        g = min(1.5, max(0.8, math.log(b) / math.log(0.45)))
        if abs(g - 1) > 0.03:
            f.append(f"eq=gamma={g:.3f}")
    if abs(s.get("exposure", 0)) > 0.01:
        f.append(f"exposure=exposure={s['exposure']:.2f}" if has_filter("exposure")
                 else f"eq=gamma={2 ** s['exposure']:.3f}")
    if s.get("contrast"):
        f.append(f"eq=contrast={1 + s['contrast'] / 100:.3f}")
    sh, hl = s.get("shadows", 0) / 50, s.get("highlights", 0) / 50
    if sh or hl:
        f.append(f"curves=all='0/{max(0, 0.05 * sh):.3f} 0.25/{0.25 + 0.07 * sh:.3f} 0.75/{0.75 + 0.07 * hl:.3f} 1/{min(1, 1 + 0.04 * hl):.3f}'")
    if s.get("temperature"):
        t = s["temperature"] / 100
        f.append(f"colortemperature=temperature={6500 - 25 * s['temperature']:.0f}:mix=0.6" if has_filter("colortemperature")
                 else f"colorbalance=rm={0.08 * t:.3f}:bm={-0.08 * t:.3f}:rh={0.05 * t:.3f}:bh={-0.05 * t:.3f}")
    return ",".join(f)


def _video_chain(clip, W, H, fx, color, light, vignette, preview):
    d = clip["end"] - clip["start"]
    z0, z1 = clip["zoom0"], clip["zoom1"]
    f = []
    if abs(z1 - z0) < 1e-3:
        z = z0
        f.append(f"scale=w={int(W * z) // 2 * 2}:h={int(H * z) // 2 * 2}:force_original_aspect_ratio=increase:force_divisible_by=2")
        f.append(f"crop={W}:{H}:x='(iw-ow)*{fx}':y='(ih-oh)*{0.5 if z <= 1.0 else 0.42}'")
    else:
        up = 1 if preview else 2
        f.append(f"scale=w={W * up}:h={H * up}:force_original_aspect_ratio=increase:force_divisible_by=2")
        f.append(f"crop={W * up}:{H * up}:x='(iw-ow)*{fx}':y='(ih-oh)/2'")
        n = max(1, int(d * config.FPS))
        f.append(f"zoompan=z='{z0}+({z1 - z0})*on/{n}':x='iw/2-(iw/zoom/2)':y='ih*0.45-(ih/zoom*0.45)'"
                 f":d=1:s={W}x{H}:fps={config.FPS}")
    f += [x for x in (color, light) if x]
    if vignette:
        f.append("vignette=angle=PI/6")
    f += [f"fps={config.FPS}", "setsar=1", "format=yuv420p"]
    return ",".join(f)


def _audio_chain(d, s):
    f = ["aresample=48000", "highpass=f=80"]
    if s.get("denoise", True):
        f.append("afftdn=nf=-25")
    if s.get("voice_pitch"):
        r = 2 ** (s["voice_pitch"] / 12)
        if has_filter("rubberband"):
            f.append(f"rubberband=pitch={r:.4f}:formant={'preserved' if s.get('voice_formant') == 'preservar' else 'shifted'}")
        else:   # alternativa sem rubberband: muda tom e timbre juntos
            f.append(f"asetrate={48000 * r:.0f},aresample=48000,atempo={1 / r:.4f}")
    f += ["equalizer=f=3000:t=q:w=1.2:g=2", "acompressor=threshold=0.08:ratio=3:attack=5:release=150:makeup=1.5",
          "afade=t=in:d=0.02", f"afade=t=out:st={max(0, d - 0.04):.3f}:d=0.04", "aformat=channel_layouts=stereo"]
    return ",".join(f)


def _insert_chain(ins, W, H, d, idx):
    """Imagem inserida sobre o plano (a fala continua): tela cheia com movimento lento, ou janela."""
    t0, dur = 0.25, max(0.8, min(d - 0.4, 4.0))
    fade = f"fade=t=in:st=0:d=0.35:alpha=1,fade=t=out:st={dur - 0.35:.2f}:d=0.35:alpha=1"
    if ins.get("mode") == "janela":
        w = int(W * (0.62 if H > W else 0.38)) // 2 * 2
        chain = (f"[{idx}:v]scale={w}:-2,pad=iw+12:ih+12:6:6:white,format=rgba,{fade},setpts=PTS-STARTPTS+{t0}/TB[ins]",
                 f"overlay=x=(W-w)/2:y=H*0.08:eof_action=pass")
    else:
        try:
            info = probe(ins["path"]); ar = info["width"] / info["height"]
        except Exception:
            ar = W / H
        if max(ar / (W / H), (W / H) / ar) > 1.4:      # proporção muito diferente: imagem inteira sobre fundo desfocado
            chain = (f"[{idx}:v]split[ia][ib];[ia]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
                     f"gblur=sigma=30,eq=brightness=-0.12[ibg];[ib]scale={int(W * 0.94) // 2 * 2}:{int(H * 0.94) // 2 * 2}:"
                     f"force_original_aspect_ratio=decrease[ifg];[ibg][ifg]overlay=(W-w)/2:(H-h)/2,format=rgba,{fade},"
                     f"setpts=PTS-STARTPTS+{t0}/TB[ins]", "overlay=0:0:eof_action=pass")
        else:
            chain = (f"[{idx}:v]scale={int(W * 1.12) // 2 * 2}:{int(H * 1.12) // 2 * 2}:force_original_aspect_ratio=increase,"
                     f"crop={W}:{H}:x='(iw-ow)*t/{dur:.2f}':y='(ih-oh)/2',format=rgba,{fade},setpts=PTS-STARTPTS+{t0}/TB[ins]",
                     "overlay=0:0:eof_action=pass")
    return chain, dur


def render_segment(raw, raw_info, c, seg, W, H, s, color, light, preview, cancel=None):
    d = c["end"] - c["start"]
    vq = ["-c:v", "libx264", "-preset", "ultrafast" if preview else "veryfast", "-crf", "26" if preview else "16",
          "-g", str(config.FPS), "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2"]
    vchain = _video_chain(c, W, H, s.get("frame_x", 0.5), color, light, s.get("vignette"), preview)
    fx = vision_fx.needs_fx(s)
    if fx:
        crop = vision_fx.crop_for(raw_info, W, H, s.get("frame_x", 0.5))   # processa só a área usada
        pw, ph = vision_fx.proc_size(raw_info, crop)
        inputs = ["-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{pw}x{ph}", "-r", str(config.FPS), "-i", "-",
                  "-ss", f"{c['start']:.3f}", "-t", f"{d:.3f}", "-i", str(raw)]
        aidx = 1
    else:
        inputs = ["-ss", f"{c['start']:.3f}", "-t", f"{d:.3f}", "-i", str(raw)]
        aidx = 0
    if not raw_info["has_audio"]:
        inputs += ["-f", "lavfi", "-t", f"{d:.3f}", "-i", "anullsrc=r=48000:cl=stereo"]
        aidx = len([x for x in inputs if x == "-i"]) - 1
    n_in = len([x for x in inputs if x == "-i"])
    ins = c.get("insert")
    if ins and Path(ins.get("path", "")).exists():
        ichain, idur = _insert_chain(ins, W, H, d, n_in)
        inputs += ["-loop", "1", "-t", f"{idur:.2f}", "-i", ins["path"]]
        graph = f"[0:v]{vchain}[base];{ichain[0]};[base][ins]{ichain[1]},format=yuv420p[v]"
    else:
        graph = f"[0:v]{vchain}[v]"
    cmd = ["ffmpeg", "-hide_banner", "-y", "-nostdin", "-v", "error", *inputs, "-filter_complex", graph,
           "-map", "[v]", "-map", f"{aidx}:a:0", "-af", _audio_chain(d, s), *vq, "-t", f"{d:.3f}", str(seg)]
    if not fx:
        run_ffmpeg(cmd[6:], cancel=cancel)
        return
    wr = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    err = []
    threading.Thread(target=lambda: err.append(wr.stderr.read()), daemon=True).start()
    try:
        vision_fx.pipe_range(raw, c["start"], d, raw_info, s, wr, cancel, crop=crop)
    except Exception:
        wr.kill(); raise
    finally:
        try:
            wr.stdin.close()
        except BrokenPipeError:
            pass
    wr.wait()
    if wr.returncode:
        raise FFmpegError("FFmpeg falhou:\n" + b"".join(err).decode()[-1500:])


def render_card(project, W, H, out, preview=False, last_t=None):
    """Cartela final: fundo (imagem ou último quadro desfocado), logo e textos animados."""
    s = project["settings"]; card = s["end_card"]; D = float(card.get("duration", 6))
    tmp = Path(out).parent
    if card.get("bg_image") and Path(card["bg_image"]).exists():
        inp = ["-loop", "1", "-t", f"{D}", "-i", card["bg_image"]]
        bg = (f"[0:v]scale={int(W * 1.1) // 2 * 2}:{int(H * 1.1) // 2 * 2}:force_original_aspect_ratio=increase,"
              f"crop={W}:{H}:x='(iw-ow)*(0.5+0.08*(t/{D}-0.5))':y='(ih-oh)/2',eq=brightness=-0.08,gblur=sigma=14")
    else:
        t = last_t if last_t is not None else 0
        inp = ["-ss", f"{max(0, t):.2f}", "-i", project["raw"]]
        bg = (f"[0:v]trim=end_frame=1,loop=loop=-1:size=1,trim=duration={D},setpts=N/{config.FPS}/TB,"
              f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},gblur=sigma=28,eq=brightness=-0.22")
    f = [bg + f",drawbox=x=0:y=0:w=iw:h=ih:color=black@0.40:t=fill,fps={config.FPS},format=yuv420p[bg]"]
    cur, n = "[bg]", 1
    unit = min(W, H)
    y = H * (0.36 if H > W else 0.30)
    logo = s.get("logo_path")
    if card.get("show_logo") and logo and Path(logo).exists():
        inp += ["-loop", "1", "-t", f"{D}", "-i", logo]
        lw = int(unit * 0.34) // 2 * 2
        f.append(f"[{n}:v]scale={lw}:-2,format=rgba,fade=t=in:st=0.2:d=0.6:alpha=1[lg]")
        f.append(f"{cur}[lg]overlay=x=(W-w)/2:y={int(H * (0.14 if H > W else 0.08))}[c{n}]")
        cur = f"[c{n}]"; n += 1
        y = H * (0.42 if H > W else 0.50)
    bold, reg = font_file(s.get("subtitle_font", "DejaVu Sans")), font_file(s.get("subtitle_font", "DejaVu Sans"), False)
    hi = s.get("highlight_color", "#F2C14E").lstrip("#")
    items = [(card.get("title"), bold, 0.085, "white"), (card.get("cta"), bold, 0.055, "0x" + hi),
             (card.get("line1"), reg, 0.045, "0xEDEDED"), (card.get("line2"), reg, 0.045, "0xEDEDED")]
    k, txt = 0, []
    for text, font, size, col in items:
        if not text:
            continue
        fs = int(unit * size)
        for line in textwrap.wrap(text, max(8, int(W * 0.86 / (fs * 0.56)))) or [""]:
            tf = tmp / f"card_{k}.txt"; tf.write_text(line, encoding="utf-8")
            delay = 0.5 + 0.25 * len(txt)
            txt.append(f"drawtext=fontfile='{font}':textfile='{tf}':fontsize={fs}:fontcolor={col}:x=(w-text_w)/2:y={int(y)}"
                       f":borderw={max(1, fs // 22)}:bordercolor=black@0.6:alpha='min(1,max(0,(t-{delay:.2f})/0.5))'")
            y += fs * 1.35; k += 1
        y += fs * 0.5
    f.append(f"{cur}{','.join(txt) if txt else 'null'}[v]")
    inp += ["-f", "lavfi", "-t", f"{D}", "-i", "anullsrc=r=48000:cl=stereo"]
    run_ffmpeg([*inp, "-filter_complex", ";".join(f), "-map", "[v]", "-map", f"{n}:a", "-t", f"{D}",
                "-c:v", "libx264", "-preset", "ultrafast" if preview else "veryfast", "-crf", "26" if preview else "16",
                "-r", config.FPS, "-c:a", "aac", "-b:a", "192k", "-ar", 48000, "-ac", 2, out])
    return out


def render(project, out_path, fmt="9:16", res=1080, preview=False, progress=None, cancel=None):
    plan, settings = project["plan"], project["settings"]
    raw = project["raw"]
    raw_info = probe(raw)
    W, H = output_size(fmt, res, preview)
    clips = [c for c in plan["clips"] if c["approved"]]
    if not clips:
        raise ValueError("Nenhum plano aprovado na timeline.")
    tmp = Path(project["dir"]) / ("render_previa" if preview else "render_tmp")
    shutil.rmtree(tmp, ignore_errors=True); tmp.mkdir(parents=True)
    prog = progress or (lambda v: None)
    color = color_filter(project.get("raw_color"), (project.get("ref_profile") or {}).get("color"),
                         settings["color_strength"]) if settings.get("color_match") else ""
    light = light_filter(settings, project.get("raw_color"))

    # 1) planos individuais
    segs, durs = [], []
    for i, c in enumerate(clips):
        seg = tmp / f"p{i:03d}.mp4"
        render_segment(raw, raw_info, c, seg, W, H, settings, color, light, preview, cancel)
        segs.append(seg); durs.append(probe(seg)["duration"])
        prog(0.6 * (i + 1) / len(clips))
    card = settings.get("end_card", {})
    if card.get("enabled") and (card.get("title") or card.get("cta") or card.get("line1")):
        seg = tmp / "cartela.mp4"
        render_card(project, W, H, seg, preview, last_t=clips[-1]["end"] - 0.1)
        segs.append(seg); durs.append(probe(seg)["duration"])
        clips = clips + [{"id": "cartela", "transition": "fade_preto", "words": [], "start": 0, "end": durs[-1], "role": "cartela"}]

    # 2) montagem + legendas + logo + trilha + sfx em um encode final
    inputs, fc = [], []
    for s in segs:
        inputs += ["-i", s.name]
    for i in range(len(segs)):
        fc.append(f"[{i}:v]settb=AVTB,setpts=PTS-STARTPTS[v{i}]")
        fc.append(f"[{i}:a]asettb=AVTB,asetpts=PTS-STARTPTS[a{i}]")
    cv, ca, acc = "[v0]", "[a0]", durs[0]
    timeline = [(clips[0], 0.0, durs[0])]
    trans_points = []
    for i in range(1, len(segs)):
        tr = clips[i]["transition"]
        td = min(TD[tr], durs[i] / 3, acc / 3)
        if tr == "corte" or td < 0.05:
            fc.append(f"{cv}{ca}[v{i}][a{i}]concat=n=2:v=1:a=1[cv{i}][ca{i}]")
            start = acc
        else:
            fc.append(f"{cv}[v{i}]xfade=transition={XF[tr]}:duration={td:.3f}:offset={acc - td:.3f}[cv{i}]")
            fc.append(f"{ca}[a{i}]acrossfade=d={td:.3f}:c1=tri:c2=tri[ca{i}]")
            start = acc - td
            trans_points.append((start, tr))
        cv, ca = f"[cv{i}]", f"[ca{i}]"
        acc = start + durs[i]
        timeline.append((clips[i], start, acc))
    T = acc
    t_card = next((s for c, s, e in timeline if c.get("role") == "cartela"), T)
    vlast = f"{cv}fade=t=in:st=0:d=0.4,fade=t=out:st={max(0, T - 0.9):.3f}:d=0.9"
    if settings.get("subtitles", True):
        pos = (project.get("ref_profile") or {}).get("edit", {}).get("caption_position", "inferior")
        (tmp / "legendas.ass").write_text(build_ass([x for x in timeline if x[0].get("role") != "cartela"], W, H, settings, pos),
                                          encoding="utf-8")
        vlast += ",ass=legendas.ass:fontsdir=/usr/share/fonts"
    n = len(segs)
    logo = settings.get("logo_path")
    if logo and Path(logo).exists():
        inputs += ["-loop", "1", "-i", str(Path(logo).resolve())]
        lw = int(min(W, H) * settings.get("logo_size", 0.14) * (1.6 if H > W else 1.0)) // 2 * 2
        m = int(min(W, H) * 0.045)
        x, y = (v.format(m=m) for v in LOGO_POS.get(settings.get("logo_pos", "sup_dir"), LOGO_POS["sup_dir"]))
        if H > W and settings.get("logo_pos", "sup_dir").startswith("sup"):
            y = str(int(H * 0.07))                     # abaixo da área de interface de Reels/TikTok
        end = t_card if card.get("show_logo") and t_card < T else T
        fc.append(f"[{n}:v]scale={lw}:-2,format=rgba,colorchannelmixer=aa={settings.get('logo_opacity', 0.85):.2f}[logo]")
        fc.append(f"{vlast}[vs]")
        fc.append(f"[vs][logo]overlay=x={x}:y={y}:shortest=0:eof_action=repeat:enable='lt(t,{end:.2f})',format=yuv420p[vout]")
        n += 1
    else:
        fc.append(vlast + "[vout]")

    mix = ["[voz]"]
    fc.append(f"{ca}asplit=2[voz][sc]")
    mpath = choose_music(project, T)
    if mpath:
        inputs += ["-stream_loop", "-1", "-i", str(mpath)]
        mv = settings.get("music_volume", 0.22)
        fc.append(f"[{n}:a]aresample=48000,aformat=channel_layouts=stereo,atrim=0:{T:.3f},asetpts=PTS-STARTPTS,"
                  f"volume={mv},afade=t=in:d=2,afade=t=out:st={max(0, T - 3):.3f}:d=3[mus]")
        fc.append("[mus][sc]sidechaincompress=threshold=0.03:ratio=6:attack=40:release=700[musd]")
        mix.append("[musd]"); n += 1
    else:
        fc.append("[sc]anullsink")
    if settings.get("sfx", True) and trans_points:
        wh = Path(project["dir"]) / "sfx_whoosh.wav"
        if not wh.exists():
            music.generate_sfx(wh, "whoosh")
        for k, (t0, tr) in enumerate(trans_points):
            inputs += ["-i", str(wh)]
            ms = int(max(0, t0 - 0.35) * 1000)
            fc.append(f"[{n}:a]aresample=48000,aformat=channel_layouts=stereo,volume={0.28 if tr == 'fade_preto' else 0.16},"
                      f"adelay={ms}|{ms}[sfx{k}]")
            mix.append(f"[sfx{k}]"); n += 1
    fc.append(f"{''.join(mix)}amix=inputs={len(mix)}:normalize=0:duration=first,"
              f"loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000[aout]")
    graph = tmp / "graph.txt"
    graph.write_text(";\n".join(fc))
    out_path = Path(out_path).resolve()
    enc = (["-c:v", "libx264", "-preset", "ultrafast", "-crf", 28] if preview else
           ["-c:v", "libx264", "-preset", "medium", "-crf", 18, "-profile:v", "high"])
    cwd = os.getcwd(); os.chdir(tmp)
    try:
        run_ffmpeg([*inputs, "-filter_complex_script", graph.name, "-map", "[vout]", "-map", "[aout]", *enc,
                    "-pix_fmt", "yuv420p", "-r", config.FPS, "-c:a", "aac", "-b:a", "192k",
                    "-movflags", "+faststart", "-t", f"{T:.3f}", out_path],
                   duration=T, progress=lambda v: prog(0.6 + 0.4 * v), cancel=cancel)
    finally:
        os.chdir(cwd)
    prog(1.0)
    return {"path": str(out_path), "duration": T, "size": (W, H), "music": str(mpath) if mpath else None,
            "timeline": [(c["id"], round(s, 3), round(e, 3)) for c, s, e in timeline]}


def still_preview(project, t, out_png):
    """Quadro único com efeitos de visão + cor + iluminação (feedback imediato na interface)."""
    import cv2
    s = project["settings"]; info = probe(project["raw"])
    f = vision_fx.still(project["raw"], t, info, s)
    tmp = Path(out_png).with_suffix(".src.png")
    cv2.imwrite(str(tmp), cv2.cvtColor(f, cv2.COLOR_RGB2BGR))
    chain = [x for x in (color_filter(project.get("raw_color"), (project.get("ref_profile") or {}).get("color"),
                                      s["color_strength"]) if s.get("color_match") else "",
                         light_filter(s, project.get("raw_color")), "vignette=angle=PI/6" if s.get("vignette") else "") if x]
    run_ffmpeg(["-i", tmp, "-vf", ",".join(chain) or "null", "-frames:v", 1, "-update", 1, out_png])
    tmp.unlink()
    return out_png


def card_preview(project, out_png, fmt="9:16"):
    W, H = output_size(fmt, 1080, True)
    tmp = Path(project["dir"]) / "cartela_previa.mp4"
    clips = [c for c in (project.get("plan") or {}).get("clips", []) if c["approved"]]
    render_card(project, W, H, tmp, True, last_t=clips[-1]["end"] - 0.1 if clips else 1.0)
    D = float(project["settings"]["end_card"].get("duration", 6))
    run_ffmpeg(["-ss", f"{max(0, D - 0.5):.2f}", "-i", tmp, "-frames:v", 1, "-update", 1, out_png])
    return out_png


def choose_music(project, T):
    s = project["settings"]
    if s.get("music_path") == "nenhuma":
        return None
    if s.get("music_path") and Path(s["music_path"]).exists():
        return Path(s["music_path"])
    bpm = (project.get("ref_profile") or {}).get("audio", {}).get("bpm", 68)
    track = music.choose_track(bpm)
    if track:
        return track
    pad = Path(project["dir"]) / f"trilha_ambiente_{int(T) + 4}s.wav"
    if not pad.exists():
        music.generate_pad(pad, T + 4, bpm=bpm if 55 <= bpm <= 85 else 66)
    return pad
