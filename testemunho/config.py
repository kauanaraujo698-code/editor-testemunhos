import os
from pathlib import Path

APP_DIR = Path(os.environ.get("TESTEMUNHO_HOME", Path.home() / "EditorTestemunhos"))
PROJECTS_DIR = APP_DIR / "projetos"
MUSIC_DIR = APP_DIR / "musicas"          # coloque aqui trilhas livres de direitos (mp3/wav/m4a...)
MODELS_DIR = APP_DIR / "modelos"        # modelos MediaPipe (baixados automaticamente)
WHISPER_MODEL = os.environ.get("TESTEMUNHO_WHISPER", "small")
CLAUDE_MODEL = os.environ.get("TESTEMUNHO_CLAUDE_MODEL", "claude-opus-5-5")
FPS = 30

for d in (PROJECTS_DIR, MUSIC_DIR, MODELS_DIR):
    d.mkdir(parents=True, exist_ok=True)

# Resoluções de saída: altura "base" -> (largura, altura) por formato
RESOLUTIONS = {
    "16:9": {1080: (1920, 1080), 1440: (2560, 1440), 2160: (3840, 2160)},
    "9:16": {1080: (1080, 1920), 1440: (1440, 2560), 2160: (2160, 3840)},
}

DEFAULT_SETTINGS = {
    "target_duration": 0,        # 0 = usar duração da referência (limitada a 45–180 s)
    "format": "9:16",
    "resolution": 1080,
    "open_with_hook": True,
    "zoom": True,
    "color_match": True,
    "color_strength": 0.6,
    "vignette": True,
    "subtitles": True,
    "subtitle_uppercase": True,
    "subtitle_font": "DejaVu Sans",
    "highlight_color": "#F2C14E",
    "music_path": "",            # vazio = escolher automaticamente / gerar trilha ambiente
    "music_volume": 0.22,
    "sfx": True,
    "denoise": True,
    "frame_x": 0.5,              # enquadramento horizontal no recorte 9:16 (0=esq, 1=dir)
    "use_claude": False,
    # iluminação
    "light_preset": "Natural", "auto_light": True, "exposure": 0.0, "contrast": 0, "temperature": 0,
    "shadows": 0, "highlights": 0, "face_light": 0.0,
    # fundo / rosto / voz
    "bg_mode": "nenhum", "bg_image": "", "bg_color": "#1a1a1a", "bg_blur": 0.6,
    "chroma_color": "#00b140", "chroma_tol": 0.5, "face_blur": False,
    "voice_pitch": 0, "voice_formant": "preservar",
    # marca
    "logo_path": "", "logo_pos": "sup_dir", "logo_size": 0.14, "logo_opacity": 0.85,
    # dia de propósito / imagens / encerramento
    "event_preset": "", "event_images": [], "auto_inserts": True,
    "end_card": {"enabled": False, "duration": 6.0, "title": "", "cta": "", "line1": "", "line2": "",
                 "bg_image": "", "show_logo": True},
}

LIGHT_PRESETS = {
    "Natural": dict(exposure=0.0, contrast=0, temperature=0, shadows=0, highlights=0),
    "Quente cinematográfico": dict(exposure=0.0, contrast=8, temperature=20, shadows=-6, highlights=4),
    "Dramático": dict(exposure=-0.1, contrast=20, temperature=10, shadows=-15, highlights=0),
    "Suave e luminoso": dict(exposure=0.2, contrast=-10, temperature=10, shadows=15, highlights=-5),
    "Frio noturno": dict(exposure=-0.05, contrast=10, temperature=-30, shadows=-8, highlights=0),
}

# Dias de propósito: textos padrão editáveis (horários/endereço são preenchidos pelo usuário)
EVENT_PRESETS = {
    "Domingo do Reencontro com Deus": {"title": "Domingo do Reencontro com Deus",
                                       "cta": "Venha viver o seu reencontro com Deus"},
    "Santa Ceia dos Filhos": {"title": "Santa Ceia dos Filhos", "cta": "Participe da Santa Ceia dos Filhos"},
    "Domingo da Honra": {"title": "Domingo da Honra", "cta": "Venha participar do Domingo da Honra"},
}
