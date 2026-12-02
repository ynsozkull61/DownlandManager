"""
Çoklu bağlantılı, devam ettirilebilir indirme motoru.

- Sunucu Range destekliyorsa dosya N parçaya bölünür, her parça ayrı
  bağlantıyla aynı anda indirilir.
- Dinamik bölümleme: bir bağlantı işini bitirince, kalan en büyük parça
  ikiye bölünür ve boşta kalan bağlantı ikinci yarıyı devralır.
- Duraklatılan ya da yarıda kalan indirmeler kaldığı yerden devam eder
  (parça ilerlemeleri DownloadItem içinde saklanır).
"""
from __future__ import annotations

import os
import re
import sys
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field, asdict
from typing import Callable, Optional
from urllib.parse import urlparse, unquote

import logging

import requests
import requests.adapters

log = logging.getLogger("hizliindir.engine")


def _kill_response(r):
    """Başka bir iş parçacığında bekleyen okumayı hemen sonlandırır."""
    import socket
    try:
        sock = getattr(getattr(r.raw, "_connection", None), "sock", None)
        if sock is None:
            fp = getattr(r.raw, "_fp", None)
            sock = getattr(getattr(getattr(fp, "fp", None), "raw", None), "_sock", None)
        if sock is not None:
            sock.shutdown(socket.SHUT_RDWR)
    except Exception:  # noqa: BLE001
        pass
    try:
        r.close()
    except Exception:  # noqa: BLE001
        pass


class _SlowConnection(Exception):
    """Diğerlerinden çok yavaş kalan bağlantı: kesip yeniden bağlan."""

CHUNK = 256 * 1024             # okuma tamponu
MIN_SPLIT = 512 * 1024          # bu boyuttan küçük kalan parçalar bölünmez
MAX_RETRIES = 15
CONNECT_TIMEOUT = 8
READ_TIMEOUT = 12                # bu kadar saniye veri gelmezse yeniden bağlan
SLOW_CHECK_AFTER = 6             # bir istek bu kadar saniyedir sürüyorsa hızına bak
STALL_SECS = 4                   # diğerleri akarken bu kadar sn veri gelmeyen bağlantı kesilir
DEFAULT_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")

# Durumlar
QUEUED = "Kuyrukta"
DOWNLOADING = "İndiriliyor"
PAUSED = "Duraklatıldı"
COMPLETED = "Tamamlandı"
ERROR = "Hata"
STOPPED = "Durduruldu"


@dataclass
class Segment:
    start: int
    end: int                 # dahil; -1 = boyut bilinmiyor (sona kadar)
    downloaded: int = 0

    @property
    def pos(self) -> int:
        return self.start + self.downloaded

    @property
    def remaining(self) -> int:
        if self.end < 0:
            return -1
        return max(0, self.end - self.pos + 1)

    @property
    def done(self) -> bool:
        return self.end >= 0 and self.pos > self.end


@dataclass
class DownloadItem:
    url: str
    filename: str = ""
    save_dir: str = ""
    category: str = "Genel"
    connections: int = 8
    headers: dict = field(default_factory=dict)
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    status: str = STOPPED
    total_size: int = -1
    resumable: bool = False
    segments: list = field(default_factory=list)
    created: float = field(default_factory=time.time)
    finished: float = 0.0
    error: str = ""
    queued: bool = False
    kind: str = "file"            # "file" | "media"
    media_format: str = ""        # yt-dlp biçim seçici
    audio_only: bool = False
    detail: str = ""              # alt durum (ör. "Ses indiriliyor")
    max_request: int = 0          # tek HTTP isteğinde en fazla bayt (0 = sınırsız)
    parts: list = field(default_factory=list)   # video: görüntü/ses alt indirmeleri

    # ---- yardımcılar ----
    @property
    def path(self) -> str:
        return os.path.join(self.save_dir, self.filename)

    @property
    def temp_path(self) -> str:
        return self.path + ".hzpart"

    @property
    def downloaded(self) -> int:
        return sum(s.downloaded for s in self.segments)

    @property
    def progress(self) -> float:
        if self.status == COMPLETED:
            return 1.0
        if self.total_size <= 0:
            return 0.0
        return min(1.0, self.downloaded / self.total_size)

    def to_dict(self) -> dict:
        d = asdict(self)
        if d["status"] == DOWNLOADING:
            d["status"] = PAUSED
        d["detail"] = ""
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "DownloadItem":
        segs = [Segment(**s) for s in d.pop("segments", [])]
        known = {f for f in cls.__dataclass_fields__}
        item = cls(**{k: v for k, v in d.items() if k in known})
        item.segments = segs
        return item


# ---------------------------------------------------------------- yardımcılar
def human_size(n: float) -> str:
    if n is None or n < 0:
        return "Bilinmiyor"
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.2f} {unit}"
        n /= 1024
    return f"{n:.2f} TB"


def human_time(sec: float) -> str:
    if sec is None or sec < 0 or sec == float("inf"):
        return ""
    sec = int(sec)
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h} sa {m} dk"
    if m:
        return f"{m} dk {s} sn"
    return f"{s} sn"


_INVALID = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def safe_filename(name: str) -> str:
    name = _INVALID.sub("_", name).strip().strip(".")
    return name[:200] or "indirilen_dosya"


def filename_from_headers(headers, url: str) -> str:
    cd = headers.get("Content-Disposition", "") if headers else ""
    m = re.search(r"filename\*\s*=\s*[^']*'[^']*'([^;]+)", cd, re.I)
    if m:
        return safe_filename(unquote(m.group(1).strip().strip('"')))
    m = re.search(r'filename\s*=\s*"?([^";]+)"?', cd, re.I)
    if m:
        return safe_filename(unquote(m.group(1).strip()))
    path = unquote(urlparse(url).path)
    base = os.path.basename(path.rstrip("/"))
    return safe_filename(base) if base else "indirilen_dosya"


def unique_path(path: str) -> str:
    if not os.path.exists(path) and not os.path.exists(path + ".hzpart"):
        return path
    root, ext = os.path.splitext(path)
    i = 1
    while True:
        p = f"{root} ({i}){ext}"
        if not os.path.exists(p) and not os.path.exists(p + ".hzpart"):
            return p
        i += 1


def split_segments(size: int, connections: int) -> list:
    """Dosyayı bağlantı sayısı kadar eşit parçaya böler."""
    n = max(1, min(int(connections), 32))
    n = max(1, min(n, size // MIN_SPLIT or 1))      # küçük dosyaları gereksiz bölme
    part = size // n
    return [Segment(i * part, size - 1 if i == n - 1 else (i + 1) * part - 1)
            for i in range(n)]


def _make_sparse(f):
    """Windows'ta dosyayı seyrek yap: ileri konumlara yazarken NTFS'in aradaki
    boşluğu sıfırlarla doldurması (yavaş başlama / takılma) önlenir."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        import msvcrt
        from ctypes import wintypes
        FSCTL_SET_SPARSE = 0x000900C4
        h = msvcrt.get_osfhandle(f.fileno())
        ret = wintypes.DWORD()
        ctypes.windll.kernel32.DeviceIoControl(
            wintypes.HANDLE(h), FSCTL_SET_SPARSE, None, 0, None, 0,
            ctypes.byref(ret), None)
    except Exception:  # noqa: BLE001
        pass


@dataclass
class ProbeResult:
    final_url: str
    filename: str
    size: int
    resumable: bool
    content_type: str


def build_headers(extra: dict | None) -> dict:
    h = {"User-Agent": DEFAULT_UA, "Accept-Encoding": "identity"}
    for k, v in (extra or {}).items():
        if v:
            h[k] = v
    return h


def probe(url: str, headers: dict | None = None, timeout: float = 15) -> ProbeResult:
    """Dosya adı, boyut ve Range desteğini öğrenir."""
    h = build_headers(headers)
    h["Range"] = "bytes=0-0"
    with requests.get(url, headers=h, stream=True, timeout=timeout,
                      allow_redirects=True) as r:
        r.raise_for_status()
        size = -1
        resumable = False
        if r.status_code == 206:
            cr = r.headers.get("Content-Range", "")
            m = re.search(r"/(\d+)", cr)
            if m:
                size = int(m.group(1))
                resumable = True
        else:
            cl = r.headers.get("Content-Length")
            if cl and cl.isdigit():
                size = int(cl)
        return ProbeResult(
            final_url=r.url,
            filename=filename_from_headers(r.headers, r.url),
            size=size,
            resumable=resumable,
            content_type=r.headers.get("Content-Type", ""),
        )


# ------------------------------------------------------------------ motor
class DownloadJob:
    """Tek bir DownloadItem'ı arka planda indirir."""

    def __init__(self, item: DownloadItem,
                 on_finish: Optional[Callable[[DownloadItem], None]] = None):
        self.item = item
        self.on_finish = on_finish
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._threads: list[threading.Thread] = []
        self._samples: deque = deque(maxlen=40)   # (zaman, toplam bayt)
        self._main: Optional[threading.Thread] = None
        self._error: Optional[str] = None
        self.active_connections = 0
        self._resp: dict[int, list] = {}      # parça -> [yanıt, son veri zamanı]
        self._stalled: set[int] = set()

    # ---- dış arayüz ----
    def start(self):
        if self._main and self._main.is_alive():
            return
        self._stop.clear()
        self._error = None
        self.item.status = DOWNLOADING
        self.item.error = ""
        self._main = threading.Thread(target=self._run, daemon=True)
        self._main.start()

    def pause(self):
        self._stop.set()

    def is_alive(self) -> bool:
        return bool(self._main and self._main.is_alive())

    def speed(self) -> float:
        """Son ~4 saniyedeki ortalama hız (bayt/sn)."""
        s = self._samples
        if len(s) < 2:
            return 0.0
        now = time.time()
        while len(s) > 2 and now - s[0][0] > 4:
            s.popleft()
        dt = s[-1][0] - s[0][0]
        return (s[-1][1] - s[0][1]) / dt if dt > 0 else 0.0

    def eta(self) -> float:
        sp = self.speed()
        if sp <= 0 or self.item.total_size <= 0:
            return -1
        return (self.item.total_size - self.item.downloaded) / sp

    def sample(self):
        self._samples.append((time.time(), self.item.downloaded))

    # ---- iç işleyiş ----
    def _run(self):
        it = self.item
        try:
            if it.total_size < 0 or not it.segments:
                self._prepare()
            os.makedirs(it.save_dir, exist_ok=True)

            # geçici dosyayı hazırla
            if not os.path.exists(it.temp_path):
                if it.downloaded > 0:          # dosya silinmiş, baştan başla
                    for s in it.segments:
                        s.downloaded = 0
                with open(it.temp_path, "wb") as f:
                    if it.total_size > 0 and it.resumable:
                        _make_sparse(f)
                        f.truncate(it.total_size)

            if not it.resumable:
                # devam desteği yok: tek parça, baştan
                it.segments = [Segment(0, it.total_size - 1 if it.total_size > 0 else -1)]
                with open(it.temp_path, "wb"):
                    pass

            self._samples.clear()
            self.sample()
            pending = [s for s in it.segments if not s.done]
            for seg in pending:
                self._spawn(seg)
            # bağlantı sayısı kadar iş parçacığı olsun diye boşta olanları böl
            while (it.resumable and len(self._live()) < it.connections
                   and self._split_largest()):
                pass

            while True:
                self.sample()
                live = self._live()
                if not live:
                    break
                self._watchdog()
                time.sleep(0.25)

            if self._stop.is_set():
                it.status = PAUSED
            elif not all(s.done for s in it.segments):
                it.status = ERROR
                it.error = self._error or "İndirme eksik kaldı"
            else:
                self._finalize()
        except Exception as e:  # noqa: BLE001
            it.status = ERROR
            it.error = str(e)
        finally:
            self.active_connections = 0
            if self.on_finish:
                try:
                    self.on_finish(it)
                except Exception:  # noqa: BLE001
                    pass

    def _prepare(self):
        it = self.item
        pr = probe(it.url, it.headers)
        it.url = pr.final_url
        it.total_size = pr.size
        it.resumable = pr.resumable and pr.size > 0
        if not it.filename:
            it.filename = pr.filename
        if not it.resumable:
            it.segments = [Segment(0, pr.size - 1 if pr.size > 0 else -1)]
            return
        it.segments = split_segments(pr.size, it.connections)

    def _live(self):
        self._threads = [t for t in self._threads if t.is_alive()]
        self.active_connections = len(self._threads)
        return self._threads

    def _spawn(self, seg: Segment):
        t = threading.Thread(target=self._worker, args=(seg,), daemon=True)
        self._threads.append(t)
        t.start()

    def _split_largest(self) -> bool:
        """Kalan en büyük parçayı ikiye böler, yeni yarı için bağlantı açar."""
        if self._stop.is_set() or not self.item.resumable:
            return False
        with self._lock:
            cands = [s for s in self.item.segments if s.end >= 0 and not s.done]
            if not cands:
                return False
            big = max(cands, key=lambda s: s.remaining)
            if big.remaining < MIN_SPLIT * 2:
                return False
            mid = big.pos + big.remaining // 2
            new = Segment(mid, big.end)
            big.end = mid - 1
            self.item.segments.append(new)
        self._spawn(new)
        return True

    def _worker(self, seg: Segment):
        it = self.item
        retries = 0
        sess = requests.Session()          # bağlantıyı açık tut (keep-alive)
        adapter = requests.adapters.HTTPAdapter(pool_connections=1, pool_maxsize=1, max_retries=0)
        sess.mount("http://", adapter)
        sess.mount("https://", adapter)
        try:
            while not self._stop.is_set() and not seg.done:
                h = build_headers(it.headers)
                if it.resumable:
                    end = seg.end
                    if it.max_request > 0:
                        # Bazı sunucular (ör. YouTube) büyük aralık isteklerini
                        # yavaşlatır; isteği küçük parçalara böl.
                        end = min(end, seg.pos + it.max_request - 1)
                    h["Range"] = f"bytes={seg.pos}-{end}"
                self._stalled.discard(id(seg))
                try:
                    with sess.get(it.url, headers=h, stream=True,
                                  timeout=(CONNECT_TIMEOUT, READ_TIMEOUT)) as r:
                        if it.resumable and r.status_code != 206:
                            r.raise_for_status()
                            raise IOError(f"Sunucu parça isteğini reddetti ({r.status_code})")
                        r.raise_for_status()
                        t0 = time.time()
                        key = id(seg)
                        self._resp[key] = [r, t0]
                        got = 0
                        checked = False
                        with open(it.temp_path, "r+b", buffering=0) as f:
                            f.seek(seg.pos)
                            for chunk in r.iter_content(CHUNK):
                                if self._stop.is_set():
                                    return
                                if not chunk:
                                    continue
                                with self._lock:
                                    rem = seg.remaining
                                    if rem == 0:
                                        break
                                    if rem > 0 and len(chunk) > rem:
                                        chunk = chunk[:rem]
                                    pos = seg.pos
                                    seg.downloaded += len(chunk)
                                if f.tell() != pos:
                                    f.seek(pos)
                                f.write(chunk)
                                got += len(chunk)
                                self._resp[key][1] = time.time()
                                retries = 0
                                el = time.time() - t0
                                if not checked and el > SLOW_CHECK_AFTER:
                                    checked = True
                                    self._check_slow(got / el)
                        if seg.end < 0:           # boyutu bilinmeyen akış bitti
                            seg.end = seg.pos - 1
                            it.total_size = seg.pos
                            return
                except _SlowConnection:
                    continue                       # hemen yeni bağlantı aç
                except Exception as e:  # noqa: BLE001
                    if id(seg) in self._stalled:   # bekçi kesti: hemen yeniden bağlan
                        self._stalled.discard(id(seg))
                        log.info("Takılan bağlantı yenilendi (%s)", urlparse(it.url).hostname)
                        continue
                    if self._stop.is_set():
                        return
                    retries += 1
                    code = getattr(getattr(e, "response", None), "status_code", None)
                    if code in (401, 403, 404, 410):
                        retries += 4               # adres geçersiz: çabuk vazgeç
                    log.info("Bağlantı hatası (%s, deneme %d): %s",
                             urlparse(it.url).hostname, retries, e)
                    if retries > MAX_RETRIES:
                        self._error = f"{type(e).__name__}: {e}"
                        return
                    if not it.resumable:
                        seg.downloaded = 0     # devam desteği yoksa baştan
                    # zaman aşımı / kopma: ilk iki denemede hemen, sonra kısa bekle
                    if retries > 2:
                        if self._stop.wait(min(retries - 1, 8)):
                            return
                finally:
                    self._resp.pop(id(seg), None)
        finally:
            sess.close()
        # bu parça bitti: başka bir parçanın yükünü paylaş
        if seg.done and not self._stop.is_set():
            self._split_largest()

    def _watchdog(self):
        """Veri akışı duran bağlantıları kapatır (işçi hemen yeniden bağlanır)."""
        now = time.time()
        entries = list(self._resp.items())
        for key, (r, last) in entries:
            idle = now - last
            if idle < STALL_SECS:
                continue
            others_flowing = any(now - l2 < 1.5 for k2, (_, l2) in entries if k2 != key)
            if others_flowing or idle > STALL_SECS * 1.5:
                self._stalled.add(key)
                self._resp.pop(key, None)
                _kill_response(r)

    def _check_slow(self, my_speed: float):
        """Bu bağlantı ortalamanın çok altındaysa yeniden bağlan."""
        n = max(1, self.active_connections)
        if n < 2:
            return
        samples = list(self._samples)          # başka iş parçacığı değiştirebilir
        recent = [x for x in samples if time.time() - x[0] <= 4]
        if len(recent) < 2 or recent[-1][0] <= recent[0][0]:
            return
        job_speed = (recent[-1][1] - recent[0][1]) / (recent[-1][0] - recent[0][0])
        per_conn = job_speed / n
        if per_conn > 0 and my_speed < per_conn * 0.25 and my_speed < 256 * 1024:
            raise _SlowConnection()

    def _finalize(self):
        it = self.item
        temp = it.temp_path
        final = it.path
        if os.path.exists(final):
            final = unique_path(final)
            it.filename = os.path.basename(final)
        os.replace(temp, final)
        if it.total_size < 0:
            it.total_size = os.path.getsize(final)
        it.status = COMPLETED
        it.finished = time.time()
