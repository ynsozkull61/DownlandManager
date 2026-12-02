"""Ana pencere: kategori ağacı, indirme listesi, araç çubuğu, sistem tepsisi."""
from __future__ import annotations

import os
import re
from datetime import datetime

from PyQt6.QtCore import Qt, QTimer, pyqtSignal, QObject, QSize
from PyQt6.QtGui import (QAction, QIcon, QPixmap, QPainter, QColor, QPolygonF,
                         QLinearGradient, QGuiApplication, QKeySequence)
from PyQt6.QtCore import QPointF
from PyQt6.QtWidgets import (
    QMainWindow, QTreeWidget, QTreeWidgetItem, QTableWidget, QTableWidgetItem,
    QSplitter, QToolBar, QHeaderView, QMenu, QMessageBox, QSystemTrayIcon,
    QAbstractItemView, QLabel, QStyle, QApplication, QCheckBox,
)

from .engine import (human_size, human_time, QUEUED, DOWNLOADING, PAUSED,
                     COMPLETED, ERROR, STOPPED)
from .dialogs import (AddDialog, ProgressDialog, CompleteDialog, SchedulerDialog,
                      SettingsDialog, MediaDialog, open_path, show_in_folder)
from . import media
from .manager import app_data_dir

COLS = ["Dosya Adı", "Boyut", "Durum", "Kalan Süre", "Aktarım Hızı", "Eklenme Tarihi", "Kategori"]
LINK_RE = re.compile(r"^https?://\S+\.(zip|rar|7z|exe|msi|iso|mp4|mkv|avi|mp3|pdf|apk|gz|tar|dmg|flac|mov|webm|docx?|xlsx?|pptx?)(\?\S*)?$", re.I)


def app_icon() -> QIcon:
    """Özgün uygulama simgesi: yuvarlak köşeli mavi kare içinde aşağı ok."""
    icon = QIcon()
    for size in (16, 24, 32, 48, 64, 128, 256):
        pm = QPixmap(size, size)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        g = QLinearGradient(0, 0, 0, size)
        g.setColorAt(0, QColor("#3aa0ff"))
        g.setColorAt(1, QColor("#1257c9"))
        p.setBrush(g)
        p.setPen(Qt.PenStyle.NoPen)
        r = size * 0.22
        p.drawRoundedRect(0, 0, size, size, r, r)
        s = size
        arrow = QPolygonF([
            QPointF(s * .38, s * .18), QPointF(s * .62, s * .18), QPointF(s * .62, s * .48),
            QPointF(s * .78, s * .48), QPointF(s * .50, s * .76), QPointF(s * .22, s * .48),
            QPointF(s * .38, s * .48)])
        p.setBrush(QColor("white"))
        p.drawPolygon(arrow)
        p.drawRoundedRect(int(s * .2), int(s * .8), int(s * .6), max(1, int(s * .07)), 1, 1)
        p.end()
        icon.addPixmap(pm)
    return icon


def video_icon() -> QIcon:
    """Araç çubuğu için film şeridi + aşağı ok simgesi."""
    icon = QIcon()
    for size in (16, 24, 32, 48):
        pm = QPixmap(size, size)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        s = size
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#e74c3c"))
        p.drawRoundedRect(int(s * .06), int(s * .18), int(s * .88), int(s * .64), s * .14, s * .14)
        p.setBrush(QColor("white"))
        p.drawPolygon(QPolygonF([QPointF(s * .40, s * .32), QPointF(s * .40, s * .68),
                                 QPointF(s * .70, s * .50)]))
        p.end()
        icon.addPixmap(pm)
    return icon


class BridgeSignals(QObject):
    request = pyqtSignal(dict)
    notify = pyqtSignal(str)


class MainWindow(QMainWindow):
    def __init__(self, manager):
        super().__init__()
        self.m = manager
        self.progress_windows: dict[str, ProgressDialog] = {}
        self.bridge_signals = BridgeSignals()
        self.bridge_signals.request.connect(self.on_browser_request)
        self.bridge_signals.notify.connect(lambda t: QMessageBox.information(self, "HızlıIndir", t))
        self._quitting = False
        self._last_clip = ""

        self.setWindowTitle("HızlıIndir")
        self.setWindowIcon(app_icon())
        self.resize(1080, 600)

        self._build_actions()
        self._build_toolbar()
        self._build_menu()

        # sol: kategori ağacı
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setMinimumWidth(180)
        self.tree.itemSelectionChanged.connect(self.refresh)
        self._build_tree()

        # sağ: indirme tablosu
        self.table = QTableWidget(0, len(COLS))
        self.table.setHorizontalHeaderLabels(COLS)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for i, w in enumerate([0, 90, 230, 90, 100, 130, 100]):
            if w:
                self.table.setColumnWidth(i, w)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._context_menu)
        self.table.doubleClicked.connect(self._double_click)
        self.table.itemSelectionChanged.connect(self._update_actions)

        split = QSplitter()
        split.addWidget(self.tree)
        split.addWidget(self.table)
        split.setStretchFactor(1, 1)
        split.setSizes([200, 880])
        self.setCentralWidget(split)

        self.status = QLabel()
        self.statusBar().addWidget(self.status)

        self._build_tray()

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(500)

        QGuiApplication.clipboard().dataChanged.connect(self._clipboard_changed)
        self.refresh()

    # ---------------------------------------------------------- kurulum
    def _icon(self, sp):
        return self.style().standardIcon(sp)

    def _build_actions(self):
        S = QStyle.StandardPixmap
        self.a_add = QAction(self._icon(S.SP_FileDialogNewFolder), "Adres Ekle", self)
        self.a_add.setShortcut(QKeySequence("Ctrl+N"))
        self.a_add.triggered.connect(lambda: self.show_add_dialog())
        self.a_video = QAction(video_icon(), "Video İndir", self)
        self.a_video.setShortcut(QKeySequence("Ctrl+M"))
        self.a_video.triggered.connect(lambda: self.show_media_dialog())
        self.a_resume = QAction(self._icon(S.SP_MediaPlay), "Devam Et", self)
        self.a_resume.triggered.connect(self.resume_selected)
        self.a_stop = QAction(self._icon(S.SP_MediaPause), "Durdur", self)
        self.a_stop.triggered.connect(self.stop_selected)
        self.a_stop_all = QAction(self._icon(S.SP_MediaStop), "Hepsini Durdur", self)
        self.a_stop_all.triggered.connect(self.m.pause_all)
        self.a_delete = QAction(self._icon(S.SP_TrashIcon), "Sil", self)
        self.a_delete.setShortcut(QKeySequence.StandardKey.Delete)
        self.a_delete.triggered.connect(self.delete_selected)
        self.a_delete_done = QAction(self._icon(S.SP_DialogDiscardButton), "Tamamlananları Sil", self)
        self.a_delete_done.triggered.connect(self.delete_completed)
        self.a_queue_start = QAction(self._icon(S.SP_MediaSeekForward), "Kuyruğu Başlat", self)
        self.a_queue_start.triggered.connect(self.m.start_queue)
        self.a_queue_stop = QAction(self._icon(S.SP_BrowserStop), "Kuyruğu Durdur", self)
        self.a_queue_stop.triggered.connect(self.m.stop_queue)
        self.a_sched = QAction(self._icon(S.SP_FileDialogDetailedView), "Zamanlayıcı", self)
        self.a_sched.triggered.connect(lambda: SchedulerDialog(self.m, self).exec())
        self.a_settings = QAction(self._icon(S.SP_FileDialogInfoView), "Ayarlar", self)
        self.a_settings.triggered.connect(lambda: SettingsDialog(self.m, self).exec() and self._build_tree())
        self.a_quit = QAction("Çıkış", self)
        self.a_quit.setShortcut(QKeySequence("Ctrl+Q"))
        self.a_quit.triggered.connect(self.quit_app)

    def _build_toolbar(self):
        tb = QToolBar("Araçlar")
        tb.setIconSize(QSize(28, 28))
        tb.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        tb.setMovable(False)
        for a in (self.a_add, self.a_video, self.a_resume, self.a_stop, self.a_stop_all, self.a_delete,
                  self.a_delete_done, None, self.a_queue_start, self.a_queue_stop,
                  self.a_sched, None, self.a_settings):
            tb.addSeparator() if a is None else tb.addAction(a)
        self.addToolBar(tb)

    def _build_menu(self):
        mb = self.menuBar()
        f = mb.addMenu("Görevler")
        f.addAction(self.a_add)
        f.addAction(self.a_video)
        f.addSeparator()
        f.addAction(self.a_quit)
        d = mb.addMenu("Dosya")
        for a in (self.a_resume, self.a_stop, self.a_delete, self.a_delete_done):
            d.addAction(a)
        dl = mb.addMenu("İndirmeler")
        for a in (self.a_stop_all, self.a_queue_start, self.a_queue_stop, self.a_sched, self.a_settings):
            dl.addAction(a)
        h = mb.addMenu("Yardım")
        h.addAction("Video bileşenlerini güncelle (yt-dlp)", self.update_ytdlp)
        h.addAction("Kayıt dosyasını aç",
                    lambda: open_path(os.path.join(app_data_dir(), "hizliindir.log")))
        h.addAction("Hakkında", lambda: QMessageBox.about(
            self, "HızlıIndir",
            "<b>HızlıIndir 1.4</b><br>Çoklu bağlantılı indirme yöneticisi.<br>"
            "Python + PyQt6 ile yazılmıştır."))

    def _build_tree(self):
        self.tree.blockSignals(True)
        cur = self._tree_key()
        self.tree.clear()
        S = QStyle.StandardPixmap
        root = QTreeWidgetItem(["Tüm İndirmeler"])
        root.setData(0, Qt.ItemDataRole.UserRole, ("all", None))
        root.setIcon(0, self._icon(S.SP_DirIcon))
        for c in self.m.category_names():
            ch = QTreeWidgetItem([c])
            ch.setData(0, Qt.ItemDataRole.UserRole, ("cat", c))
            ch.setIcon(0, self._icon(S.SP_DirClosedIcon))
            root.addChild(ch)
        self.tree.addTopLevelItem(root)
        for label, key in (("Tamamlanmamış", "unfinished"), ("Tamamlanan", "finished"),
                           ("Kuyruk", "queue")):
            it = QTreeWidgetItem([label])
            it.setData(0, Qt.ItemDataRole.UserRole, (key, None))
            it.setIcon(0, self._icon(S.SP_DirLinkIcon))
            self.tree.addTopLevelItem(it)
        self.tree.expandAll()
        # seçimi geri yükle
        sel = root
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            for node in [top] + [top.child(j) for j in range(top.childCount())]:
                if node.data(0, Qt.ItemDataRole.UserRole) == cur:
                    sel = node
        self.tree.setCurrentItem(sel)
        self.tree.blockSignals(False)
        self.refresh()

    def _build_tray(self):
        self.tray = QSystemTrayIcon(app_icon(), self)
        self.tray.setToolTip("HızlıIndir")
        menu = QMenu()
        menu.addAction("Göster", self._show_window)
        menu.addAction(self.a_add)
        menu.addAction(self.a_video)
        menu.addAction(self.a_stop_all)
        menu.addSeparator()
        menu.addAction(self.a_quit)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(
            lambda r: self._show_window() if r == QSystemTrayIcon.ActivationReason.DoubleClick else None)
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray.show()

    def _show_window(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    # ---------------------------------------------------------- liste
    def _tree_key(self):
        it = self.tree.currentItem() if hasattr(self, "tree") else None
        return it.data(0, Qt.ItemDataRole.UserRole) if it else ("all", None)

    def visible_items(self):
        kind, val = self._tree_key()
        out = []
        for it in self.m.items:
            if kind == "cat" and it.category != val:
                continue
            if kind == "unfinished" and it.status == COMPLETED:
                continue
            if kind == "finished" and it.status != COMPLETED:
                continue
            if kind == "queue" and not it.queued:
                continue
            out.append(it)
        return out

    def selected_items(self):
        rows = sorted({i.row() for i in self.table.selectedIndexes()})
        items = []
        for r in rows:
            cell = self.table.item(r, 0)
            if cell:
                it = self.m.get(cell.data(Qt.ItemDataRole.UserRole))
                if it:
                    items.append(it)
        return items

    def refresh(self):
        if not hasattr(self, "table"):
            return
        items = self.visible_items()
        selected_ids = {it.id for it in self.selected_items()}
        self.table.setUpdatesEnabled(False)
        if self.table.rowCount() != len(items):
            self.table.setRowCount(len(items))
        for r, it in enumerate(items):
            job = self.m.job(it.id)
            alive = job is not None and job.is_alive()
            sp = job.speed() if alive else 0
            if it.status == DOWNLOADING:
                st = f"%{it.progress * 100:.1f}"
                if it.detail:
                    st += f"  • {it.detail}"
            elif it.status in (PAUSED, STOPPED) and it.downloaded:
                st = f"{it.status} %{it.progress * 100:.0f}"
            else:
                st = it.status
            vals = [it.filename or it.url, human_size(it.total_size), st,
                    human_time(job.eta()) if alive and sp else "",
                    f"{human_size(sp)}/sn" if sp else "",
                    datetime.fromtimestamp(it.created).strftime("%d.%m.%Y %H:%M"),
                    it.category]
            for c, v in enumerate(vals):
                cell = self.table.item(r, c)
                if cell is None:
                    cell = QTableWidgetItem()
                    self.table.setItem(r, c, cell)
                if cell.text() != v:
                    cell.setText(v)
                if c == 0:
                    cell.setData(Qt.ItemDataRole.UserRole, it.id)
                    cell.setToolTip(it.url)
                    if it.status == ERROR:
                        cell.setForeground(QColor("#c0392b"))
                    elif it.status == COMPLETED:
                        cell.setForeground(QColor("#1e7b34"))
                    else:
                        cell.setForeground(self.palette().text().color())
        # seçimi koru
        self.table.blockSignals(True)
        self.table.clearSelection()
        for r, it in enumerate(items):
            if it.id in selected_ids:
                self.table.selectRow(r)
        self.table.blockSignals(False)
        self.table.setUpdatesEnabled(True)
        self._update_actions()

        total_speed = sum(j.speed() for j in self.m.jobs.values() if j.is_alive())
        q = " • Kuyruk çalışıyor" if self.m.queue_running else ""
        sch = f" • Zamanlayıcı: {self.m.settings['sched_start']}" if self.m.settings.get("sched_enabled") else ""
        self.status.setText(f"{len(self.m.items)} dosya • {self.m.active_count()} etkin indirme • "
                            f"{human_size(total_speed)}/sn{q}{sch}")
        self.tray.setToolTip(f"HızlıIndir — {human_size(total_speed)}/sn" if hasattr(self, "tray") else "")

    def _update_actions(self):
        sel = self.selected_items()
        self.a_resume.setEnabled(any(i.status not in (DOWNLOADING, COMPLETED) for i in sel))
        self.a_stop.setEnabled(any(i.status in (DOWNLOADING, QUEUED) for i in sel))
        self.a_delete.setEnabled(bool(sel))

    def _tick(self):
        self.m.tick()
        while self.m.finished_events:
            it = self.m.finished_events.pop(0)
            if it.status == COMPLETED:
                w = self.progress_windows.pop(it.id, None)
                if w:
                    w.close()
                if self.m.settings.get("show_complete_dialog"):
                    dlg = CompleteDialog(it, self)
                    dlg.show()
                elif self.tray.isVisible():
                    self.tray.showMessage("İndirme tamamlandı", it.filename,
                                          QSystemTrayIcon.MessageIcon.Information, 4000)
            elif it.status == ERROR and self.tray.isVisible():
                self.tray.showMessage("İndirme hatası", f"{it.filename}: {it.error[:100]}",
                                      QSystemTrayIcon.MessageIcon.Warning, 5000)
        self.refresh()

    # ---------------------------------------------------------- işlemler
    def show_add_dialog(self, url: str = "", filename: str = "", headers: dict | None = None):
        if url and (media.is_video_site(url) or media.is_stream_url(url)):
            self.show_media_dialog(url, [], "", headers)
            return
        dlg = AddDialog(self.m, url, filename, headers, self)
        if dlg.exec() and dlg.result_action:
            v = dlg.values()
            start = dlg.result_action == "now"
            if self._resume_duplicate(self.m.find_duplicate(v["url"])):
                return
            item = self.m.add(v["url"], v["filename"], v["save_dir"], v["category"],
                              v["headers"], start=start, connections=v["connections"])
            if start and self.m.settings.get("show_progress_window"):
                self.open_progress(item)
            self.refresh()

    def show_media_dialog(self, page_url: str = "", streams: list | None = None,
                          title: str = "", headers: dict | None = None):
        streams = streams or []
        # sayfada doğrudan bir video dosyası yakalandıysa ve sayfa bir video
        # sitesi değilse, çok bağlantılı normal indirmeyle indirmek daha hızlı
        direct = [s for s in streams if s.get("type") in ("Video", "Ses")]
        if (direct and not (page_url and media.is_video_site(page_url))
                and not any(s.get("type") in ("HLS", "DASH") for s in streams)
                and len(direct) == 1):
            self.show_add_dialog_direct(direct[0]["url"], headers)
            return
        dlg = MediaDialog(self.m, page_url, streams, title, headers, self)
        if dlg.exec() and dlg.result_action:
            v = dlg.values()
            start = dlg.result_action == "now"
            if self._resume_duplicate(self.m.find_duplicate(v["url"], "media")):
                return
            item = self.m.add_media(v["url"], v["title"], v["selector"], v["audio_only"],
                                    v["save_dir"], v["headers"], v["size"], start=start,
                                    prefetch=v.get("prefetch"))
            if start and self.m.settings.get("show_progress_window"):
                self.open_progress(item)
            self.refresh()

    def _resume_duplicate(self, dup) -> bool:
        """Aynı indirme listede varsa kullanıcıya sorar; devam ettirildiyse True."""
        if dup is None:
            return False
        r = QMessageBox.question(
            self, "Zaten listede",
            f"<b>{dup.filename}</b> zaten indirme listesinde "
            f"(%{dup.progress * 100:.0f} indirildi).<br><br>"
            "Kaldığı yerden devam edilsin mi?<br>"
            "<small>Hayır derseniz ayrı bir kopya olarak yeniden indirilir.</small>")
        if r != QMessageBox.StandardButton.Yes:
            return False
        self.m.start(dup)
        if self.m.settings.get("show_progress_window"):
            self.open_progress(dup)
        self.refresh()
        return True

    def show_add_dialog_direct(self, url: str, headers: dict | None = None):
        dlg = AddDialog(self.m, url, "", headers, self)
        if dlg.exec() and dlg.result_action:
            v = dlg.values()
            start = dlg.result_action == "now"
            if self._resume_duplicate(self.m.find_duplicate(v["url"])):
                return
            item = self.m.add(v["url"], v["filename"], v["save_dir"], v["category"],
                              v["headers"], start=start, connections=v["connections"])
            if start and self.m.settings.get("show_progress_window"):
                self.open_progress(item)
            self.refresh()

    def update_ytdlp(self):
        import subprocess
        import sys
        import threading
        if getattr(sys, "frozen", False):
            QMessageBox.information(self, "Güncelleme",
                                    "EXE sürümünde güncelleme için kaynak klasörde Kur.bat ve "
                                    "ardından ExeYap.bat dosyasını yeniden çalıştırın.")
            return
        self.status.setText("yt-dlp güncelleniyor…")
        exe = sys.executable
        if exe.lower().endswith("pythonw.exe"):
            exe = exe[:-5] + ".exe"

        def work():
            flags = 0x08000000 if sys.platform == "win32" else 0   # CREATE_NO_WINDOW
            r = subprocess.run([exe, "-m", "pip", "install", "-U", "yt-dlp[default]", "deno"],
                               capture_output=True, text=True, creationflags=flags)
            self.bridge_signals.notify.emit(
                "Video bileşenleri güncellendi. Değişikliğin geçerli olması için uygulamayı yeniden başlatın."
                if r.returncode == 0 else f"Güncelleme başarısız:\n{(r.stderr or r.stdout)[-600:]}")

        threading.Thread(target=work, daemon=True).start()

    def open_progress(self, item):
        w = self.progress_windows.get(item.id)
        if w is None or not w.isVisible():
            w = ProgressDialog(self.m, item, None)
            w.setWindowIcon(app_icon())
            w.finished.connect(lambda *_: self.progress_windows.pop(item.id, None))
            self.progress_windows[item.id] = w
        w.show()
        w.raise_()

    def resume_selected(self):
        for it in self.selected_items():
            if it.status != COMPLETED:
                self.m.start(it)
                if self.m.settings.get("show_progress_window"):
                    self.open_progress(it)

    def stop_selected(self):
        for it in self.selected_items():
            self.m.pause(it)

    def delete_selected(self):
        sel = self.selected_items()
        if not sel:
            return
        box = QMessageBox(self)
        box.setWindowTitle("Sil")
        box.setText(f"{len(sel)} öğe listeden silinsin mi?")
        cb = QCheckBox("Diskteki dosyaları da sil")
        box.setCheckBox(cb)
        box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if box.exec() == QMessageBox.StandardButton.Yes:
            for it in sel:
                w = self.progress_windows.pop(it.id, None)
                if w:
                    w.close()
                self.m.remove(it, delete_file=cb.isChecked())
            self.table.setRowCount(0)
            self.refresh()

    def delete_completed(self):
        done = [it for it in self.m.items if it.status == COMPLETED]
        if done and QMessageBox.question(self, "Tamamlananları sil",
                                         f"{len(done)} tamamlanmış öğe listeden silinsin mi? "
                                         "(Dosyalar diskte kalır)") == QMessageBox.StandardButton.Yes:
            for it in done:
                self.m.remove(it)
            self.table.setRowCount(0)
            self.refresh()

    def _double_click(self, _):
        sel = self.selected_items()
        if not sel:
            return
        it = sel[0]
        if it.status == COMPLETED:
            if os.path.exists(it.path):
                open_path(it.path)
        else:
            self.open_progress(it)

    def _context_menu(self, pos):
        sel = self.selected_items()
        if not sel:
            return
        it = sel[0]
        menu = QMenu(self)
        if it.status == COMPLETED:
            menu.addAction("Aç", lambda: open_path(it.path))
            menu.addAction("Klasörü aç", lambda: show_in_folder(it.path))
            menu.addSeparator()
        else:
            menu.addAction("İlerlemeyi göster", lambda: self.open_progress(it))
        menu.addAction(self.a_resume)
        menu.addAction(self.a_stop)
        menu.addSeparator()
        menu.addAction("Kuyruğa ekle", lambda: [self.m.enqueue(i) for i in sel])
        menu.addAction("Kuyruktan çıkar", lambda: [self.m.dequeue(i) for i in sel])
        menu.addAction("Kuyrukta yukarı", lambda: self.m.move_in_queue(it, -1))
        menu.addAction("Kuyrukta aşağı", lambda: self.m.move_in_queue(it, 1))
        menu.addSeparator()
        menu.addAction("Adresi kopyala", lambda: QGuiApplication.clipboard().setText(it.url))
        menu.addAction(self.a_delete)
        menu.exec(self.table.viewport().mapToGlobal(pos))
        self.refresh()

    # ---------------------------------------------------------- dış istekler
    def on_browser_request(self, data: dict):
        headers = {}
        if data.get("referrer"):
            headers["Referer"] = data["referrer"]
        if data.get("cookies"):
            headers["Cookie"] = data["cookies"]
        if data.get("userAgent"):
            headers["User-Agent"] = data["userAgent"]
        self._show_window()
        if data.get("kind") == "media":
            self.show_media_dialog(data.get("pageUrl", ""), data.get("streams") or [],
                                   data.get("title", ""), headers)
            return
        self.show_add_dialog(data.get("url", ""), data.get("filename", ""), headers)

    def _clipboard_changed(self):
        if not self.m.settings.get("monitor_clipboard"):
            return
        text = QGuiApplication.clipboard().text().strip()
        if text != self._last_clip and (LINK_RE.match(text) or (
                text.startswith(("http://", "https://")) and " " not in text
                and media.is_video_site(text))):
            self._last_clip = text
            self.show_add_dialog(text)

    # ---------------------------------------------------------- kapanış
    def closeEvent(self, e):
        if (not self._quitting and self.m.settings.get("minimize_to_tray")
                and self.tray.isVisible()):
            e.ignore()
            self.hide()
            self.tray.showMessage("HızlıIndir", "Uygulama arka planda çalışmaya devam ediyor.",
                                  QSystemTrayIcon.MessageIcon.Information, 2500)
            return
        self.quit_app()
        e.accept()

    def quit_app(self):
        if self._quitting:
            return
        if self.m.active_count() and QMessageBox.question(
                self, "Çıkış", "Devam eden indirmeler duraklatılacak. Çıkılsın mı?"
        ) != QMessageBox.StandardButton.Yes:
            return
        self._quitting = True
        self.timer.stop()
        self.m.shutdown()
        self.tray.hide()
        QApplication.quit()
