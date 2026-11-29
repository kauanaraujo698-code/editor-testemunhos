"""Painéis extras da interface: imagem/iluminação/fundo/rosto/voz, marca/dia de propósito/encerramento,
imagens inseridas por plano, desfazer/refazer e pré-visualização instantânea."""
import copy
from pathlib import Path
from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap, QKeySequence, QShortcut, QColor
from PySide6.QtWidgets import (QWidget, QFormLayout, QHBoxLayout, QVBoxLayout, QLineEdit, QPushButton, QComboBox,
                               QCheckBox, QSlider, QDoubleSpinBox, QListWidget, QLabel, QFileDialog, QScrollArea,
                               QColorDialog, QMessageBox, QGroupBox)
from . import config, render, vision_fx

IMG = "Imagens (*.png *.jpg *.jpeg *.webp *.bmp)"


class PathPick(QWidget):
    def __init__(self, filt=IMG, on_change=None):
        super().__init__()
        self.e = QLineEdit(); self.e.setReadOnly(True); self.filt, self.cb = filt, on_change
        b = QPushButton("…"); b.setFixedWidth(34); b.clicked.connect(self.pick)
        x = QPushButton("✕"); x.setFixedWidth(30); x.clicked.connect(lambda: self.set(""))
        h = QHBoxLayout(self); h.setContentsMargins(0, 0, 0, 0); h.addWidget(self.e, 1); h.addWidget(b); h.addWidget(x)

    def pick(self):
        f, _ = QFileDialog.getOpenFileName(self, "Escolher arquivo", "", self.filt)
        if f:
            self.set(f)

    def set(self, v, emit=True):
        self.e.setText(v or ""); self.e.setToolTip(v or "")
        if emit and self.cb:
            self.cb()

    def get(self):
        return self.e.text()


def scroll(w):
    sc = QScrollArea(); sc.setWidget(w); sc.setWidgetResizable(True)
    return sc


class PanelsMixin:
    # ---------- ligação genérica widget <-> configuração ----------
    def _bind(self, key, w, scale=1.0, card=False):
        self.binds.append((key, w, scale, card))
        ch = self._read_extra
        if isinstance(w, QCheckBox):
            w.toggled.connect(ch)
        elif isinstance(w, QSlider):
            w.valueChanged.connect(ch)
        elif isinstance(w, QDoubleSpinBox):
            w.valueChanged.connect(ch)
        elif isinstance(w, QComboBox):
            w.currentIndexChanged.connect(ch)
        elif isinstance(w, QLineEdit):
            w.editingFinished.connect(ch)
        return w

    def _load_extra(self):
        s = self.p["settings"]
        for key, w, sc, card in self.binds:
            v = (s["end_card"] if card else s).get(key)
            if isinstance(w, QCheckBox): w.setChecked(bool(v))
            elif isinstance(w, QSlider): w.setValue(int(round((v or 0) * sc)))
            elif isinstance(w, QDoubleSpinBox): w.setValue(float(v or 0))
            elif isinstance(w, QComboBox):
                i = w.findData(v); w.setCurrentIndex(i if i >= 0 else max(0, w.findText(str(v))))
            elif isinstance(w, QLineEdit): w.setText(v or "")
            elif isinstance(w, PathPick): w.set(v, emit=False)
        self.ev_list.clear(); self.ev_list.addItems(s.get("event_images", []))
        for b, key in ((self.bgcol_btn, "bg_color"), (self.chroma_btn, "chroma_color")):
            b.setText(s[key]); b.setStyleSheet(f"background:{s[key]}; color:#fff")

    def _read_extra(self, *_):
        if self.loading or not self.p:
            return
        s = self.p["settings"]
        for key, w, sc, card in self.binds:
            tgt = s["end_card"] if card else s
            if isinstance(w, QCheckBox): tgt[key] = w.isChecked()
            elif isinstance(w, QSlider): tgt[key] = w.value() / sc
            elif isinstance(w, QDoubleSpinBox): tgt[key] = w.value()
            elif isinstance(w, QComboBox): tgt[key] = w.currentData() if w.currentData() is not None else w.currentText()
            elif isinstance(w, QLineEdit): tgt[key] = w.text()
            elif isinstance(w, PathPick): tgt[key] = w.get()
        s["event_images"] = [self.ev_list.item(i).text() for i in range(self.ev_list.count())]
        from . import pipeline
        pipeline.save(self.p)

    def _slider(self, a, b):
        sl = QSlider(Qt.Horizontal); sl.setRange(a, b); return sl

    # ---------- aba Imagem & Voz ----------
    def _image_panel(self):
        w = QWidget(); v = QVBoxLayout(w)
        g1 = QGroupBox("Iluminação"); f = QFormLayout(g1)
        self.light_preset = QComboBox(); self.light_preset.addItems(list(config.LIGHT_PRESETS))
        self.light_preset.currentTextChanged.connect(self._apply_light_preset)
        f.addRow("Estilo de luz", self._bind("light_preset", self.light_preset))
        f.addRow("", self._bind("auto_light", QCheckBox("Exposição automática")))
        f.addRow("Exposição", self._bind("exposure", self._slider(-100, 100), 100))
        f.addRow("Contraste", self._bind("contrast", self._slider(-50, 50)))
        f.addRow("Temperatura (frio ↔ quente)", self._bind("temperature", self._slider(-100, 100)))
        f.addRow("Sombras", self._bind("shadows", self._slider(-50, 50)))
        f.addRow("Realces", self._bind("highlights", self._slider(-50, 50)))
        f.addRow("Luz no rosto", self._bind("face_light", self._slider(0, 100), 100))
        g2 = QGroupBox("Fundo"); f2 = QFormLayout(g2)
        self.bg_mode = QComboBox()
        for k, t in [("nenhum", "Original"), ("desfocar", "Desfocar fundo (IA)"), ("imagem", "Trocar por imagem (IA)"),
                     ("cor", "Cor sólida (IA)"), ("chroma", "Chroma key (fundo verde/azul)")]:
            self.bg_mode.addItem(t, k)
        f2.addRow("Modo", self._bind("bg_mode", self.bg_mode))
        f2.addRow("Imagem de fundo", self._bind("bg_image", PathPick(on_change=self._read_extra)))
        f2.addRow("Intensidade do desfoque", self._bind("bg_blur", self._slider(0, 100), 100))
        self.bgcol_btn = QPushButton(); self.bgcol_btn.clicked.connect(lambda: self._pick_col("bg_color", self.bgcol_btn))
        self.chroma_btn = QPushButton(); self.chroma_btn.clicked.connect(lambda: self._pick_col("chroma_color", self.chroma_btn))
        f2.addRow("Cor de fundo", self.bgcol_btn); f2.addRow("Cor do chroma", self.chroma_btn)
        f2.addRow("Tolerância do chroma", self._bind("chroma_tol", self._slider(0, 100), 100))
        g3 = QGroupBox("Privacidade e voz"); f3 = QFormLayout(g3)
        f3.addRow("", self._bind("face_blur", QCheckBox("Desfocar rosto (detecção automática)")))
        self.pitch = QDoubleSpinBox(); self.pitch.setRange(-8, 8); self.pitch.setSingleStep(1); self.pitch.setSuffix(" semitons")
        f3.addRow("Tom da voz", self._bind("voice_pitch", self.pitch))
        fm = QComboBox(); fm.addItem("Natural (preserva timbre)", "preservar"); fm.addItem("Anônima (altera timbre)", "alterar")
        f3.addRow("Timbre", self._bind("voice_formant", fm))
        anon = QPushButton("Aplicar perfil anônimo (rosto + voz)"); anon.clicked.connect(self._anon)
        f3.addRow(anon)
        self.still_lbl = QLabel("Pré-visualização do quadro"); self.still_lbl.setAlignment(Qt.AlignCenter); self.still_lbl.setMinimumHeight(200)
        self.still_lbl.setStyleSheet("background:#0e0f12; color:#666")
        b = QPushButton("Pré-visualizar quadro (posição atual do Original)"); b.clicked.connect(self._still)
        for g in (g1, g2, g3):
            v.addWidget(g)
        v.addWidget(b); v.addWidget(self.still_lbl); v.addStretch(1)
        return scroll(w)

    def _apply_light_preset(self, name):
        if self.loading or not self.p or name not in config.LIGHT_PRESETS:
            return
        self.p["settings"].update(config.LIGHT_PRESETS[name]); self.loading = True
        self._load_extra(); self.loading = False; self._read_extra()

    def _anon(self):
        self.p["settings"].update(face_blur=True, voice_pitch=-3, voice_formant="alterar")
        self.loading = True; self._load_extra(); self.loading = False; self._read_extra()
        self.log("Perfil anônimo: rosto desfocado e voz alterada (−3 semitons, timbre alterado).")

    def _pick_col(self, key, btn):
        c = QColorDialog.getColor(QColor(self.p["settings"][key]), self)
        if c.isValid():
            self.p["settings"][key] = c.name(); btn.setText(c.name()); btn.setStyleSheet(f"background:{c.name()}; color:#fff")
            self._read_extra()

    def _show_png(self, png):
        pm = QPixmap(str(png))
        self.still_lbl.setPixmap(pm.scaled(self.still_lbl.width(), 360, Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def _still(self):
        t = self.players["Original"].player.position() / 1000
        out = Path(self.p["dir"]) / "quadro_previa.png"
        self.log(f"Pré-visualizando quadro em {t:.1f}s…")
        self.run(lambda w: render.still_preview(self.p, t, str(out)), self._show_png)

    # ---------- aba Marca & Final ----------
    def _brand_panel(self):
        w = QWidget(); v = QVBoxLayout(w)
        g1 = QGroupBox("Logo"); f = QFormLayout(g1)
        f.addRow("Arquivo (PNG transparente)", self._bind("logo_path", PathPick(on_change=self._read_extra)))
        pos = QComboBox()
        for k, t in [("sup_dir", "Superior direita"), ("sup_esq", "Superior esquerda"), ("inf_dir", "Inferior direita"), ("inf_esq", "Inferior esquerda")]:
            pos.addItem(t, k)
        f.addRow("Posição", self._bind("logo_pos", pos))
        f.addRow("Tamanho", self._bind("logo_size", self._slider(5, 30), 100))
        f.addRow("Opacidade", self._bind("logo_opacity", self._slider(20, 100), 100))
        g2 = QGroupBox("Dia de propósito e imagens"); f2 = QFormLayout(g2)
        self.ev = QComboBox(); self.ev.addItem("— nenhum —", ""); [self.ev.addItem(k, k) for k in config.EVENT_PRESETS]
        self.ev.currentIndexChanged.connect(self._event_changed)
        f2.addRow("Propósito", self._bind("event_preset", self.ev))
        self.ev_list = QListWidget(); self.ev_list.setMaximumHeight(110); self.ev_list.setTextElideMode(Qt.ElideLeft)
        lb = QLabel("Imagens do propósito / igreja (o nome do arquivo orienta o posicionamento, ex.: igreja_fachada.jpg):")
        lb.setWordWrap(True); f2.addRow(lb)
        f2.addRow(self.ev_list)
        hb = QHBoxLayout()
        for txt, fn in [("Adicionar imagens", self._ev_add), ("Remover", self._ev_del), ("Distribuir na edição", self._ev_auto)]:
            b = QPushButton(txt); b.clicked.connect(fn); hb.addWidget(b)
        f2.addRow(hb)
        f2.addRow("", self._bind("auto_inserts", QCheckBox("Inserir imagens automaticamente ao gerar a edição")))
        g3 = QGroupBox("Encerramento (cartela final)"); f3 = QFormLayout(g3)
        f3.addRow("", self._bind("enabled", QCheckBox("Finalizar com cartela"), card=True))
        dur = QDoubleSpinBox(); dur.setRange(3, 15); dur.setSuffix(" s")
        f3.addRow("Duração", self._bind("duration", dur, card=True))
        for key, lab, ph in [("title", "Título", "Nome da igreja ou do propósito"), ("cta", "Chamada", "Ex.: Venha participar neste domingo"),
                             ("line1", "Endereço", "Rua, número – bairro, cidade"), ("line2", "Dia e horários", "Ex.: Domingo · 7h · 9h30 · 12h · 18h")]:
            e = QLineEdit(); e.setPlaceholderText(ph); f3.addRow(lab, self._bind(key, e, card=True))
        f3.addRow("Imagem de fundo", self._bind("bg_image", PathPick(on_change=self._read_extra), card=True))
        f3.addRow("", self._bind("show_logo", QCheckBox("Mostrar logo na cartela"), card=True))
        b = QPushButton("Pré-visualizar cartela"); b.clicked.connect(self._card_prev); f3.addRow(b)
        self.card_lbl = QLabel(); self.card_lbl.setAlignment(Qt.AlignCenter); self.card_lbl.setMinimumHeight(220)
        for g in (g1, g2, g3):
            v.addWidget(g)
        v.addWidget(self.card_lbl); v.addStretch(1)
        return scroll(w)

    def _event_changed(self):
        if self.loading or not self.p:
            return
        k = self.ev.currentData()
        self.p["settings"]["event_preset"] = k or ""
        if k:
            self.p["settings"]["end_card"].update(config.EVENT_PRESETS[k]); self.p["settings"]["end_card"]["enabled"] = True
            self.loading = True; self._load_extra(); self.loading = False
            self.log(f"Propósito '{k}': título e chamada preenchidos — complete endereço e horários.")
        self._read_extra()

    def _ev_add(self):
        fs, _ = QFileDialog.getOpenFileNames(self, "Imagens do propósito", "", IMG)
        self.ev_list.addItems([f for f in fs if f]); self._read_extra()

    def _ev_del(self):
        for it in self.ev_list.selectedItems():
            self.ev_list.takeItem(self.ev_list.row(it))
        self._read_extra()

    def _ev_auto(self):
        from . import planner
        if not self.p.get("plan"):
            return
        self._snapshot()
        n = planner.assign_inserts(self.p["plan"], self.p["settings"]["event_images"])
        self._refresh(); self.log(f"{n} imagem(ns) distribuídas na timeline.")

    def _card_prev(self):
        out = Path(self.p["dir"]) / "cartela_previa.png"
        fmt = self.p["settings"]["format"]
        self.run(lambda w: render.card_preview(self.p, str(out), fmt),
                 lambda r: self.card_lbl.setPixmap(QPixmap(r).scaled(360, 360, Qt.KeepAspectRatio, Qt.SmoothTransformation)))

    # ---------- imagem inserida no plano ----------
    def _insert_buttons(self):
        h = QHBoxLayout()
        self.c_insmode = QComboBox(); self.c_insmode.addItem("Tela cheia", "tela_cheia"); self.c_insmode.addItem("Janela", "janela")
        b1 = QPushButton("Inserir imagem"); b1.clicked.connect(self._ins_add)
        b2 = QPushButton("Tirar imagem"); b2.clicked.connect(self._ins_del)
        self.c_ins_lbl = QLabel("—"); self.c_ins_lbl.setStyleSheet("color:#aaa")
        for x in (b1, self.c_insmode, b2, self.c_ins_lbl):
            h.addWidget(x)
        return h

    def _ins_add(self):
        c = self._clip()
        if not c:
            return
        opts = self.p["settings"].get("event_images", [])
        f = None
        if opts:
            from PySide6.QtWidgets import QInputDialog
            names = [Path(o).name for o in opts] + ["Outro arquivo…"]
            n, ok = QInputDialog.getItem(self, "Imagem", "Escolha:", names, 0, False)
            if not ok:
                return
            f = opts[names.index(n)] if n != "Outro arquivo…" else None
        if not f:
            f, _ = QFileDialog.getOpenFileName(self, "Imagem", "", IMG)
        if f:
            self._snapshot(); c["insert"] = {"path": f, "mode": self.c_insmode.currentData()}
            self._refresh(self.timeline.sel); self.select_clip(self.timeline.sel)

    def _ins_del(self):
        c = self._clip()
        if c and c.get("insert"):
            self._snapshot(); c.pop("insert"); self._refresh(self.timeline.sel); self.select_clip(self.timeline.sel)

    # ---------- desfazer / refazer / atalhos ----------
    def _setup_history(self):
        self.undo, self.redo = [], []
        for seq, fn in [("Ctrl+Z", self._undo), ("Ctrl+Shift+Z", self._redo), ("Ctrl+Y", self._redo),
                        ("Delete", self._remove), ("Ctrl+S", lambda: self.p and self._read_extra()),
                        ("Space", lambda: self.ptabs.currentWidget().toggle()),
                        ("Ctrl+E", self.export), ("Ctrl+P", self.preview)]:
            sc = QShortcut(QKeySequence(seq), self); sc.activated.connect(fn)

    def _snapshot(self):
        if self.p and self.p.get("plan"):
            self.undo.append(copy.deepcopy(self.p["plan"])); self.redo.clear(); self.undo = self.undo[-50:]

    def _undo(self):
        if self.undo:
            self.redo.append(copy.deepcopy(self.p["plan"])); self.p["plan"] = self.undo.pop(); self._refresh(); self.log("Desfeito.")

    def _redo(self):
        if self.redo:
            self.undo.append(copy.deepcopy(self.p["plan"])); self.p["plan"] = self.redo.pop(); self._refresh(); self.log("Refeito.")
