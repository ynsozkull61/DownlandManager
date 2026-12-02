// HızlıIndir — videoların üzerinde "Bu videoyu indir" butonu gösterir.
(() => {
  if (window.__hizliIndirLoaded) return;
  window.__hizliIndirLoaded = true;

  const MIN_W = 200, MIN_H = 110;
  let enabled = true;
  let dismissedFor = new WeakSet();
  let current = null;       // butonun bağlı olduğu <video>
  let hoverVideo = null;

  // ---- buton (sayfa stillerinden etkilenmesin diye shadow DOM içinde)
  const host = document.createElement("div");
  host.style.cssText = "all:initial;position:fixed;z-index:2147483647;top:0;left:0;display:none;";
  const root = host.attachShadow({ mode: "closed" });
  root.innerHTML = `
    <style>
      .wrap{display:flex;align-items:stretch;font:600 13px/1 "Segoe UI",system-ui,sans-serif;
        border-radius:7px;overflow:hidden;box-shadow:0 2px 10px rgba(0,0,0,.35);
        opacity:.93;transition:opacity .15s, transform .15s;user-select:none}
      .wrap:hover{opacity:1;transform:translateY(-1px)}
      .btn{display:flex;align-items:center;gap:7px;padding:7px 11px;cursor:pointer;color:#fff;
        background:linear-gradient(#3aa0ff,#1257c9);border:0;font:inherit}
      .btn svg{width:16px;height:16px}
      .x{padding:0 8px;cursor:pointer;color:#fff;background:#0e47a6;border:0;font:inherit;font-size:14px}
      .x:hover{background:#0a3680}
      .msg{background:linear-gradient(#ff7a6b,#c0392b)}
    </style>
    <div class="wrap">
      <button class="btn" title="HızlıIndir ile indir">
        <svg viewBox="0 0 24 24" fill="#fff"><path d="M9 3h6v8h4l-7 7-7-7h4z"/><rect x="5" y="20" width="14" height="2" rx="1"/></svg>
        <span class="t">Bu videoyu indir</span>
      </button>
      <button class="x" title="Bu video için gizle">×</button>
    </div>`;
  const btn = root.querySelector(".btn");
  const label = root.querySelector(".t");
  const closeBtn = root.querySelector(".x");

  function attachHost() {
    const parent = document.fullscreenElement || document.documentElement;
    if (host.parentNode !== parent) parent.appendChild(host);
  }

  function visibleRect(v) {
    const r = v.getBoundingClientRect();
    if (r.width < MIN_W || r.height < MIN_H) return null;
    if (r.bottom < 0 || r.right < 0 || r.top > innerHeight || r.left > innerWidth) return null;
    const st = getComputedStyle(v);
    if (st.visibility === "hidden" || st.display === "none" || +st.opacity === 0) return null;
    return r;
  }

  function pickVideo() {
    if (hoverVideo && visibleRect(hoverVideo) && !dismissedFor.has(hoverVideo)) return hoverVideo;
    let best = null, bestArea = 0;
    for (const v of document.querySelectorAll("video")) {
      if (dismissedFor.has(v)) continue;
      const r = visibleRect(v);
      if (!r) continue;
      const hasMedia = v.currentSrc || v.src || v.querySelector("source") || v.readyState > 0;
      if (!hasMedia) continue;
      const area = r.width * r.height;
      if (area > bestArea) { best = v; bestArea = area; }
    }
    return best;
  }

  function place() {
    if (!enabled) { host.style.display = "none"; return; }
    const v = pickVideo();
    current = v;
    if (!v) { host.style.display = "none"; return; }
    attachHost();
    const r = v.getBoundingClientRect();
    host.style.display = "block";
    const w = host.offsetWidth || 170;
    const top = Math.max(4, r.top + 10);
    const left = Math.min(innerWidth - w - 6, r.right - w - 10);
    host.style.top = `${top}px`;
    host.style.left = `${Math.max(4, left)}px`;
  }

  let raf = 0;
  function schedule() {
    if (raf) return;
    raf = requestAnimationFrame(() => { raf = 0; place(); });
  }

  document.addEventListener("mouseover", (e) => {
    const t = e.target;
    if (t instanceof HTMLVideoElement) { hoverVideo = t; schedule(); return; }
    // oynatıcı kontrolleri videonun üstünde olabilir: imlecin altındaki videoyu bul
    for (const v of document.querySelectorAll("video")) {
      const r = v.getBoundingClientRect();
      if (e.clientX >= r.left && e.clientX <= r.right && e.clientY >= r.top && e.clientY <= r.bottom) {
        if (hoverVideo !== v) { hoverVideo = v; schedule(); }
        return;
      }
    }
  }, true);
  addEventListener("scroll", schedule, true);
  addEventListener("resize", schedule);
  document.addEventListener("fullscreenchange", schedule);
  document.addEventListener("play", schedule, true);
  document.addEventListener("loadedmetadata", schedule, true);
  setInterval(place, 1000);   // SPA sitelerde (YouTube vb.) değişiklikleri yakala

  function flash(text, isError) {
    label.textContent = text;
    btn.classList.toggle("msg", !!isError);
    setTimeout(() => { label.textContent = "Bu videoyu indir"; btn.classList.remove("msg"); schedule(); }, 2500);
  }

  btn.addEventListener("click", (e) => {
    e.preventDefault();
    e.stopPropagation();
    const v = current;
    const src = v && (v.currentSrc || v.src) || "";
    label.textContent = "Gönderiliyor…";
    chrome.runtime.sendMessage({
      type: "hizli-media",
      pageUrl: location.href,
      title: document.title,
      videoSrc: /^https?:/i.test(src) ? src : "",
    }, (res) => {
      if (chrome.runtime.lastError || !res) return flash("Eklenti hatası", true);
      if (res.ok) flash("HızlıIndir'e gönderildi");
      else flash(res.error || "Uygulama kapalı", true);
    });
  }, true);

  closeBtn.addEventListener("click", (e) => {
    e.preventDefault();
    e.stopPropagation();
    if (current) dismissedFor.add(current);
    host.style.display = "none";
  }, true);

  // ayarlar
  chrome.storage.local.get({ enabled: true, showButton: true }, (s) => {
    enabled = s.enabled && s.showButton;
    schedule();
  });
  chrome.storage.onChanged.addListener((ch) => {
    chrome.storage.local.get({ enabled: true, showButton: true }, (s) => {
      enabled = s.enabled && s.showButton;
      schedule();
    });
  });
})();
