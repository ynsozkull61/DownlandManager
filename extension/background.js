// HızlıIndir tarayıcı entegrasyonu (Manifest V3 service worker)

const DEFAULTS = {
  enabled: true,
  showButton: true,
  captureAll: false,
  port: 9614,
  exts: "zip rar 7z tar gz bz2 xz iso exe msi msix apk dmg deb rpm " +
        "mp4 mkv avi mov wmv flv webm m4v mpg mpeg 3gp " +
        "mp3 wav flac aac ogg wma m4a opus pdf doc docx xls xlsx ppt pptx epub",
};

async function settings() {
  return Object.assign({}, DEFAULTS, await chrome.storage.local.get(DEFAULTS));
}

const HEADERS = { "X-HizliIndir": "1", "Content-Type": "application/json" };

async function appAlive(port) {
  try {
    const ctrl = new AbortController();
    const t = setTimeout(() => ctrl.abort(), 800);
    const r = await fetch(`http://127.0.0.1:${port}/ping`, { headers: HEADERS, signal: ctrl.signal });
    clearTimeout(t);
    return r.ok;
  } catch (e) {
    return false;
  }
}

async function cookieHeader(url) {
  try {
    const list = await chrome.cookies.getAll({ url });
    return list.map((c) => `${c.name}=${c.value}`).join("; ");
  } catch (e) {
    return "";
  }
}

async function post(port, path, body) {
  const r = await fetch(`http://127.0.0.1:${port}${path}`, {
    method: "POST",
    headers: HEADERS,
    body: JSON.stringify(body),
  });
  return r.ok;
}

async function sendToApp(port, { url, filename = "", referrer = "" }) {
  return post(port, "/download", {
    url, filename, referrer,
    cookies: await cookieHeader(url),
    userAgent: navigator.userAgent,
  });
}

async function sendMediaToApp(port, { pageUrl, title, streams }) {
  const ref = pageUrl || (streams[0] && streams[0].url) || "";
  return post(port, "/media", {
    pageUrl, title, streams,
    referrer: pageUrl,
    cookies: ref ? await cookieHeader(ref) : "",
    userAgent: navigator.userAgent,
  });
}

function extOf(name) {
  const clean = (name || "").split(/[?#]/)[0];
  const base = clean.split(/[\\/]/).pop();
  const i = base.lastIndexOf(".");
  return i > 0 ? base.slice(i + 1).toLowerCase() : "";
}

function baseName(path) {
  return (path || "").split(/[\\/]/).pop();
}

// =====================================================================
// 1) Tarayıcının başlattığı dosya indirmelerini yakala
// =====================================================================
function shouldCapture(s, item) {
  if (!s.enabled) return false;
  const url = item.finalUrl || item.url || "";
  if (!/^https?:/i.test(url)) return false;          // blob:, data:, file: hariç
  if (s.captureAll) return true;
  const list = s.exts.toLowerCase().split(/[\s,]+/).filter(Boolean);
  const ext = extOf(item.filename) || extOf(url);
  return list.includes(ext);
}

const handled = new Set();

async function capture(item, s) {
  if (handled.has(item.id)) return;
  handled.add(item.id);
  if (!(await appAlive(s.port))) return;           // uygulama kapalıysa tarayıcı indirsin
  try {
    await chrome.downloads.cancel(item.id);
    await chrome.downloads.erase({ id: item.id });
  } catch (e) { /* zaten bitmiş olabilir */ }
  await sendToApp(s.port, {
    url: item.finalUrl || item.url,
    filename: baseName(item.filename),
    referrer: item.referrer || "",
  });
}

chrome.downloads.onCreated.addListener(async (item) => {
  const s = await settings();
  if (shouldCapture(s, item)) capture(item, s);
});

chrome.downloads.onDeterminingFilename.addListener((item, suggest) => {
  suggest();   // tarayıcının dosya adı seçimini bozma
  if (handled.has(item.id)) return;
  settings().then((s) => { if (shouldCapture(s, item)) capture(item, s); });
});

// =====================================================================
// 2) Sayfalardaki video / ses akışlarını yakala (IDM'deki gibi)
// =====================================================================
const SKIP_HOSTS = /(^|\.)googlevideo\.com$|(^|\.)doubleclick\.net$|(^|\.)googlesyndication\.com$/i;
const SEGMENT_EXT = /\.(ts|m4s|m4f|aac|vtt|webvtt|srt|key|jpg|jpeg|png|gif|webp|js|css|json)$/i;

function classify(url, ct, size) {
  const path = (url.split(/[?#]/)[0] || "").toLowerCase();
  ct = (ct || "").toLowerCase();
  if (/mpegurl/.test(ct) || path.endsWith(".m3u8")) return "HLS";
  if (/dash\+xml/.test(ct) || path.endsWith(".mpd")) return "DASH";
  if (SEGMENT_EXT.test(path)) return null;
  if (/^video\//.test(ct) || /\.(mp4|webm|mkv|mov|flv|m4v|avi)$/.test(path)) {
    if (size >= 0 && size < 300 * 1024) return null;  // reklam / önizleme parçaları
    return "Video";
  }
  if (/^audio\//.test(ct) || /\.(mp3|m4a|ogg|opus|flac|wav)$/.test(path)) {
    if (size >= 0 && size < 100 * 1024) return null;
    return "Ses";
  }
  return null;
}

async function getStreams(tabId) {
  const key = `tab_${tabId}`;
  const r = await chrome.storage.session.get(key);
  return r[key] || [];
}

async function setStreams(tabId, list) {
  await chrome.storage.session.set({ [`tab_${tabId}`]: list });
  const n = list.length;
  try {
    await chrome.action.setBadgeText({ tabId, text: n ? String(n) : "" });
    await chrome.action.setBadgeBackgroundColor({ tabId, color: "#1257c9" });
  } catch (e) { /* sekme kapanmış olabilir */ }
}

chrome.webRequest.onHeadersReceived.addListener((d) => {
  if (d.tabId < 0) return;
  let host = "";
  try { host = new URL(d.url).hostname; } catch (e) { return; }
  if (SKIP_HOSTS.test(host)) return;
  const h = {};
  for (const x of d.responseHeaders || []) h[x.name.toLowerCase()] = x.value;
  let size = -1;
  const cr = h["content-range"];
  if (cr && /\/(\d+)/.test(cr)) size = parseInt(cr.match(/\/(\d+)/)[1], 10);
  else if (h["content-length"]) size = parseInt(h["content-length"], 10);
  const type = classify(d.url, h["content-type"], size);
  if (!type) return;
  (async () => {
    const list = await getStreams(d.tabId);
    const key = d.url.split("#")[0];
    if (list.some((x) => x.url === key)) return;
    list.push({ url: key, type, size, time: Date.now() });
    // HLS ana listeleri öne alınsın; en fazla 30 kayıt
    list.sort((a, b) => (a.type === "HLS" ? 0 : 1) - (b.type === "HLS" ? 0 : 1) || a.time - b.time);
    await setStreams(d.tabId, list.slice(0, 30));
  })();
}, { urls: ["<all_urls>"], types: ["media", "xmlhttprequest", "other", "object"] }, ["responseHeaders"]);

// Sayfa değişince listeyi temizle
chrome.webNavigation?.onCommitted?.addListener((d) => {
  if (d.frameId === 0) setStreams(d.tabId, []);
});
chrome.tabs.onRemoved.addListener((tabId) => chrome.storage.session.remove(`tab_${tabId}`));

// İçerik betiğinden / açılır pencereden gelen "videoyu indir" istekleri
chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  if (msg.type === "hizli-media") {
    (async () => {
      const s = await settings();
      if (!(await appAlive(s.port))) {
        reply({ ok: false, error: "HızlıIndir kapalı" });
        return;
      }
      const tabId = msg.tabId ?? sender.tab?.id;
      const streams = tabId != null ? await getStreams(tabId) : [];
      if (msg.videoSrc && !streams.some((x) => x.url === msg.videoSrc)) {
        streams.unshift({ url: msg.videoSrc, type: "Video", size: -1 });
      }
      const picked = msg.stream ? [msg.stream] : streams;
      const ok = await sendMediaToApp(s.port, {
        pageUrl: msg.stream ? "" : (msg.pageUrl || sender.url || ""),
        title: msg.title || sender.tab?.title || "",
        streams: picked,
      });
      reply({ ok });
    })();
    return true;   // yanıt asenkron
  }
});

// =====================================================================
// 3) Sağ tık menüsü
// =====================================================================
chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.create({
    id: "hizliindir-link",
    title: "HızlıIndir ile indir",
    contexts: ["link", "image", "video", "audio"],
  });
  chrome.contextMenus.create({
    id: "hizliindir-page",
    title: "Bu sayfadaki videoyu HızlıIndir ile indir",
    contexts: ["page", "video"],
  });
});

chrome.contextMenus.onClicked.addListener(async (info, tab) => {
  const s = await settings();
  const alive = await appAlive(s.port);
  if (info.menuItemId === "hizliindir-page") {
    if (!alive) return;
    const streams = tab ? await getStreams(tab.id) : [];
    await sendMediaToApp(s.port, { pageUrl: info.pageUrl, title: tab?.title || "", streams });
    return;
  }
  const url = info.linkUrl || info.srcUrl;
  if (!url) return;
  if (!alive) {
    chrome.downloads.download({ url });               // yedek: tarayıcı indirsin
    return;
  }
  // video sitesi bağlantısıysa video penceresine, değilse normal indirmeye
  await sendToApp(s.port, { url, referrer: info.pageUrl || "" });
});
