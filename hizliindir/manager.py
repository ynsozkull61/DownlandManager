"""
İndirme listesi, kuyruk, zamanlayıcı, kategoriler ve ayarlar.
Arayüz tick() metodunu düzenli aralıklarla (ör. 500 ms) çağırır.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from datetime import datetime
from typing import Optional

from .engine import (DownloadItem, DownloadJob, QUEUED, DOWNLOADING, PAUSED,
                     COMPLETED, STOPPED)


def app_data_dir() -> str:
    base = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), ".config")
    d = os.path.join(base, "HizliIndir")
    os.makedirs(d, exist_ok=True)
    return d


def default_download_dir() -> str:
    return os.path.join(os.path.expanduser("~"), "Downloads", "HizliIndir")


DEFAULT_CATEGORIES = {
    "Sıkıştırılmış": "zip rar 7z tar gz bz2 xz iso cab arj lzh",
    "Belgeler": "pdf doc docx xls xlsx ppt pptx odt ods txt rtf csv epub",
    "Müzik": "mp3 wav flac aac ogg wma m4a opus",
    "Videolar": "mp4 mkv avi mov wmv flv webm m4v mpg mpeg 3gp ts",
    "Programlar": "exe msi msix apk dmg deb rpm appimage bat",
    "Resimler": "jpg jpeg png gif bmp webp svg tif tiff ico heic",
}
GENERAL = "Genel"

DEFAULT_SETTINGS = {
    "download_dir": default_download_dir(),
    "use_category_folders": True,
    "connections": 16,
    "settings_version": 2,
    "max_concurrent": 3,
    "show_progress_window": True,
    "show_complete_dialog": True,
    "monitor_clipboard": False,
    "bridge_port": 9614,
    "categories": DEFAULT_CATEGORIES,
    "minimize_to_tray": True,
    # zamanlayıcı
    "sched_enabled": False,
    "sched_start": "02:00",
    "sched_stop_enabled": False,
    "sched_stop": "08:00",
    "sched_days": [0, 1, 2, 3, 4, 5, 6],
    "shutdown_when_done": False,
}


class Manager:
    def __init__(self):
        self.dir = app_data_dir()
        self.settings_path = os.path.join(self.dir, "settings.json")
        self.list_path = os.path.join(self.dir, "downloads.json")
        self.settings = dict(DEFAULT_SETTINGS)
        self.items: list[DownloadItem] = []
        self.jobs: dict[str, DownloadJob] = {}
        self.queue_running = False
        self._lock = threading.RLock()
        self._last_save = 0.0
        self._sched_last_start = ""
        self._sched_last_stop = ""
        self._queue_had_work = False
        self.finished_events: list[DownloadItem] = []   # arayüz bildirimleri için
        self.load()

    # ------------------------------------------------------------ kalıcılık
    def load(self):
        try:
            with open(self.settings_path, encoding="utf-8") as f:
                saved = json.load(f)
            # eski varsayılan (8 bağlantı) yeni varsayılana (16) yükseltilir
            if saved.get("settings_version", 1) < 2:
                if saved.get("connections") == 8:
                    saved["connections"] = 16
                saved["settings_version"] = 2
            self.settings.update(saved)
        except (OSError, ValueError):
            pass
        try:
            with open(self.list_path, encoding="utf-8") as f:
                self.items = [DownloadItem.from_dict(d) for d in json.load(f)]
        except (OSError, ValueError):
            self.items = []

    def save(self):
        with self._lock:
            data = [it.to_dict() for it in self.items]
        tmp = self.list_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self.list_path)
        with open(self.settings_path, "w", encoding="utf-8") as f:
            json.dump(self.settings, f, ensure_ascii=False, indent=1)
        self._last_save = time.time()

    # ------------------------------------------------------------ kategoriler
    def category_for(self, filename: str) -> str:
        ext = os.path.splitext(filename)[1].lower().lstrip(".")
        if not ext:
            return GENERAL
        for name, exts in self.settings["categories"].items():
            if ext in exts.lower().split():
                return name
        return GENERAL

    def folder_for(self, category: str) -> str:
        base = self.settings["download_dir"]
        if self.settings.get("use_category_folders") and category != GENERAL:
            return os.path.join(base, category)
        return base

    def category_names(self) -> list[str]:
        return [GENERAL] + list(self.settings["categories"].keys())

    # ------------------------------------------------------------ işlemler
    def add(self, url: str, filename: str = "", save_dir: str = "",
            category: str = "", headers: Optional[dict] = None,
            start: bool = True, total_size: int = -1,
            resumable: bool = False, connections: int = 0) -> DownloadItem:
        category = category or self.category_for(filename or url.split("?")[0])
        save_dir = save_dir or self.folder_for(category)
        item = DownloadItem(url=url, filename=filename, save_dir=save_dir,
                            category=category, headers=headers or {},
                            connections=int(connections or self.settings["connections"]))
        if filename:
            item.filename = self.unique_name(save_dir, filename)
        with self._lock:
            self.items.append(item)
        if start:
            self.start(item)
        else:
            item.queued = True
            item.status = QUEUED
        self.save()
        return item

    def add_media(self, url: str, title: str, selector: str, audio_only: bool,
                  save_dir: str = "", headers: Optional[dict] = None,
                  est_size: int = -1, start: bool = True,
                  connections: int = 0, prefetch: Optional[list] = None) -> DownloadItem:
        from .media import media_filename
        category = "Müzik" if audio_only else "Videolar"
        if category not in self.settings["categories"]:
            category = GENERAL
        save_dir = save_dir or self.folder_for(category)
        item = DownloadItem(url=url, save_dir=save_dir, category=category,
                            headers=headers or {}, kind="media",
                            media_format=selector, audio_only=audio_only,
                            connections=int(connections or self.settings["connections"]))
        item.filename = self.unique_name(save_dir, media_filename(title, audio_only, save_dir))
        item.total_size = est_size
        item.resumable = True
        item._prefetch = prefetch or None      # kaydedilmez; yalnızca ilk başlatmada
        with self._lock:
            self.items.append(item)
        if start:
            self.start(item)
        else:
            item.queued = True
            item.status = QUEUED
        self.save()
        return item

    def find_duplicate(self, url: str, kind: str = "file") -> Optional[DownloadItem]:
        """Listede aynı adresle bitmemiş bir indirme var mı?"""
        for it in self.items:
            if it.url == url and it.kind == kind and it.status != COMPLETED:
                return it
        return None

    def unique_name(self, save_dir: str, filename: str, exclude=None) -> str:
        """Diskte ve listedeki diğer indirmelerde kullanılmayan bir ad döndürür."""
        taken = {os.path.normcase(os.path.join(i.save_dir, os.path.splitext(i.filename)[0]))
                 for i in self.items if i is not exclude and i.status != COMPLETED}
        root, ext = os.path.splitext(filename)
        n = 0
        while True:
            name = f"{root}{f' ({n})' if n else ''}{ext}"
            p = os.path.join(save_dir, name)
            if (os.path.normcase(os.path.splitext(p)[0]) not in taken
                    and not os.path.exists(p) and not os.path.exists(p + ".hzpart")):
                return name
            n += 1

    def get(self, item_id: str) -> Optional[DownloadItem]:
        for it in self.items:
            if it.id == item_id:
                return it
        return None

    def job(self, item_id: str) -> Optional[DownloadJob]:
        return self.jobs.get(item_id)

    def start(self, item: DownloadItem):
        if item.status == COMPLETED:
            return
        job = self.jobs.get(item.id)
        if job and job.is_alive():
            return
        if item.kind == "media":
            from .media import MediaJob
            job = MediaJob(item, on_finish=self._on_finish)
        else:
            job = DownloadJob(item, on_finish=self._on_finish)
        self.jobs[item.id] = job
        job.start()

    def pause(self, item: DownloadItem):
        """Elle duraklatma: öğe kuyruktan da çıkar."""
        item.queued = False
        job = self.jobs.get(item.id)
        if job:
            job.pause()
        if item.status == QUEUED:
            item.status = STOPPED

    def pause_all(self):
        for it in self.items:
            if it.status in (DOWNLOADING, QUEUED):
                self.pause(it)

    def remove(self, item: DownloadItem, delete_file: bool = False):
        self.pause(item)
        job = self.jobs.pop(item.id, None)
        if job:
            for _ in range(40):
                if not job.is_alive():
                    break
                time.sleep(0.05)
        extra = ()
        if item.kind == "media" and item.status != COMPLETED:
            from .media import leftover_files
            extra = tuple(leftover_files(item))
        for p in (item.temp_path,) + extra + ((item.path,) if delete_file else ()):
            try:
                if os.path.exists(p):
                    os.remove(p)
            except OSError:
                pass
        with self._lock:
            if item in self.items:
                self.items.remove(item)
        self.save()

    def enqueue(self, item: DownloadItem):
        if item.status in (COMPLETED, DOWNLOADING):
            return
        item.queued = True
        item.status = QUEUED

    def dequeue(self, item: DownloadItem):
        if item.status == QUEUED:
            item.status = STOPPED
        item.queued = False

    def move_in_queue(self, item: DownloadItem, delta: int):
        with self._lock:
            i = self.items.index(item)
            j = max(0, min(len(self.items) - 1, i + delta))
            self.items.insert(j, self.items.pop(i))

    def start_queue(self):
        self.queue_running = True
        self._queue_had_work = any(it.queued and it.status != COMPLETED
                                   for it in self.items)

    def stop_queue(self):
        self.queue_running = False
        for it in self.items:
            if it.queued and it.status == DOWNLOADING:
                job = self.jobs.get(it.id)
                if job:
                    job.pause()   # _on_finish tekrar "Kuyrukta" yapar

    def _on_finish(self, item: DownloadItem):
        if item.status == COMPLETED:
            item.queued = False
        elif item.queued and item.status == PAUSED:
            item.status = QUEUED      # kuyruk durduruldu, sırası korunur
        self.finished_events.append(item)

    def active_count(self) -> int:
        return sum(1 for j in self.jobs.values() if j.is_alive())

    # ------------------------------------------------------------ periyodik
    def tick(self):
        self._scheduler()
        if self.queue_running:
            limit = int(self.settings["max_concurrent"])
            running_q = sum(1 for it in self.items
                            if it.queued and it.status == DOWNLOADING)
            for it in self.items:
                if running_q >= limit:
                    break
                if it.queued and it.status == QUEUED:
                    self.start(it)
                    running_q += 1
            # kuyruk bitti mi?
            remaining = [it for it in self.items if it.queued
                         and it.status in (QUEUED, DOWNLOADING)]
            if not remaining:
                self.queue_running = False
                if self._queue_had_work:
                    self._queue_had_work = False
                    self._on_queue_done()
        for j in self.jobs.values():
            if j.is_alive():
                j.sample()
        if time.time() - self._last_save > 3:
            try:
                self.save()
            except OSError:
                pass

    def _scheduler(self):
        s = self.settings
        if not s.get("sched_enabled"):
            return
        now = datetime.now()
        if now.weekday() not in s.get("sched_days", []):
            return
        hm = now.strftime("%H:%M")
        key = now.strftime("%Y-%m-%d ") + hm
        if hm == s.get("sched_start") and self._sched_last_start != key:
            self._sched_last_start = key
            self.start_queue()
        if (s.get("sched_stop_enabled") and hm == s.get("sched_stop")
                and self._sched_last_stop != key):
            self._sched_last_stop = key
            self.stop_queue()

    def _on_queue_done(self):
        if self.settings.get("shutdown_when_done"):
            self.save()
            if sys.platform == "win32":
                subprocess.Popen(["shutdown", "/s", "/t", "60",
                                  "/c", "HızlıIndir: kuyruk tamamlandı, bilgisayar 60 sn içinde kapanacak."])
            else:
                subprocess.Popen(["shutdown", "-h", "+1"])

    def shutdown(self):
        for j in self.jobs.values():
            j.pause()
        deadline = time.time() + 3
        while time.time() < deadline and any(j.is_alive() for j in self.jobs.values()):
            time.sleep(0.05)
        self.save()
