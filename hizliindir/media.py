"""
Video / ses indirme (yt-dlp tabanlı).

- YouTube, Vimeo, X, Instagram, TikTok, Dailymotion, Twitch, SoundCloud ve
  yt-dlp'nin desteklediği yüzlerce site için sayfa adresinden indirme.
- Sayfalarda yakalanan HLS (.m3u8) ve DASH (.mpd) akışlarını indirip tek
  dosyada birleştirme.
- Görüntü ve ses ayrı geldiğinde ffmpeg ile MP4'te birleştirme; istenirse
  sadece sesi MP3 olarak çıkarma.
"""
from __future__ import annotations

import glob
import os
import shutil
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Optional
from urllib.parse import urlparse

import subprocess
import sys

from .engine import (DownloadItem, DownloadJob, Segment, DOWNLOADING, PAUSED,
                     COMPLETED, ERROR, safe_filename, unique_path, split_segments)
from urllib.parse import parse_qs

import logging

log = logging.getLogger("hizliindir.media")

FAST_PROTOCOLS = ("http", "https")
REQUEST_CHUNK = 8 * 1024 * 1024      # YouTube kısıtlamasına takılmamak için

VIDEO_SITES = (
    "youtube.com", "youtu.be", "vimeo.com", "dailymotion.com", "twitter.com", "x.com",
    "instagram.com", "tiktok.com", "facebook.com", "fb.watch", "twitch.tv",
    "soundcloud.com", "reddit.com", "bilibili.com", "ok.ru", "vk.com", "rumble.com",
    "streamable.com", "bandcamp.com", "mixcloud.com", "dai.ly", "izlesene.com",
    "puhutv.com", "trtizle.com", "ted.com", "kick.com",
)
STREAM_EXTS = (".m3u8", ".mpd")


def is_video_site(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return any(host == d or host.endswith("." + d) for d in VIDEO_SITES)


def is_stream_url(url: str) -> bool:
    return urlparse(url).path.lower().endswith(STREAM_EXTS)


def available() -> tuple[bool, str]:
    try:
        import yt_dlp  # noqa: F401
        return True, ""
    except ImportError:
        return False, ("Video indirme bileşeni (yt-dlp) kurulu değil. "
                       "Kur.bat dosyasını yeniden çalıştırın.")


# ------------------------------------------------------------- araç yolları
def ffmpeg_path() -> Optional[str]:
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:  # noqa: BLE001
        return shutil.which("ffmpeg")


def js_runtimes() -> Optional[dict]:
    """YouTube imza çözümü için JavaScript çalışma ortamı (deno veya node)."""
    if getattr(sys, "frozen", False):          # EXE sürümü: deno.exe yanında gelir
        p = os.path.join(os.path.dirname(sys.executable), "deno.exe")
        if os.path.exists(p):
            return {"deno": {"path": p}}
    try:
        import deno
        p = deno.find_deno_bin()
        if p and os.path.exists(p):
            return {"deno": {"path": p}}
    except Exception:  # noqa: BLE001
        pass
    if shutil.which("deno"):
        return {"deno": {}}
    if shutil.which("node"):
        return {"node": {}}
    return None


def _clean_headers(url: str, headers: dict | None) -> dict:
    h = {k: v for k, v in (headers or {}).items() if v}
    # YouTube'da tarayıcı çerezleri farklı bir istemciye geçmesine ve
    # biçimlerin azalmasına yol açabiliyor; orada çerez gönderme.
    host = (urlparse(url).hostname or "").lower()
    if "youtube.com" in host or "youtu.be" in host:
        h.pop("Cookie", None)
    return h


def base_opts(url: str, headers: dict | None) -> dict:
    o = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "noprogress": True,
        "http_headers": _clean_headers(url, headers),
        "socket_timeout": 30,
        "retries": 10,
        "fragment_retries": 10,
    }
    ff = ffmpeg_path()
    if ff:
        o["ffmpeg_location"] = ff
    js = js_runtimes()
    if js:
        o["js_runtimes"] = js
    return o


# ------------------------------------------------------------- bilgi alma
@dataclass
class Quality:
    label: str
    selector: str
    size: int = -1
    audio_only: bool = False


@dataclass
class MediaInfo:
    url: str
    title: str
    duration: float
    extractor: str
    qualities: list = field(default_factory=list)
    raw: dict = field(default_factory=dict, repr=False)   # yt-dlp bilgisi (adresler dahil)
    fetched: float = 0.0


def _fsize(f: dict) -> int:
    return int(f.get("filesize") or f.get("filesize_approx") or 0)


def analyze(url: str, headers: dict | None = None) -> MediaInfo:
    import yt_dlp
    opts = base_opts(url, headers)
    opts["skip_download"] = True
    with yt_dlp.YoutubeDL(opts) as y:
        info = y.extract_info(url, download=False)
    if info.get("_type") == "playlist" and info.get("entries"):
        info = next(e for e in info["entries"] if e)

    formats = info.get("formats") or [info]
    videos = [f for f in formats if f.get("vcodec") not in (None, "none") and f.get("height")]
    audios = [f for f in formats if f.get("vcodec") == "none" and f.get("acodec") not in (None, "none")]
    best_audio = max((_fsize(a) for a in audios), default=0)

    q: list[Quality] = []
    for h in sorted({f["height"] for f in videos}, reverse=True):
        at_h = [f for f in videos if f["height"] == h]
        best = max(at_h, key=lambda f: (f.get("ext") == "mp4", f.get("tbr") or 0))
        size = _fsize(best)
        if size and best.get("acodec") in (None, "none"):
            size += best_audio
        fps = best.get("fps")
        label = f"{h}p" + (f"{int(fps)}" if fps and fps > 30 else "")
        # önce doğrudan HTTP akışları (çok bağlantıyla hızlı iner), sonra diğerleri
        H = "[protocol^=http]"
        sel = (f"bv*[height<={h}][ext=mp4]{H}+ba[ext=m4a]{H}/bv*[height<={h}]{H}+ba{H}/"
               f"bv*[height<={h}][ext=mp4]+ba[ext=m4a]/bv*[height<={h}]+ba/"
               f"b[height<={h}]/bv*+ba/b")
        q.append(Quality(label, sel, size or -1))
    if not q and any(f.get("vcodec") not in ("none",) for f in formats):
        q.append(Quality("En iyi kalite", "bv*+ba/b", _fsize(info) or -1))
    if audios or q:
        q.append(Quality("Sadece ses (MP3)", "ba[ext=m4a][protocol^=http]/ba[protocol^=http]/ba[ext=m4a]/ba/b",
                         best_audio or -1, audio_only=True))
    return MediaInfo(
        url=info.get("webpage_url") or url,
        title=info.get("title") or "video",
        duration=info.get("duration") or 0,
        extractor=info.get("extractor_key") or info.get("extractor") or "",
        qualities=q,
        raw=info,
        fetched=time.time(),
    )


def select_formats(info: dict, selector: str) -> list:
    """Analizde alınan bilgiden seçilen kalitenin akışlarını ağa çıkmadan seçer."""
    import yt_dlp
    formats = info.get("formats") or []
    if not formats:
        return []
    with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True}) as y:
        chosen = y._select_formats(formats, y.build_format_selector(selector))
    if not chosen:
        return []
    return chosen[0].get("requested_formats") or [chosen[0]]


def fast_formats_ok(fmts: list) -> bool:
    """Hepsi doğrudan HTTP akışı ve adresleri en az 10 dk daha geçerli mi?"""
    if not fmts:
        return False
    now = time.time()
    for f in fmts:
        if f.get("protocol") not in FAST_PROTOCOLS or not f.get("url"):
            return False
        exp = parse_qs(urlparse(f["url"]).query).get("expire")
        if exp and exp[0].isdigit() and int(exp[0]) < now + 600:
            return False
    return True


def _known_size(f: dict) -> int:
    size = f.get("filesize")
    if not size:
        clen = parse_qs(urlparse(f.get("url", "")).query).get("clen")
        if clen and clen[0].isdigit():
            size = int(clen[0])
    return int(size or -1)


# ------------------------------------------------------------- indirme işi
class _Cancelled(Exception):
    pass


class MediaJob:
    """DownloadJob ile aynı arayüze sahip yt-dlp indirme işi."""

    def __init__(self, item: DownloadItem,
                 on_finish: Optional[Callable[[DownloadItem], None]] = None):
        self.item = item
        self.on_finish = on_finish
        self._stop = threading.Event()
        self._main: Optional[threading.Thread] = None
        self._files: dict[str, tuple[int, int]] = {}
        self._speed = 0.0
        self._eta = -1.0
        self._last_hook = 0.0
        self._subs: list[DownloadJob] = []
        self.active_connections = 0

    # ---- arayüz ----
    def start(self):
        if self._main and self._main.is_alive():
            return
        self._stop.clear()
        self.item.status = DOWNLOADING
        self.item.error = ""
        self.item.detail = "Hazırlanıyor…"
        self._main = threading.Thread(target=self._run, daemon=True)
        self._main.start()

    def pause(self):
        self._stop.set()

    def is_alive(self) -> bool:
        return bool(self._main and self._main.is_alive())

    def speed(self) -> float:
        if self._subs:
            return sum(j.speed() for j in self._subs if j.is_alive())
        return self._speed if time.time() - self._last_hook < 3 else 0.0

    def eta(self) -> float:
        sp = self.speed()
        if self._subs:
            if sp <= 0 or self.item.total_size <= 0:
                return -1
            return (self.item.total_size - self.item.downloaded) / sp
        return self._eta if sp else -1

    def sample(self):
        for j in self._subs:
            if j.is_alive():
                j.sample()

    # ---- iç işleyiş ----
    def _stem(self) -> str:
        return os.path.join(self.item.save_dir, os.path.splitext(self.item.filename)[0])

    def _hook(self, d: dict):
        if self._stop.is_set():
            raise _Cancelled()
        it = self.item
        st = d.get("status")
        fn = d.get("filename") or d.get("tmpfilename") or "?"
        if st in ("downloading", "finished"):
            done = int(d.get("downloaded_bytes") or 0)
            total = int(d.get("total_bytes") or d.get("total_bytes_estimate") or 0)
            if st == "finished":
                total = total or done
            self._files[fn] = (done, max(total, done))
            dl = sum(a for a, _ in self._files.values())
            tot = sum(b for _, b in self._files.values())
            if len(self._files) == 1 and it.total_size > tot and it.total_size > 0:
                tot = it.total_size          # analizdeki toplam tahmini (görüntü+ses)
            it.total_size = max(tot, dl)
            if not it.segments:
                it.segments = [Segment(0, -1)]
            seg = it.segments[0]
            seg.end = it.total_size - 1
            seg.downloaded = dl
            self._speed = float(d.get("speed") or 0)
            self._eta = float(d.get("eta") or -1)
            self._last_hook = time.time()
            info = d.get("info_dict") or {}
            kind = "Ses" if info.get("vcodec") == "none" else "Görüntü"
            frag = ""
            if d.get("fragment_count"):
                frag = f" — parça {d.get('fragment_index', 0)}/{d['fragment_count']}"
            it.detail = f"{kind} indiriliyor{frag}"
            self.active_connections = int(it.connections) if d.get("fragment_count") else 1

    def _pp_hook(self, d: dict):
        if d.get("status") == "started":
            name = d.get("postprocessor", "")
            if "Merger" in name:
                self.item.detail = "Görüntü ve ses birleştiriliyor…"
            elif "ExtractAudio" in name:
                self.item.detail = "MP3'e dönüştürülüyor…"
            else:
                self.item.detail = "İşleniyor…"
            self._speed = 0

    def _run(self):
        it = self.item
        try:
            os.makedirs(it.save_dir, exist_ok=True)
            # 1) Akış adreslerini öğren. Doğrudan HTTP akışlarıysa (YouTube vb.)
            #    kendi çok bağlantılı motorumuzla indir: çok daha hızlı.
            if not self._stop.is_set():
                fmts = getattr(it, "_prefetch", None) or []
                it._prefetch = None
                if not fast_formats_ok(fmts):
                    fmts = self._resolve_formats()
                log.info("Video: %s | biçimler: %s | ffmpeg: %s", it.url,
                         [(f.get("format_id"), f.get("protocol")) for f in fmts] or "parçalı akış",
                         bool(ffmpeg_path()))
                if fmts and ffmpeg_path():
                    if self._run_fast(fmts):
                        return
                    if self._stop.is_set():
                        it.status = PAUSED
                        it.detail = ""
                        return
                    it.detail = "Hızlı indirme olmadı, standart yönteme geçiliyor…"
                    log.warning("Hızlı yol başarısız, yt-dlp yoluna geçiliyor: %s", it.url)
            self._run_ytdlp()
        except Exception as e:  # noqa: BLE001
            if self._stop.is_set():
                it.status = PAUSED
                it.detail = ""
            else:
                log.exception("Video indirme hatası: %s", it.url)
                it.status = ERROR
                it.error = str(e).replace("ERROR: ", "")[:300]
                it.detail = ""
        finally:
            self._speed = 0
            self.active_connections = 0
            self._subs = []
            if self.on_finish:
                try:
                    self.on_finish(it)
                except Exception:  # noqa: BLE001
                    pass

    # ---------------------------------------------------- hızlı yol
    def _resolve_formats(self) -> list:
        import yt_dlp
        it = self.item
        it.detail = "Video adresleri alınıyor…"
        opts = base_opts(it.url, it.headers)
        opts["format"] = it.media_format or "bv*+ba/b"
        with yt_dlp.YoutubeDL(opts) as y:
            info = y.extract_info(it.url, download=False)
        if info.get("_type") == "playlist" and info.get("entries"):
            info = next(e for e in info["entries"] if e)
        fmts = info.get("requested_formats") or [info]
        for f in fmts:
            if f.get("protocol") not in FAST_PROTOCOLS or not f.get("url"):
                return []          # parçalı akış (HLS/DASH): yt-dlp indirsin
        return fmts

    def _wait_available(self, fmts: list) -> bool:
        """YouTube yeni adresleri 'available_at' zamanından önce 403 ile reddeder."""
        until = max((float(f.get("available_at") or 0) for f in fmts), default=0) + 0.3
        while time.time() < until:
            if self._stop.is_set():
                return False
            self.item.detail = f"Site hazırlanıyor… {until - time.time():.0f} sn"
            time.sleep(0.2)
        return True

    def _run_fast(self, fmts: list) -> bool:
        it = self.item
        stem = os.path.splitext(it.filename)[0]
        old = {}
        for p in it.parts:
            try:
                old[p["format_id"]] = DownloadItem.from_dict(dict(p["item"]))
            except Exception:  # noqa: BLE001
                pass
        subs: list[tuple[str, DownloadItem]] = []
        conns = max(1, int(it.connections))
        for f in fmts:
            fid = str(f.get("format_id") or len(subs))
            is_audio = f.get("vcodec") == "none"
            sub = old.get(fid) or DownloadItem(
                url=f["url"],
                filename=f"{stem}.{it.id[:6]}.f{safe_filename(fid)}.{f.get('ext') or 'bin'}",
                save_dir=it.save_dir)
            sub.url = f["url"]                           # adresler zamanla geçersizleşir
            sub.headers = {k: v for k, v in (f.get("http_headers") or {}).items() if v}
            sub.max_request = REQUEST_CHUNK
            # ses dosyası küçüktür; bağlantıların çoğu görüntüye
            sub.connections = max(2, conns // 4) if (is_audio and len(fmts) > 1) else conns
            sub.detail = "Ses" if is_audio else "Görüntü"
            size = _known_size(f)
            if size > 0 and not sub.segments:
                # boyut belli: ön istek (probe) atlanır, indirme hemen başlar
                sub.total_size = size
                sub.resumable = True
                sub.segments = split_segments(size, sub.connections)
            if sub.status != COMPLETED or not os.path.exists(sub.path):
                if sub.status == COMPLETED:              # dosya silinmiş
                    sub.total_size, sub.segments = -1, []
                sub.status = PAUSED
            subs.append((fid, sub))

        def snapshot():
            it.parts = [{"format_id": fid, "item": s.to_dict()} for fid, s in subs]
            segs, off = [], 0
            for _, s in subs:
                size = s.total_size if s.total_size > 0 else 0
                for g in s.segments:
                    segs.append(Segment(off + g.start, off + g.end if g.end >= 0 else -1,
                                        g.downloaded))
                off += size
            if off > 0:
                it.total_size = off
            it.segments = segs
            self.active_connections = sum(j.active_connections for j in self._subs if j.is_alive())

        for attempt in range(4):
            if not self._wait_available(fmts):
                return False
            self._subs = []
            for _, s in subs:
                if s.status != COMPLETED:
                    j = DownloadJob(s)
                    self._subs.append(j)
                    j.start()
            while any(j.is_alive() for j in self._subs):
                if self._stop.is_set():
                    for j in self._subs:
                        j.pause()
                active = [s.detail for _, s in subs if s.status == DOWNLOADING]
                if active:
                    it.detail = " + ".join(active) + " indiriliyor"
                snapshot()
                time.sleep(0.25)
            snapshot()
            if self._stop.is_set():
                return False
            failed = [(fid, s) for fid, s in subs if s.status != COMPLETED]
            if not failed:
                break
            for fid, s in failed:
                log.warning("Video parçası başarısız (%s, deneme %d): %s", fid, attempt + 1, s.error)
            if attempt == 3:
                # hızlı yol olmadı: yt-dlp ile denensin
                for _, s in failed:
                    try:
                        os.remove(s.temp_path)
                    except OSError:
                        pass
                it.parts = []
                return False
            # Video adreslerinin süresi dolmuş olabilir: yenile, ilerleme korunur
            it.detail = "Bağlantı yenileniyor…"
            time.sleep(1 + attempt * 2)
            try:
                fmts = self._resolve_formats() or fmts
                fresh = {str(f.get("format_id")): f for f in fmts}
            except Exception as e:  # noqa: BLE001
                log.warning("Adres yenilenemedi: %s", e)
                fresh = {}
            for fid, s in failed:
                f = fresh.get(fid)
                if f:
                    s.url = f["url"]
                    s.headers = {k: v for k, v in (f.get("http_headers") or {}).items() if v}
                s.status = PAUSED
                s.error = ""

        # birleştir / dönüştür
        self._speed = 0
        files = [s.path for _, s in subs]
        out = unique_path(os.path.join(it.save_dir, stem + (".mp3" if it.audio_only else ".mp4")))
        it.detail = "MP3'e dönüştürülüyor…" if it.audio_only else (
            "Görüntü ve ses birleştiriliyor…" if len(files) > 1 else "Dosya hazırlanıyor…")
        if not self._ffmpeg(files, out):
            alt = os.path.splitext(out)[0] + ".mkv"
            if it.audio_only or not self._ffmpeg(files, alt):
                raise RuntimeError("ffmpeg birleştirme başarısız oldu")
            out = alt
        for p in files:
            try:
                os.remove(p)
            except OSError:
                pass
        it.parts = []
        it.filename = os.path.basename(out)
        it.total_size = os.path.getsize(out)
        it.segments = [Segment(0, it.total_size - 1, it.total_size)]
        it.status = COMPLETED
        it.detail = ""
        it.finished = time.time()
        return True

    def _ffmpeg(self, files: list[str], out: str) -> bool:
        ff = ffmpeg_path()
        cmd = [ff, "-y", "-loglevel", "error"]
        for f in files:
            cmd += ["-i", f]
        if self.item.audio_only:
            cmd += ["-vn", "-c:a", "libmp3lame", "-b:a", "192k", out]
        else:
            if len(files) > 1:
                cmd += ["-map", "0:v:0", "-map", "1:a:0"]
            cmd += ["-c", "copy"]
            if out.endswith(".mp4"):
                cmd += ["-movflags", "+faststart"]
            cmd += [out]
        flags = 0x08000000 if sys.platform == "win32" else 0   # CREATE_NO_WINDOW
        r = subprocess.run(cmd, capture_output=True, creationflags=flags)
        if r.returncode != 0 and os.path.exists(out):
            try:
                os.remove(out)
            except OSError:
                pass
        return r.returncode == 0 and os.path.exists(out)

    # ---------------------------------------------------- yt-dlp yolu
    def _run_ytdlp(self):
        import yt_dlp
        it = self.item
        it.segments = []
        self._files = {}
        opts = base_opts(it.url, it.headers)
        opts.update({
            "format": it.media_format or "bv*+ba/b",
            "outtmpl": self._stem() + f".{it.id[:6]}.%(ext)s",
            "continuedl": True,
            "progress_hooks": [self._hook],
            "postprocessor_hooks": [self._pp_hook],
            "concurrent_fragment_downloads": max(4, min(int(it.connections), 16)),
            "http_chunk_size": 10 * 1024 * 1024,
            "overwrites": False,
        })
        if it.audio_only:
            opts["postprocessors"] = [{"key": "FFmpegExtractAudio",
                                       "preferredcodec": "mp3",
                                       "preferredquality": "192"}]
        else:
            opts["merge_output_format"] = "mp4"
        with yt_dlp.YoutubeDL(opts) as y:
            info = y.extract_info(it.url, download=True)
        final = ""
        for rd in (info or {}).get("requested_downloads") or []:
            final = rd.get("filepath") or final
        if final and os.path.exists(final):
            ext = os.path.splitext(final)[1]
            target = unique_path(self._stem() + ext)
            os.replace(final, target)
            final = target
            it.filename = os.path.basename(final)
            it.total_size = os.path.getsize(final)
            it.segments = [Segment(0, it.total_size - 1, it.total_size)]
        it.status = COMPLETED
        it.detail = ""
        it.finished = time.time()


def leftover_files(item: DownloadItem) -> list[str]:
    stem = os.path.join(item.save_dir, os.path.splitext(item.filename)[0])
    pats = [glob.escape(f"{stem}.{item.id[:6]}") + ".*",          # bu indirmeye ait
            glob.escape(stem) + ".f*.*part*", glob.escape(stem) + ".f*.ytdl"]  # eski sürüm
    out = []
    for p in pats:
        out.extend(glob.glob(p))
    return sorted(set(out))


def media_filename(title: str, audio_only: bool, save_dir: str) -> str:
    name = safe_filename(title)[:150] + (".mp3" if audio_only else ".mp4")
    return os.path.basename(unique_path(os.path.join(save_dir, name)))
