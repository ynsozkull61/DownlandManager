const DEFAULTS = {
  enabled: true,
  showButton: true,
  captureAll: false,
  port: 9614,
  exts: "zip rar 7z tar gz bz2 xz iso exe msi msix apk dmg deb rpm " +
        "mp4 mkv avi mov wmv flv webm m4v mpg mpeg 3gp " +
        "mp3 wav flac aac ogg wma m4a opus pdf doc docx xls xlsx ppt pptx epub",
};

const $ = (id) => document.getElementById(id);
let tab = null;

function human(n) {
  if (!n || n < 0) return "";
  const u = ["B", "KB", "MB", "GB"];
  let i = 0;
  while (n >= 1024 && i < u.length - 1) { n /= 1024; i++; }
  return `${n.toFixed(i ? 1 : 0)} ${u[i]}`;
}

async function checkApp(port) {
  const st = $("status");
  try {
    const r = await fetch(`http://127.0.0.1:${port}/ping`, { headers: { "X-HizliIndir": "1" } });
    const j = await r.json();
    st.textContent = `Uygulama çalışıyor (v${j.version})`;
    st.className = "status on";
    return true;
  } catch (e) {
    st.textContent = "Uygulama kapalı — önce HızlıIndir'i açın";
    st.className = "status off";
    return false;
  }
}

function send(extra) {
  $("result").innerHTML = "<small>Gönderiliyor…</small>";
  chrome.runtime.sendMessage(Object.assign({
    type: "hizli-media",
    tabId: tab.id,
    pageUrl: tab.url,
    title: tab.title,
  }, extra), (res) => {
    $("result").innerHTML = res && res.ok
      ? "<small>✔ HızlıIndir'e gönderildi</small>"
      : `<small style="color:#a8322a">✖ ${(res && res.error) || "Gönderilemedi"}</small>`;
    if (res && res.ok) setTimeout(() => window.close(), 700);
  });
}

async function loadStreams() {
  const key = `tab_${tab.id}`;
  const list = (await chrome.storage.session.get(key))[key] || [];
  const ul = $("streams");
  if (!list.length) return;
  ul.innerHTML = "";
  for (const s of list) {
    const li = document.createElement("li");
    const k = document.createElement("span");
    k.className = "k";
    k.textContent = s.type;
    const u = document.createElement("span");
    u.className = "u";
    u.title = s.url;
    u.textContent = `${s.url.split("?")[0].split("/").pop() || s.url} ${human(s.size)}`;
    const b = document.createElement("button");
    b.textContent = "İndir";
    b.onclick = () => send({ stream: s });
    li.append(k, u, b);
    ul.appendChild(li);
  }
}

(async () => {
  const s = await chrome.storage.local.get(DEFAULTS);
  for (const k of ["enabled", "showButton", "captureAll"]) $(k).checked = s[k];
  $("exts").value = s.exts;
  $("port").value = s.port;
  [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  const alive = await checkApp(s.port);
  $("grab").disabled = !alive || !tab || !/^https?:/.test(tab.url || "");
  if (tab) loadStreams();
})();

$("grab").addEventListener("click", () => send({}));

$("save").addEventListener("click", async () => {
  const port = parseInt($("port").value, 10) || 9614;
  await chrome.storage.local.set({
    enabled: $("enabled").checked,
    showButton: $("showButton").checked,
    captureAll: $("captureAll").checked,
    exts: $("exts").value.trim(),
    port,
  });
  $("saved").textContent = " Kaydedildi";
  setTimeout(() => ($("saved").textContent = ""), 1500);
  checkApp(port);
});
