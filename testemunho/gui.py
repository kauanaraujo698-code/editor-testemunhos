"""Interface desktop (PySide6): importação, análise, revisão na timeline, prévia e exportação."""
import copy, os, sys, traceback
from pathlib import Path
from PySide6.QtCore import Qt, QThread, Signal, QUrl, QRectF
from PySide6.QtGui import QColor, QPainter, QPen, QFont
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLabel, QFileDialog,
    QTabWidget, QSlider, QSplitter, QTableWidget, QTableWidgetItem, QPlainTextEdit, QProgressBar, QFormLayout,
    QComboBox, QCheckBox, QDoubleSpinBox, QSpinBox, QFontComboBox, QColorDialog, QMessageBox, QScrollArea,
    QGroupBox, QInputDialog, QHeaderView, QAbstractItemView, QToolBar, QSizePolicy)
from PySide6.QtMultimedia import QMediaPlayer, QAudioOutput
from PySide6.QtMultimediaWidgets import QVideoWidget
from . import config, pipeline, planner, music, claude_ai, render
from .media import probe, Cancelled
from .narrative import PHASE_LABEL
from .gui_panels import PanelsMixin

PHASE_COLOR = {"antes": "#B5534F", "virada": "#D49A2A", "depois": "#4E9A6B", "chamada": "#4A78C2"}
TRANS = ["corte", "dissolve", "fade_preto"]
STYLE = """
QWidget { background:#16181d; color:#e6e6e6; font-size:13px; }
QPushButton { background:#2a2e37; border:1px solid #3a3f4b; border-radius:6px; padding:6px 12px; }
QPushButton:hover { background:#353a45; } QPushButton:disabled { color:#666; }
QPushButton#primary { background:#c8962e; color:#111; font-weight:bold; border:none; }
QTabWidget::pane { border:1px solid #2c3039; } QTabBar::tab { background:#20232a; padding:6px 14px; }
QTabBar::tab:selected { background:#2d313b; color:#f2c14e; }
QTableWidget, QPlainTextEdit { background:#1c1f25; gridline-color:#2c3039; }
QHeaderView::section { background:#23262e; padding:4px; border:none; }
QGroupBox { border:1px solid #2c3039; border-radius:6px; margin-top:10px; padding-top:8px; }
QGroupBox::title { subcontrol-origin: margin; left:8px; color:#f2c14e; }
QProgressBar { border:1px solid #3a3f4b; border-radius:4px; text-align:center; height:14px; }
QProgressBar::chunk { background:#c8962e; }
"""


class Worker(QThread):
    progress = Signal(float); log = Signal(str); done = Signal(object); failed = Signal(str)

    def __init__(self, fn):
        super().__init__(); self.fn = fn; self.cancelled = False

    def run(self):
        try:
            self.done.emit(self.fn(self))
        except Cancelled:
            self.failed.emit("Operação cancelada.")
        except Exception as e:
            traceback.print_exc(); self.failed.emit(str(e))


class Player(QWidget):
    def __init__(self, title):
        super().__init__()
        self.player = QMediaPlayer(self); self.audio = QAudioOutput(self); self.player.setAudioOutput(self.audio)
        self.video = QVideoWidget(); self.player.setVideoOutput(self.video)
        self.video.setMinimumHeight(260)
        self.btn = QPushButton("▶"); self.btn.setFixedWidth(44); self.btn.clicked.connect(self.toggle)
        self.slider = QSlider(Qt.Horizontal); self.slider.sliderMoved.connect(lambda v: self.player.setPosition(v))
        self.lbl = QLabel("—"); self.stop_at = None
        self.player.durationChanged.connect(lambda d: self.slider.setRange(0, d))
        self.player.positionChanged.connect(self._pos)
        self.player.playbackStateChanged.connect(
            lambda s: self.btn.setText("❚❚" if s == QMediaPlayer.PlayingState else "▶"))
        bar = QHBoxLayout(); bar.addWidget(self.btn); bar.addWidget(self.slider); bar.addWidget(self.lbl)
        lay = QVBoxLayout(self); lay.setContentsMargins(0, 0, 0, 0); lay.addWidget(self.video, 1); lay.addLayout(bar)

    def load(self, path):
        self.player.setSource(QUrl.fromLocalFile(str(path))) if path else None

    def toggle(self):
        self.stop_at = None
        self.player.pause() if self.player.playbackState() == QMediaPlayer.PlayingState else self.player.play()

    def play_range(self, a, b):
        self.player.setPosition(int(a * 1000)); self.stop_at = b * 1000; self.player.play()

    def _pos(self, p):
        if not self.slider.isSliderDown():
            self.slider.setValue(p)
        self.lbl.setText(f"{p / 1000:6.1f}s / {self.player.duration() / 1000:.1f}s")
        if self.stop_at and p >= self.stop_at:
            self.player.pause(); self.stop_at = None


class Timeline(QWidget):
    selected = Signal(int)
    PPS = 14

    def __init__(self):
        super().__init__(); self.clips = []; self.sel = -1; self.setMinimumHeight(86)

    def set_clips(self, clips, sel=-1):
        self.clips = clips; self.sel = sel
        total = sum(c["end"] - c["start"] for c in clips)
        self.setMinimumWidth(int(total * self.PPS) + 40); self.update()

    def _rects(self):
        x = 10.0
        for c in self.clips:
            w = max(6.0, (c["end"] - c["start"]) * self.PPS)
            yield QRectF(x, 22, w - 2, 52), c; x += w

    def paintEvent(self, _):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor("#121419"))
        t, x = 0.0, 10.0
        p.setPen(QColor("#777")); p.setFont(QFont("Sans", 8))
        for i, (r, c) in enumerate(self._rects()):
            col = QColor(PHASE_COLOR.get(c["phase"], "#666"))
            if not c["approved"]:
                col = QColor("#3a3a3a")
            p.setBrush(col); p.setPen(QPen(QColor("#f2c14e"), 3) if i == self.sel else Qt.NoPen)
            p.drawRoundedRect(r, 4, 4)
            p.setPen(QColor("#111" if c["approved"] else "#888"))
            label = ("★ " if c["role"] == "gancho" else "") + (c.get("text_override") or c["text"])
            p.drawText(r.adjusted(4, 2, -3, -2), Qt.TextWordWrap, label)
            if c["transition"] != "corte":
                p.setPen(QColor("#fff")); p.drawText(int(r.x()) - 2, 16, "◆" if c["transition"] == "dissolve" else "■")
            if c.get("insert"):
                p.setPen(QColor("#fff")); p.drawText(int(r.x()) + 3, int(r.bottom()) - 4, "▣")
            if c["zoom1"] != c["zoom0"] or c["zoom0"] > 1:
                p.setPen(QColor("#ddd")); p.drawText(int(r.right()) - 14, int(r.bottom()) - 4, "⤢")
        p.end()

    def mousePressEvent(self, e):
        for i, (r, _) in enumerate(self._rects()):
            if r.contains(e.position()):
                self.sel = i; self.update(); self.selected.emit(i); return


class Main(PanelsMixin, QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Editor Inteligente de Testemunhos"); self.resize(1500, 950)
        self.p = None; self.worker = None; self.loading = False; self.binds = []
        tb = QToolBar(); tb.setMovable(False); self.addToolBar(tb)
        self.btns = {}
        for key, txt, fn in [("novo", "Novo projeto", self.new_project), ("abrir", "Abrir projeto", self.open_project),
                             ("analisar", "1 · Analisar", self.analyze), ("editar", "2 · Gerar edição", self.build),
                             ("previa", "3 · Prévia", self.preview), ("exportar", "4 · Exportar", self.export),
                             ("cancelar", "Cancelar", self.cancel)]:
            b = QPushButton(txt); b.clicked.connect(fn); tb.addWidget(b); self.btns[key] = b
        self.btns["exportar"].setObjectName("primary")
        self.files_lbl = QLabel(""); self.files_lbl.setStyleSheet("color:#999; padding-left:12px")
        tb.addWidget(self.files_lbl)

        self.players = {k: Player(k) for k in ("Original", "Referência", "Edição")}
        ptabs = QTabWidget()
        for k, w in self.players.items():
            ptabs.addTab(w, k)
        self.ptabs = ptabs

        side = QTabWidget(); side.setMinimumWidth(470); self.side = side
        side.addTab(self._settings_panel(), "Ajustes")
        side.addTab(self._image_panel(), "Imagem && Voz")
        side.addTab(self._brand_panel(), "Marca && Final")
        self.ref_txt = QPlainTextEdit(readOnly=True); side.addTab(self.ref_txt, "Referência")
        side.addTab(self._units_panel(), "Trechos")
        self.broll = QPlainTextEdit(readOnly=True); side.addTab(self.broll, "Imagens de apoio")

        top = QSplitter(); top.addWidget(ptabs); top.addWidget(side); top.setStretchFactor(0, 3)
        self.timeline = Timeline(); self.timeline.selected.connect(self.select_clip)
        sc = QScrollArea(); sc.setWidget(self.timeline); sc.setWidgetResizable(True); sc.setFixedHeight(110)
        self.dur_lbl = QLabel("—")
        tl_box = QGroupBox("Timeline (cores: vermelho=antes · âmbar=virada · verde=depois · azul=chamada · ★=gancho)")
        tl = QVBoxLayout(tl_box); tl.addWidget(sc); tl.addWidget(self.dur_lbl)
        tl.addWidget(self._clip_editor())
        self.logw = QPlainTextEdit(readOnly=True); self.logw.setMaximumHeight(110)
        self.bar = QProgressBar(); self.bar.setRange(0, 1000)
        central = QSplitter(Qt.Vertical); central.addWidget(top); central.addWidget(tl_box)
        w = QWidget(); lay = QVBoxLayout(w); lay.addWidget(central, 1); lay.addWidget(self.logw); lay.addWidget(self.bar)
        self.setCentralWidget(w)
        self._setup_history()
        self._enable()

    # ---------- painéis ----------
    def _settings_panel(self):
        w = QWidget(); f = QFormLayout(w)
        self.s_dur = QSpinBox(); self.s_dur.setRange(0, 900); self.s_dur.setSuffix(" s"); self.s_dur.setSpecialValueText("automática (referência)")
        self.s_fmt = QComboBox(); self.s_fmt.addItems(["9:16", "16:9"])
        self.s_res = QComboBox()
        self.s_hook = QCheckBox("Abrir com frase de impacto (gancho)")
        self.s_zoom = QCheckBox("Zooms digitais e alternância de planos")
        self.s_color = QCheckBox("Correção de cor baseada na referência")
        self.s_cstr = QSlider(Qt.Horizontal); self.s_cstr.setRange(0, 100)
        self.s_vig = QCheckBox("Vinheta cinematográfica suave")
        self.s_subs = QCheckBox("Legendas"); self.s_upper = QCheckBox("Legendas em caixa alta")
        self.s_font = QFontComboBox()
        self.s_hi = QPushButton(); self.s_hi.clicked.connect(self._pick_color)
        self.s_music = QComboBox()
        self.s_mvol = QSlider(Qt.Horizontal); self.s_mvol.setRange(0, 60)
        self.s_sfx = QCheckBox("Efeitos sonoros sutis nas transições")
        self.s_dn = QCheckBox("Limpeza de áudio (ruído, EQ, compressão)")
        self.s_fx = QSlider(Qt.Horizontal); self.s_fx.setRange(0, 100)
        self.s_claude = QCheckBox("Refinar análise com Claude API")
        if not claude_ai.available():
            self.s_claude.setEnabled(False); self.s_claude.setToolTip("Defina ANTHROPIC_API_KEY para habilitar.")
        rows = [("Duração alvo", self.s_dur), ("Formato", self.s_fmt), ("Resolução", self.s_res), ("", self.s_hook),
                ("", self.s_zoom), ("", self.s_color), ("Intensidade da cor", self.s_cstr), ("", self.s_vig),
                ("", self.s_subs), ("", self.s_upper), ("Fonte", self.s_font), ("Cor de destaque", self.s_hi),
                ("Trilha", self.s_music), ("Volume da trilha", self.s_mvol), ("", self.s_sfx), ("", self.s_dn),
                ("Enquadramento (9:16)", self.s_fx), ("", self.s_claude)]
        for a, b in rows:
            f.addRow(a, b)
        for wd in (self.s_dur, self.s_fmt, self.s_res, self.s_font, self.s_music):
            sig = wd.valueChanged if isinstance(wd, QSpinBox) else wd.currentIndexChanged
            sig.connect(self._read_settings)
        for wd in (self.s_hook, self.s_zoom, self.s_color, self.s_vig, self.s_subs, self.s_upper, self.s_sfx, self.s_dn, self.s_claude):
            wd.toggled.connect(self._read_settings)
        for wd in (self.s_cstr, self.s_mvol, self.s_fx):
            wd.valueChanged.connect(self._read_settings)
        self.s_fmt.currentIndexChanged.connect(self._fill_res)
        hint = QLabel(f"Trilhas: coloque músicas livres de direitos em\n{config.MUSIC_DIR}\n"
                      "Sem biblioteca, é gerada uma trilha ambiente original.")
        hint.setStyleSheet("color:#888; font-size:11px"); f.addRow(hint)
        return w

    def _units_panel(self):
        w = QWidget(); v = QVBoxLayout(w)
        self.units = QTableWidget(0, 6)
        self.units.setHorizontalHeaderLabels(["Início", "Fase", "Nota", "Marcas", "Texto", "Motivo"])
        self.units.horizontalHeader().setSectionResizeMode(4, QHeaderView.Stretch)
        self.units.setSelectionBehavior(QAbstractItemView.SelectRows); self.units.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.units.cellDoubleClicked.connect(self._play_unit)
        b = QPushButton("Adicionar trecho selecionado à edição"); b.clicked.connect(self._add_unit)
        v.addWidget(QLabel("Duplo clique: ouvir no original.")); v.addWidget(self.units); v.addWidget(b)
        return w

    def _clip_editor(self):
        box = QWidget(); h = QHBoxLayout(box); h.setContentsMargins(0, 0, 0, 0)
        self.c_ok = QCheckBox("Aprovado")
        self.c_in = QDoubleSpinBox(); self.c_out = QDoubleSpinBox()
        for s in (self.c_in, self.c_out):
            s.setDecimals(2); s.setRange(0, 1e5); s.setSingleStep(0.05); s.setSuffix(" s")
        self.c_z0 = QDoubleSpinBox(); self.c_z1 = QDoubleSpinBox()
        for s in (self.c_z0, self.c_z1):
            s.setRange(1.0, 1.5); s.setSingleStep(0.02); s.setDecimals(2)
        self.c_tr = QComboBox(); self.c_tr.addItems(TRANS)
        self.c_txt = QPlainTextEdit(); self.c_txt.setMaximumHeight(52)
        self.c_info = QLabel(""); self.c_info.setStyleSheet("color:#999"); self.c_info.setWordWrap(True)
        g = QFormLayout(); g.addRow(self.c_ok); g.addRow("Entrada", self.c_in); g.addRow("Saída", self.c_out)
        g2 = QFormLayout(); g2.addRow("Zoom início", self.c_z0); g2.addRow("Zoom fim", self.c_z1); g2.addRow("Transição", self.c_tr)
        col = QVBoxLayout(); col.addWidget(QLabel("Legenda (edite apenas grafia; não altere o sentido):")); col.addWidget(self.c_txt)
        col.addLayout(self._insert_buttons()); col.addWidget(self.c_info)
        btns = QVBoxLayout()
        for txt, fn in [("Aplicar", self._apply_clip), ("Restaurar legenda", self._restore_text), ("◀ Mover", lambda: self._move(-1)),
                        ("Mover ▶", lambda: self._move(1)), ("Ouvir no original", self._play_clip), ("Remover", self._remove)]:
            b = QPushButton(txt); b.clicked.connect(fn); btns.addWidget(b)
        h.addLayout(g); h.addLayout(g2); h.addLayout(col, 1); h.addLayout(btns)
        self.clip_box = box; box.setEnabled(False)
        return box

    # ---------- utilidades ----------
    def log(self, m):
        self.logw.appendPlainText(m)

    def _enable(self):
        busy = self.worker is not None and self.worker.isRunning()
        has = self.p is not None
        self.btns["analisar"].setEnabled(has and not busy)
        self.btns["editar"].setEnabled(has and bool(self.p and self.p["units"]) and not busy)
        for k in ("previa", "exportar"):
            self.btns[k].setEnabled(has and bool(self.p and self.p.get("plan")) and not busy)
        self.btns["cancelar"].setEnabled(busy)
        self.btns["novo"].setEnabled(not busy); self.btns["abrir"].setEnabled(not busy)

    def run(self, fn, done):
        self.bar.setValue(0)
        self.worker = Worker(fn)
        self.worker.progress.connect(lambda v: self.bar.setValue(int(v * 1000)))
        self.worker.log.connect(self.log)
        self.worker.done.connect(lambda r: (done(r), self._enable(), self.bar.setValue(1000)))
        self.worker.failed.connect(lambda m: (self.log("ERRO: " + m), QMessageBox.warning(self, "Erro", m[-1500:]), self._enable()))
        self.worker.start(); self._enable()

    def cancel(self):
        if self.worker:
            self.worker.cancelled = True

    # ---------- projeto ----------
    def new_project(self):
        raw, _ = QFileDialog.getOpenFileName(self, "Vídeo BRUTO do testemunho", "", "Vídeos (*.mp4 *.mov *.mkv *.avi *.m4v *.webm)")
        if not raw:
            return
        ref, _ = QFileDialog.getOpenFileName(self, "Vídeo de REFERÊNCIA (opcional)", "", "Vídeos (*.mp4 *.mov *.mkv *.avi *.m4v *.webm)")
        name, ok = QInputDialog.getText(self, "Nome do projeto", "Nome:", text=Path(raw).stem)
        if not ok:
            return
        try:
            probe(raw); ref and probe(ref)
        except Exception as e:
            QMessageBox.warning(self, "Arquivo inválido", str(e)); return
        self.set_project(pipeline.new_project(name, raw, ref))

    def open_project(self):
        d = QFileDialog.getExistingDirectory(self, "Pasta do projeto", str(config.PROJECTS_DIR))
        if d and (Path(d) / "projeto.json").exists():
            self.set_project(pipeline.load(d))

    def set_project(self, p):
        self.p = p
        self.files_lbl.setText(f"{p['name']}  ·  bruto: {Path(p['raw']).name}  ·  ref: {Path(p['ref']).name if p['ref'] else '—'}")
        self.players["Original"].load(p["raw"]); self.players["Referência"].load(p["ref"])
        prev = Path(p["dir"]) / "previa.mp4"
        self.players["Edição"].load(prev if prev.exists() else None)
        self._load_settings(); self._show_units(); self._show_ref(); self._refresh()
        self.log(f"Projeto: {p['dir']}"); self._enable()

    def _fill_res(self):
        if not self.p:
            return
        cur = self.p["settings"]["resolution"]
        self.loading = True; self.s_res.clear()
        for r in render.supported_resolutions(self.s_fmt.currentText(), probe(self.p["raw"])):
            self.s_res.addItem(f"{r}p", r)
        i = self.s_res.findData(cur); self.s_res.setCurrentIndex(max(0, i)); self.loading = False
        self._read_settings()

    def _load_settings(self):
        s = self.p["settings"]; self.loading = True
        self.s_dur.setValue(int(s["target_duration"])); self.s_fmt.setCurrentText(s["format"])
        self.s_hook.setChecked(s["open_with_hook"]); self.s_zoom.setChecked(s["zoom"])
        self.s_color.setChecked(s["color_match"]); self.s_cstr.setValue(int(s["color_strength"] * 100))
        self.s_vig.setChecked(s["vignette"]); self.s_subs.setChecked(s["subtitles"]); self.s_upper.setChecked(s["subtitle_uppercase"])
        self.s_font.setCurrentText(s["subtitle_font"]); self._set_hi(s["highlight_color"])
        self.s_music.clear(); self.s_music.addItem("Automática (biblioteca ou trilha ambiente gerada)", "")
        self.s_music.addItem("Sem trilha", "nenhuma")
        for t in music.library():
            self.s_music.addItem(t.name, str(t))
        self.s_music.addItem("Escolher arquivo…", "__escolher__")
        if s["music_path"] and self.s_music.findData(s["music_path"]) < 0:
            self.s_music.insertItem(2, Path(s["music_path"]).name, s["music_path"])
        self.s_music.setCurrentIndex(max(0, self.s_music.findData(s["music_path"])))
        self.s_mvol.setValue(int(s["music_volume"] * 100)); self.s_sfx.setChecked(s["sfx"]); self.s_dn.setChecked(s["denoise"])
        self.s_fx.setValue(int(s["frame_x"] * 100)); self.s_claude.setChecked(s["use_claude"] and claude_ai.available())
        self._load_extra()
        self.loading = False; self._fill_res()

    def _read_settings(self, *_):
        if self.loading or not self.p:
            return
        if self.s_music.currentData() == "__escolher__":
            f, _ = QFileDialog.getOpenFileName(self, "Trilha", "", "Áudio (*.mp3 *.wav *.m4a *.aac *.ogg *.flac)")
            self.loading = True
            if f:
                self.s_music.insertItem(2, Path(f).name, f); self.s_music.setCurrentIndex(2)
            else:
                self.s_music.setCurrentIndex(0)
            self.loading = False
        s = self.p["settings"]
        s.update(target_duration=self.s_dur.value(), format=self.s_fmt.currentText(),
                 resolution=self.s_res.currentData() or 1080, open_with_hook=self.s_hook.isChecked(),
                 zoom=self.s_zoom.isChecked(), color_match=self.s_color.isChecked(), color_strength=self.s_cstr.value() / 100,
                 vignette=self.s_vig.isChecked(), subtitles=self.s_subs.isChecked(), subtitle_uppercase=self.s_upper.isChecked(),
                 subtitle_font=self.s_font.currentText(), music_path=self.s_music.currentData() or "",
                 music_volume=self.s_mvol.value() / 100, sfx=self.s_sfx.isChecked(), denoise=self.s_dn.isChecked(),
                 frame_x=self.s_fx.value() / 100, use_claude=self.s_claude.isChecked())
        self._read_extra()

    def _pick_color(self):
        c = QColorDialog.getColor(QColor(self.p["settings"]["highlight_color"] if self.p else "#F2C14E"), self)
        if c.isValid() and self.p:
            self.p["settings"]["highlight_color"] = c.name(); self._set_hi(c.name()); pipeline.save(self.p)

    def _set_hi(self, col):
        self.s_hi.setText(col); self.s_hi.setStyleSheet(f"background:{col}; color:#111")

    # ---------- etapas ----------
    def analyze(self):
        p = self.p

        def job(w):
            prog = lambda a, b: (lambda v: w.progress.emit(a + (b - a) * v))
            pipeline.analyze_raw(p, prog(0, 0.7), w.log.emit)
            pipeline.analyze_ref(p, prog(0.7, 1.0), w.log.emit)
        self.run(job, lambda _: (self._show_units(), self._show_ref()))

    def build(self):
        if self.p.get("plan") and QMessageBox.question(self, "Gerar edição", "Substituir a edição atual (ajustes manuais serão perdidos)?") != QMessageBox.Yes:
            return
        self._snapshot(); pipeline.build_edit(self.p, self.log); self._refresh(); self._enable()

    def preview(self):
        out = Path(self.p["dir"]) / "previa.mp4"
        pl = self.players["Edição"]; pl.player.stop(); pl.player.setSource(QUrl())
        self.run(lambda w: pipeline.export(self.p, out, preview=True, progress=w.progress.emit,
                                           cancel=lambda: w.cancelled, log=w.log.emit),
                 lambda r: (pl.load(r["path"]), self.ptabs.setCurrentWidget(pl), pl.player.play()))

    def export(self):
        s = self.p["settings"]
        name = f"{self.p['name']}_{s['format'].replace(':', 'x')}_{s['resolution']}p.mp4"
        out, _ = QFileDialog.getSaveFileName(self, "Exportar vídeo", str(Path.home() / name), "MP4 (*.mp4)")
        if out:
            self.run(lambda w: pipeline.export(self.p, out, progress=w.progress.emit, cancel=lambda: w.cancelled, log=w.log.emit),
                     lambda r: QMessageBox.information(self, "Exportado", f"Vídeo salvo em:\n{r['path']}"))

    # ---------- exibição ----------
    def _show_units(self):
        us = self.p["units"]; self.units.setRowCount(len(us))
        for i, u in enumerate(us):
            marks = ("★ impacto " if u["impact"] else "") + " ".join(u["flags"])
            for j, v in enumerate([f"{u['start']:.1f}s", PHASE_LABEL[u["phase"]], f"{u['score']:.1f}", marks, u["text"], u["reason"]]):
                it = QTableWidgetItem(v)
                if j == 1:
                    it.setForeground(QColor(PHASE_COLOR[u["phase"]]))
                if u["flags"]:
                    it.setForeground(QColor("#777"))
                self.units.setItem(i, j, it)
        self.units.resizeColumnsToContents(); self.units.horizontalHeader().setSectionResizeMode(4, QHeaderView.Stretch)

    def _show_ref(self):
        from .reference import describe
        prof = self.p.get("ref_profile")
        txt = describe(prof) if prof else "Referência ainda não analisada."
        if prof and prof.get("ai_style"):
            txt += "\n\nInterpretação (Claude):\n" + "\n".join(f"• {k}: {v}" for k, v in prof["ai_style"].items())
        if self.p["claude"].get("resumo"):
            txt += "\n\nResumo do testemunho: " + self.p["claude"]["resumo"]
        self.ref_txt.setPlainText(txt)

    def _refresh(self, sel=-1):
        plan = self.p.get("plan")
        if not plan:
            self.timeline.set_clips([]); self.dur_lbl.setText("Sem edição."); return
        self.timeline.set_clips(plan["clips"], sel)
        n_ok = sum(c["approved"] for c in plan["clips"])
        self.dur_lbl.setText(f"Duração estimada: {planner.plan_duration(plan):.1f}s (alvo {plan['target']}s) · "
                             f"{n_ok}/{len(plan['clips'])} planos aprovados")
        self.broll.setPlainText("\n".join(f"{s['clip']}: {s['sugestao']}" for s in plan.get("broll_suggestions", []))
                                or "Nenhuma sugestão de imagem de apoio.")
        pipeline.save(self.p)

    def _clip(self):
        i = self.timeline.sel
        return self.p["plan"]["clips"][i] if self.p and self.p.get("plan") and 0 <= i < len(self.p["plan"]["clips"]) else None

    def select_clip(self, i):
        c = self._clip()
        self.clip_box.setEnabled(c is not None)
        if not c:
            return
        self.c_ok.setChecked(c["approved"]); self.c_in.setValue(c["start"]); self.c_out.setValue(c["end"])
        self.c_z0.setValue(c["zoom0"]); self.c_z1.setValue(c["zoom1"]); self.c_tr.setCurrentText(c["transition"])
        self.c_txt.setPlainText(c.get("text_override") or c["text"])
        self.c_ins_lbl.setText(Path(c["insert"]["path"]).name + f" ({c['insert']['mode']})" if c.get("insert") else "—")
        self.c_info.setText(f"{c['id']} · {PHASE_LABEL[c['phase']]} · nota {c['score']} · {c['reason']}")

    def _apply_clip(self):
        c = self._clip()
        if not c:
            return
        self._snapshot()
        if self.c_out.value() - self.c_in.value() < 0.3:
            QMessageBox.warning(self, "Plano", "Duração mínima: 0,3 s"); return
        c.update(approved=self.c_ok.isChecked(), zoom0=self.c_z0.value(), zoom1=self.c_z1.value(), transition=self.c_tr.currentText())
        a, b = self.c_in.value(), self.c_out.value()
        if (a, b) != (c["start"], c["end"]):   # recalcula palavras do intervalo a partir da transcrição
            ws = [copy.deepcopy(w) for u in self.p["units"] for w in u["words"] if w["s"] >= a - 0.05 and w["e"] <= b + 0.05]
            if not ws:
                QMessageBox.warning(self, "Plano", "Não há fala nesse intervalo."); return
            c.update(start=a, end=b, words=ws, text=" ".join(w["w"] for w in ws), text_override=None)
        t = self.c_txt.toPlainText().strip()
        c["text_override"] = t if t and t != c["text"] else None
        self._refresh(self.timeline.sel); self.select_clip(self.timeline.sel)

    def _restore_text(self):
        c = self._clip()
        if c:
            c["text_override"] = None; self.select_clip(self.timeline.sel); self._refresh(self.timeline.sel)

    def _move(self, d):
        cl = self.p["plan"]["clips"]; i = self.timeline.sel; j = i + d
        if 0 <= i < len(cl) and 0 <= j < len(cl):
            self._snapshot(); cl[i], cl[j] = cl[j], cl[i]; self._refresh(j); self.select_clip(j)

    def _remove(self):
        cl = self.p["plan"]["clips"]; i = self.timeline.sel
        if 0 <= i < len(cl):
            self._snapshot(); cl.pop(i); self._refresh(); self.clip_box.setEnabled(False)

    def _play_clip(self):
        c = self._clip()
        if c:
            self.ptabs.setCurrentWidget(self.players["Original"]); self.players["Original"].play_range(c["start"], c["end"])

    def _play_unit(self, row, _):
        u = self.p["units"][row]
        self.ptabs.setCurrentWidget(self.players["Original"]); self.players["Original"].play_range(u["start"], u["end"])

    def _add_unit(self):
        if not self.p or not self.p.get("plan"):
            return
        rows = sorted({i.row() for i in self.units.selectedIndexes()})
        cl = self.p["plan"]["clips"]; self._snapshot()
        for r in rows:
            u = self.p["units"][r]
            c = planner.clip_from_unit(u, f"{u['id']}_{len(cl)}")
            pos = next((i for i, x in enumerate(cl) if x["role"] != "gancho" and x["start"] > u["start"]), len(cl))
            cl.insert(pos, c)
        self._refresh(); self.log(f"{len(rows)} trecho(s) adicionados à edição.")


def main():
    app = QApplication(sys.argv); app.setStyleSheet(STYLE)
    w = Main(); w.show()
    if len(sys.argv) > 1 and Path(sys.argv[1]).exists():
        w.set_project(pipeline.load(sys.argv[1]))
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
