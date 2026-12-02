"""Yardımcı pencereler: yeni indirme, ilerleme, tamamlandı, zamanlayıcı, ayarlar."""
from __future__ import annotations

import os
import subprocess
import sys
import threading

from PyQt6.QtCore import Qt, QTimer, QTime, pyqtSignal, QObject, QRectF
from PyQt6.QtGui import QPainter, QColor, QGuiApplication
from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QFormLayout, QLineEdit, QComboBox,
    QPushButton, QLabel, QSpinBox, QFileDialog, QProgressBar, QWidget,
    QCheckBox, QTimeEdit, QGroupBox, QTableWidget, QTableWidgetItem,
    QHeaderView, QDialogButtonBox, QTabWidget, QMessageBox, QGridLayout,
)

from .engine import (probe, human_size, human_time, safe_filename,
                     DOWNLOADING, COMPLETED, ERROR)

DAY_NAMES = ["Pzt", "Sal", "Çar", "Per", "Cum", "Cmt", "Paz"]


def open_path(path: str):
    if sys.platform == "win32":
        os.startfile(path)  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])


def show_in_folder(path: str):
    if sys.platform == "win32" and os.path.exists(path):
        subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
    else:
        open_path(os.path.dirname(path))


# ============================================================ Yeni indirme
class _ProbeSignals(QObject):
    done = pyqtSignal(object, str)


class AddDialog(QDialog):
    """Adres ekleme / indirme bilgisi penceresi."""

    def __init__(self, manager, url: str = "", filename: str = "",
                 headers: dict | None = None, parent=None):
        super().__init__(parent)
        self.m = manager
        self.headers = headers or {}
        self.probe_result = None
        self.result_action = None   # "now" | "later"
        self.setWindowTitle("Dosya İndirme Bilgisi")
        self.setMinimumWidth(560)
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)

        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.url = QLineEdit(url)
        self.url.setPlaceholderText("https://...")
        self.url.editingFinished.connect(self._start_probe)
        form.addRow("Adres:", self.url)

        self.category = QComboBox()
        self.category.addItems(self.m.category_names())
        self.category.currentTextChanged.connect(self._category_changed)
        form.addRow("Kategori:", self.category)

        row = QHBoxLayout()
        self.folder = QLineEdit()
        b = QPushButton("…")
        b.setFixedWidth(32)
        b.clicked.connect(self._browse)
        row.addWidget(self.folder)
        row.addWidget(b)
        form.addRow("Kaydet:", row)

        self.name = QLineEdit(filename)
        form.addRow("Dosya adı:", self.name)

        self.conns = QSpinBox()
        self.conns.setRange(1, 32)
        self.conns.setValue(int(self.m.settings["connections"]))
        form.addRow("Bağlantı sayısı:", self.conns)

        self.info = QLabel("Boyut: —")
        form.addRow("", self.info)
        lay.addLayout(form)

        btns = QHBoxLayout()
        self.btn_later = QPushButton("Kuyruğa Ekle")
        self.btn_now = QPushButton("Şimdi İndir")
        self.btn_now.setDefault(True)
        cancel = QPushButton("İptal")
        btns.addStretch()
        btns.addWidget(self.btn_later)
        btns.addWidget(self.btn_now)
        btns.addWidget(cancel)
        lay.addLayout(btns)
        self.btn_now.clicked.connect(lambda: self._accept("now"))
        self.btn_later.clicked.connect(lambda: self._accept("later"))
        cancel.clicked.connect(self.reject)

        self._sig = _ProbeSignals()
        self._sig.done.connect(self._probe_done)
        self._probed_url = ""

        if filename:
            self._set_category(self.m.category_for(filename))
        else:
            self._category_changed(self.category.currentText())
        if not url:
            clip = QGuiApplication.clipboard().text().strip()
            if clip.lower().startswith(("http://", "https://")) and " " not in clip:
                self.url.setText(clip)
        if self.url.text():
            self._start_probe()

    def _set_category(self, cat: str):
        i = self.category.findText(cat)
        if i >= 0:
            self.category.setCurrentIndex(i)
        self._category_changed(cat)

    def _category_changed(self, cat: str):
        self.folder.setText(self.m.folder_for(cat))

    def _browse(self):
        d = QFileDialog.getExistingDirectory(self, "Klasör seç", self.folder.text())
        if d:
            self.folder.setText(d)

    def _start_probe(self):
        url = self.url.text().strip()
        if not url.lower().startswith(("http://", "https://")) or url == self._probed_url:
            return
        self._probed_url = url
        self.info.setText("Bilgi alınıyor…")
        headers = self.headers

        def work():
            try:
                self._sig.done.emit(probe(url, headers), "")
            except Exception as e:  # noqa: BLE001
                self._sig.done.emit(None, str(e))

        threading.Thread(target=work, daemon=True).start()

    def _probe_done(self, pr, err: str):
        if pr is None:
            self.info.setText(f"Bilgi alınamadı: {err[:120]}")
            return
        self.probe_result = pr
        if not self.name.text().strip():
            self.name.setText(pr.filename)
            self._set_category(self.m.category_for(pr.filename))
        resume = "Devam ettirilebilir" if pr.resumable else "Devam ettirme desteklenmiyor"
        self.info.setText(f"Boyut: {human_size(pr.size)}   •   {resume}")

    def _accept(self, action: str):
        if not self.url.text().strip().lower().startswith(("http://", "https://")):
            QMessageBox.warning(self, "Geçersiz adres", "Lütfen http veya https ile başlayan bir adres girin.")
            return
        self.result_action = action
        self.accept()

    def values(self) -> dict:
        name = self.name.text().strip()
        return {
            "url": self.url.text().strip(),
            "filename": safe_filename(name) if name else "",
            "save_dir": self.folder.text().strip(),
            "category": self.category.currentText(),
            "connections": self.conns.value(),
            "headers": self.headers,
        }


# ============================================================ Parça çubuğu
class SegmentBar(QWidget):
    """Her bağlantının indirdiği bölgeyi gösteren çubuk."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.item = None
        self.setMinimumHeight(18)

    def paintEvent(self, _):
        p = QPainter(self)
        r = self.rect().adjusted(0, 0, -1, -1)
        p.fillRect(r, QColor("#e8edf3"))
        it = self.item
        if it and it.total_size > 0:
            w = r.width()
            for s in list(it.segments):
                x = r.left() + w * s.start / it.total_size
                dw = w * s.downloaded / it.total_size
                p.fillRect(QRectF(x, r.top(), max(dw, 0.5), r.height()), QColor("#2f80ed"))
                p.setPen(QColor("#1b4f9c"))
                p.drawLine(int(x), r.top(), int(x), r.bottom())
        elif it and it.status == COMPLETED:
            p.fillRect(r, QColor("#2f80ed"))
        p.setPen(QColor("#9aa7b5"))
        p.drawRect(r)


# ============================================================ İlerleme
class ProgressDialog(QDialog):
    def __init__(self, manager, item, parent=None):
        super().__init__(parent)
        self.m = manager
        self.item = item
        self.setWindowTitle(f"%0 {item.filename or 'İndiriliyor'}")
        self.setMinimumWidth(520)
        lay = QVBoxLayout(self)

        tabs = QTabWidget()
        lay.addWidget(tabs)

        status = QWidget()
        g = QGridLayout(status)
        self.lbl = {}
        rows = [("url", "Adres"), ("status", "Durum"), ("size", "Dosya boyutu"),
                ("done", "İndirilen"), ("speed", "Aktarım hızı"),
                ("eta", "Kalan süre"), ("resume", "Devam ettirme")]
        for i, (k, t) in enumerate(rows):
            g.addWidget(QLabel(t + ":"), i, 0)
            lab = QLabel()
            lab.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            g.addWidget(lab, i, 1)
            self.lbl[k] = lab
        self.lbl["url"].setWordWrap(True)
        g.setColumnStretch(1, 1)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setTextVisible(False)
        g.addWidget(self.bar, len(rows), 0, 1, 2)
        self.seg = SegmentBar()
        self.seg.item = item
        g.addWidget(self.seg, len(rows) + 1, 0, 1, 2)
        tabs.addTab(status, "İndirme durumu")

        conns = QWidget()
        cl = QVBoxLayout(conns)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["#", "İndirilen", "Bilgi"])
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        cl.addWidget(self.table)
        tabs.addTab(conns, "Bağlantılar")

        btns = QHBoxLayout()
        self.btn_toggle = QPushButton("Duraklat")
        self.btn_toggle.clicked.connect(self._toggle)
        self.btn_cancel = QPushButton("Kapat")
        self.btn_cancel.clicked.connect(self.close)
        btns.addStretch()
        btns.addWidget(self.btn_toggle)
        btns.addWidget(self.btn_cancel)
        lay.addLayout(btns)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(500)
        self.refresh()

    def _toggle(self):
        if self.item.status == DOWNLOADING:
            self.m.pause(self.item)
        else:
            self.m.start(self.item)

    def refresh(self):
        it = self.item
        job = self.m.job(it.id)
        sp = job.speed() if job and job.is_alive() else 0
        pct = it.progress * 100
        self.setWindowTitle(f"%{pct:.0f} {it.filename}")
        self.lbl["url"].setText(it.url if len(it.url) < 160 else it.url[:157] + "…")
        st = it.status + (f" — {it.error}" if it.status == ERROR and it.error else "")
        if job and it.status == DOWNLOADING:
            if it.detail:
                st += f" — {it.detail}"
            elif job.active_connections:
                st += f" ({job.active_connections} bağlantı)"
        self.lbl["status"].setText(st)
        self.lbl["size"].setText(human_size(it.total_size))
        self.lbl["done"].setText(f"{human_size(it.downloaded)}  (%{pct:.2f})")
        self.lbl["speed"].setText(f"{human_size(sp)}/sn" if sp else "")
        self.lbl["eta"].setText(human_time(job.eta()) if job and sp else "")
        self.lbl["resume"].setText("Evet" if it.resumable else ("Hayır" if it.total_size >= 0 else "?"))
        self.bar.setValue(int(it.progress * 1000))
        self.seg.update()

        segs = list(it.segments)
        self.table.setRowCount(len(segs))
        for i, s in enumerate(segs):
            info = "Tamamlandı" if s.done else ("Veri alınıyor…" if it.status == DOWNLOADING else "Beklemede")
            for c, v in enumerate((str(i + 1), human_size(s.downloaded), info)):
                self.table.setItem(i, c, QTableWidgetItem(v))

        self.btn_toggle.setText("Duraklat" if it.status == DOWNLOADING else "Devam Et")
        self.btn_toggle.setEnabled(it.status != COMPLETED)
        if it.status == COMPLETED:
            self.timer.stop()
            self.close()


class CompleteDialog(QDialog):
    def __init__(self, item, parent=None):
        super().__init__(parent)
        self.setWindowTitle("İndirme tamamlandı")
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(f"<b>{item.filename}</b> indirildi."))
        lay.addWidget(QLabel(f"Boyut: {human_size(item.total_size)}"))
        path = QLineEdit(item.path)
        path.setReadOnly(True)
        lay.addWidget(path)
        row = QHBoxLayout()
        b1 = QPushButton("Aç")
        b2 = QPushButton("Klasörü Aç")
        b3 = QPushButton("Kapat")
        b1.clicked.connect(lambda: (open_path(item.path), self.close()))
        b2.clicked.connect(lambda: (show_in_folder(item.path), self.close()))
        b3.clicked.connect(self.close)
        for b in (b1, b2, b3):
            row.addWidget(b)
        lay.addLayout(row)
        self.setMinimumWidth(440)


# ============================================================ Zamanlayıcı
class SchedulerDialog(QDialog):
    def __init__(self, manager, parent=None):
        super().__init__(parent)
        self.m = manager
        s = manager.settings
        self.setWindowTitle("Zamanlayıcı")
        lay = QVBoxLayout(self)

        g1 = QGroupBox("Başlatma")
        f1 = QFormLayout(g1)
        self.en = QCheckBox("Kuyruğu belirli saatte başlat")
        self.en.setChecked(s["sched_enabled"])
        self.start = QTimeEdit(QTime.fromString(s["sched_start"], "HH:mm"))
        self.start.setDisplayFormat("HH:mm")
        f1.addRow(self.en)
        f1.addRow("Saat:", self.start)
        days = QHBoxLayout()
        self.days = []
        for i, n in enumerate(DAY_NAMES):
            c = QCheckBox(n)
            c.setChecked(i in s["sched_days"])
            self.days.append(c)
            days.addWidget(c)
        f1.addRow("Günler:", days)
        lay.addWidget(g1)

        g2 = QGroupBox("Durdurma")
        f2 = QFormLayout(g2)
        self.stop_en = QCheckBox("Kuyruğu belirli saatte durdur")
        self.stop_en.setChecked(s["sched_stop_enabled"])
        self.stop = QTimeEdit(QTime.fromString(s["sched_stop"], "HH:mm"))
        self.stop.setDisplayFormat("HH:mm")
        f2.addRow(self.stop_en)
        f2.addRow("Saat:", self.stop)
        lay.addWidget(g2)

        g3 = QGroupBox("Kuyruk")
        f3 = QFormLayout(g3)
        self.maxc = QSpinBox()
        self.maxc.setRange(1, 20)
        self.maxc.setValue(int(s["max_concurrent"]))
        f3.addRow("Aynı anda indirilecek dosya:", self.maxc)
        self.shut = QCheckBox("Kuyruk bitince bilgisayarı kapat")
        self.shut.setChecked(s["shutdown_when_done"])
        f3.addRow(self.shut)
        lay.addWidget(g3)

        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok |
                              QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self._save)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def _save(self):
        s = self.m.settings
        s["sched_enabled"] = self.en.isChecked()
        s["sched_start"] = self.start.time().toString("HH:mm")
        s["sched_days"] = [i for i, c in enumerate(self.days) if c.isChecked()]
        s["sched_stop_enabled"] = self.stop_en.isChecked()
        s["sched_stop"] = self.stop.time().toString("HH:mm")
        s["max_concurrent"] = self.maxc.value()
        s["shutdown_when_done"] = self.shut.isChecked()
        self.m.save()
        self.accept()


# ============================================================ Ayarlar
class SettingsDialog(QDialog):
    def __init__(self, manager, parent=None):
        super().__init__(parent)
        self.m = manager
        s = manager.settings
        self.setWindowTitle("Ayarlar")
        self.setMinimumWidth(560)
        lay = QVBoxLayout(self)
        tabs = QTabWidget()
        lay.addWidget(tabs)

        # Genel
        w = QWidget()
        f = QFormLayout(w)
        row = QHBoxLayout()
        self.dir = QLineEdit(s["download_dir"])
        b = QPushButton("…")
        b.setFixedWidth(32)
        b.clicked.connect(self._browse)
        row.addWidget(self.dir)
        row.addWidget(b)
        f.addRow("İndirme klasörü:", row)
        self.catdirs = QCheckBox("Her kategori için alt klasör kullan")
        self.catdirs.setChecked(s["use_category_folders"])
        f.addRow(self.catdirs)
        self.conns = QSpinBox()
        self.conns.setRange(1, 32)
        self.conns.setValue(int(s["connections"]))
        f.addRow("Varsayılan bağlantı sayısı:", self.conns)
        self.prog = QCheckBox("İndirme başlayınca ilerleme penceresini göster")
        self.prog.setChecked(s["show_progress_window"])
        f.addRow(self.prog)
        self.comp = QCheckBox("İndirme bitince bildirim penceresi göster")
        self.comp.setChecked(s["show_complete_dialog"])
        f.addRow(self.comp)
        self.clip = QCheckBox("Panoya kopyalanan indirme bağlantılarını yakala")
        self.clip.setChecked(s["monitor_clipboard"])
        f.addRow(self.clip)
        self.tray = QCheckBox("Kapatınca sistem tepsisine küçült")
        self.tray.setChecked(s["minimize_to_tray"])
        f.addRow(self.tray)
        self.port = QSpinBox()
        self.port.setRange(1024, 65535)
        self.port.setValue(int(s["bridge_port"]))
        f.addRow("Tarayıcı köprü portu:", self.port)
        tabs.addTab(w, "Genel")

        # Kategoriler
        w2 = QWidget()
        v = QVBoxLayout(w2)
        v.addWidget(QLabel("Uzantıları boşlukla ayırın. Eşleşmeyen dosyalar \"Genel\" kategorisine gider."))
        self.cats = QTableWidget(0, 2)
        self.cats.setHorizontalHeaderLabels(["Kategori", "Uzantılar"])
        self.cats.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.cats.verticalHeader().setVisible(False)
        for name, exts in s["categories"].items():
            r = self.cats.rowCount()
            self.cats.insertRow(r)
            self.cats.setItem(r, 0, QTableWidgetItem(name))
            self.cats.setItem(r, 1, QTableWidgetItem(exts))
        v.addWidget(self.cats)
        rb = QHBoxLayout()
        add = QPushButton("Kategori Ekle")
        rem = QPushButton("Seçiliyi Sil")
        add.clicked.connect(self._add_cat)
        rem.clicked.connect(lambda: self.cats.removeRow(self.cats.currentRow()))
        rb.addWidget(add)
        rb.addWidget(rem)
        rb.addStretch()
        v.addLayout(rb)
        tabs.addTab(w2, "Kategoriler")

        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok |
                              QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self._save)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def _browse(self):
        d = QFileDialog.getExistingDirectory(self, "İndirme klasörü", self.dir.text())
        if d:
            self.dir.setText(d)

    def _add_cat(self):
        r = self.cats.rowCount()
        self.cats.insertRow(r)
        self.cats.setItem(r, 0, QTableWidgetItem("Yeni kategori"))
        self.cats.setItem(r, 1, QTableWidgetItem(""))
        self.cats.editItem(self.cats.item(r, 0))

    def _save(self):
        s = self.m.settings
        old_port = s["bridge_port"]
        s["download_dir"] = self.dir.text().strip() or s["download_dir"]
        s["use_category_folders"] = self.catdirs.isChecked()
        s["connections"] = self.conns.value()
        s["show_progress_window"] = self.prog.isChecked()
        s["show_complete_dialog"] = self.comp.isChecked()
        s["monitor_clipboard"] = self.clip.isChecked()
        s["minimize_to_tray"] = self.tray.isChecked()
        s["bridge_port"] = self.port.value()
        cats = {}
        for r in range(self.cats.rowCount()):
            n = (self.cats.item(r, 0).text() if self.cats.item(r, 0) else "").strip()
            e = (self.cats.item(r, 1).text() if self.cats.item(r, 1) else "").strip()
            if n and n != "Genel":
                cats[n] = e.lower().replace(".", "").replace(",", " ")
        s["categories"] = cats
        self.m.save()
        if old_port != s["bridge_port"]:
            QMessageBox.information(self, "Ayarlar",
                                    "Port değişikliği uygulama yeniden başlatılınca geçerli olur. "
                                    "Tarayıcı eklentisindeki portu da güncelleyin.")
        self.accept()


# ============================================================ Video indirme
class _MediaSignals(QObject):
    done = pyqtSignal(int, object, str)   # istek no, MediaInfo, hata


class MediaDialog(QDialog):
    """Video/ses indirme penceresi: kaynak ve kalite seçimi."""

    def __init__(self, manager, page_url: str = "", streams: list | None = None,
                 title: str = "", headers: dict | None = None, parent=None):
        super().__init__(parent)
        from . import media
        self.media = media
        self.m = manager
        self.headers = headers or {}
        self.page_title = title
        self.info = None
        self.result_action = None
        self._req = 0
        self._tried = set()
        self.setWindowTitle("Video İndir")
        self.setMinimumWidth(600)
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)

        lay = QVBoxLayout(self)
        form = QFormLayout()

        self.source = QComboBox()
        self.source.setEditable(True)
        self.source.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        if page_url:
            self.source.addItem(f"Sayfa: {page_url}", page_url)
        for s in streams or []:
            u = s.get("url", "") if isinstance(s, dict) else str(s)
            if u and u != page_url:
                kind = (s.get("type") if isinstance(s, dict) else "") or "Akış"
                short = u if len(u) < 90 else u[:87] + "…"
                self.source.addItem(f"{kind}: {short}", u)
        if not page_url and not streams:
            clip = QGuiApplication.clipboard().text().strip()
            if clip.lower().startswith(("http://", "https://")) and " " not in clip:
                self.source.addItem(clip, clip)
        self.source.activated.connect(lambda _: self._analyze())
        self.source.lineEdit().returnPressed.connect(self._analyze_typed)
        form.addRow("Kaynak:", self.source)

        self.lbl_title = QLabel("—")
        self.lbl_title.setWordWrap(True)
        form.addRow("Başlık:", self.lbl_title)

        self.quality = QComboBox()
        self.quality.currentIndexChanged.connect(self._quality_changed)
        form.addRow("Kalite:", self.quality)

        row = QHBoxLayout()
        self.folder = QLineEdit()
        b = QPushButton("…")
        b.setFixedWidth(32)
        b.clicked.connect(self._browse)
        row.addWidget(self.folder)
        row.addWidget(b)
        form.addRow("Kaydet:", row)

        self.name = QLineEdit()
        form.addRow("Dosya adı:", self.name)

        self.status = QLabel("")
        self.status.setWordWrap(True)
        form.addRow("", self.status)
        lay.addLayout(form)

        btns = QHBoxLayout()
        self.btn_later = QPushButton("Kuyruğa Ekle")
        self.btn_now = QPushButton("Şimdi İndir")
        self.btn_now.setDefault(True)
        cancel = QPushButton("İptal")
        btns.addStretch()
        for x in (self.btn_later, self.btn_now, cancel):
            btns.addWidget(x)
        lay.addLayout(btns)
        self.btn_now.clicked.connect(lambda: self._accept("now"))
        self.btn_later.clicked.connect(lambda: self._accept("later"))
        cancel.clicked.connect(self.reject)
        self._set_busy(True)

        self._sig = _MediaSignals()
        self._sig.done.connect(self._done)

        ok, msg = media.available()
        if not ok:
            self.status.setText(msg)
            self.btn_now.setEnabled(False)
            self.btn_later.setEnabled(False)
        elif self.source.count():
            self._analyze()
        else:
            self.status.setText("Video sayfasının adresini Kaynak kutusuna yapıştırıp Enter'a basın.")

    # ---- yardımcılar ----
    def _set_busy(self, busy: bool):
        self.btn_now.setEnabled(not busy)
        self.btn_later.setEnabled(not busy)

    def _browse(self):
        d = QFileDialog.getExistingDirectory(self, "Klasör seç", self.folder.text())
        if d:
            self.folder.setText(d)

    def _current_url(self) -> str:
        i = self.source.currentIndex()
        data = self.source.itemData(i) if i >= 0 else None
        if data and self.source.currentText() == self.source.itemText(i):
            return data
        return self.source.currentText().strip()

    def _analyze_typed(self):
        url = self.source.currentText().strip()
        if url.lower().startswith(("http://", "https://")):
            self.source.addItem(url, url)
            self.source.setCurrentIndex(self.source.count() - 1)
            self._analyze()

    def _analyze(self):
        url = self._current_url()
        if not url.lower().startswith(("http://", "https://")):
            return
        self._tried.add(url)
        self._req += 1
        req = self._req
        self.info = None
        self.quality.clear()
        self._set_busy(True)
        self.status.setText("Video bilgileri alınıyor… (birkaç saniye sürebilir)")
        headers = self.headers
        media = self.media

        def work():
            try:
                self._sig.done.emit(req, media.analyze(url, headers), "")
            except Exception as e:  # noqa: BLE001
                self._sig.done.emit(req, None, str(e).replace("ERROR: ", ""))

        threading.Thread(target=work, daemon=True).start()

    def _done(self, req: int, info, err: str):
        if req != self._req:
            return
        if info is None or not info.qualities:
            # sayfa desteklenmiyorsa yakalanan akışlardan birini dene
            for i in range(self.source.count()):
                u = self.source.itemData(i)
                if u and u not in self._tried:
                    self.source.setCurrentIndex(i)
                    self.status.setText("Sayfa desteklenmedi, yakalanan akış deneniyor…")
                    self._analyze()
                    return
            self.status.setText(f"Bu adresten video alınamadı.\n{err[:300]}")
            return
        self.info = info
        title = info.title
        if self.page_title and (info.extractor.lower() in ("generic", "html5mediaembed")
                                or title.startswith(self.page_title)):
            title = self.page_title
        self.title = title
        dur = f"  ({human_time(info.duration)})" if info.duration else ""
        self.lbl_title.setText(f"{title}{dur}  •  {info.extractor}")
        for q in info.qualities:
            size = f"  ~{human_size(q.size)}" if q.size and q.size > 0 else ""
            self.quality.addItem(f"{q.label}{size}", q)
        self.status.setText("")
        self._set_busy(False)
        self._quality_changed()

    def _quality_changed(self, *_):
        q = self.quality.currentData()
        if not q or not self.info:
            return
        cat = "Müzik" if q.audio_only else "Videolar"
        if cat not in self.m.settings["categories"]:
            cat = "Genel"
        self.folder.setText(self.m.folder_for(cat))
        stem = safe_filename(self.title)[:150]
        self.name.setText(stem + (".mp3" if q.audio_only else ".mp4"))

    def _accept(self, action: str):
        if not self.info or not self.quality.currentData():
            return
        self.result_action = action
        self.accept()

    def values(self) -> dict:
        q = self.quality.currentData()
        name = os.path.splitext(self.name.text().strip())[0] or self.title
        try:   # analizde alınan akış adresleri: indirme ikinci kez sorgulamadan başlar
            prefetch = self.media.select_formats(self.info.raw, q.selector)
        except Exception:  # noqa: BLE001
            prefetch = []
        return {"url": self.info.url, "title": name, "selector": q.selector,
                "prefetch": prefetch,
                "audio_only": q.audio_only, "save_dir": self.folder.text().strip(),
                "size": q.size, "headers": self.headers}
