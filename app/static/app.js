"use strict";
const $ = (id) => document.getElementById(id);
let busy = false;
let sequence = 0;
let localSave = false;
let personalMode = false;
let personalPreferences = {auto_download:true,download_delay:5,filename_format:"artist_title"};
let accountId = null;
const record = $("record");
const statusText = $("status");

function setBusy(value) {
  busy = value;
  record.disabled = value;
  $("manualButton").disabled = value;
}
async function api(path, options = {}) {
  const headers = new Headers(options.headers || {});
  headers.set("X-MusicCatcher-App", "1");
  const response = await fetch(path, {cache: "no-store", ...options, headers});
  if (!response.ok) {
    if (response.status === 401 && path.startsWith("/api/") && !path.startsWith("/api/accounts/")) {
      location.replace("/account");
    }
    let message = "Request failed (" + response.status + ")";
    try { message = (await response.json()).detail || message; } catch (_) {}
    throw new Error(typeof message === "string" ? message : "Request failed");
  }
  return response.json();
}
const sleep = (ms) => new Promise(resolve => setTimeout(resolve, ms));
function detail(text, extraClass = "") {
  const p = document.createElement("p");
  p.className = "detail " + extraClass; p.textContent = text;
  return p;
}
function link(text, href, className = "download-button") {
  const a = document.createElement("a");
  a.className = className;
  a.textContent = text; a.href = href;
  if (href.startsWith("/api/library/")) a.download = "";
  else { a.target = "_blank"; a.rel = "noopener noreferrer"; }
  return a;
}
function formatSize(bytes) {
  return (bytes / 1048576).toFixed(1) + " MiB";
}
function fileDetail(file) {
  return [file.provider, file.delivery === "Telegram" ? "via Telegram" : "", file.bitrate ? Math.round(file.bitrate / 1000) + " kbps" : "MP3",
    file.sample_rate ? file.sample_rate / 1000 + " kHz" : "", formatSize(file.size),
    file.converted ? "Converted from source" : "Original MP3"].filter(Boolean).join(" · ");
}
function fileAvailable(file) {
  return file.available !== false && (!file.expires_at || file.expires_at*1000 > Date.now());
}
function expiryNotice(file) {
  if (!file.expires_at) return "";
  if (!fileAvailable(file)) return "Download link expired. Find the MP3 again if available.";
  return "File and download link expire after "+file.retention_hours+" hours. Available until "
    +new Date(file.expires_at*1000).toLocaleString()+". Save it to your device before then.";
}

// Browsers do not expose the local download path or a completion event for
// a normal attachment. Report the requested filename and browser destination.
const saveDialog = $("saveDialog");
let activeSave = null;
let displayedDownload = null;
let saveTimer = null;
let saveNoticeTimer = null;

function hideSaveNotice() {
  clearTimeout(saveNoticeTimer);
  saveNoticeTimer = null;
  $("saveNotice").hidden = true;
}
function clearSaveTimer() {
  if (saveTimer !== null) clearInterval(saveTimer);
  saveTimer = null;
}
function proposedName(file) {
  const format = personalMode ? personalPreferences.filename_format : "artist_title";
  const base = format === "title" ? file.title : format === "title_artist" ? file.title + " - " + file.artist : file.artist + " - " + file.title;
  let stem = String(base || "track").replace(/[\\/:*?"<>|\x00-\x1f\x7f]/g, "_").trim().replace(/[. ]+$/, "");
  stem = [...stem].slice(0, 176).join("");
  while (new TextEncoder().encode(stem + ".mp3").length > 240) stem = [...stem].slice(0,-1).join("");
  return (stem.replace(/[. ]+$/, "") || "track") + ".mp3";
}
function validatedName(value) {
  let name = value.trim();
  if (!/\.mp3$/i.test(name)) name += ".mp3";
  const stem = name.slice(0,-4);
  if (!stem.replace(/[. ]/g,"") || /[. ]$/.test(stem) ||
      /[\\/:*?"<>|\x00-\x1f\x7f]/.test(name) ||
      /^(CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|COM[1-9¹²³]|LPT[1-9¹²³])$/i.test(stem.split(".")[0].trim()) ||
      name.length > 180 || new TextEncoder().encode(name).length > 240) {
    throw Error("Enter a valid MP3 filename (up to 180 characters).");
  }
  return name;
}
function openSave(file, browserOnly = false) {
  if (!fileAvailable(file)) { $("libraryStatus").textContent = expiryNotice(file); return Promise.resolve(false); }
  if (activeSave || saveDialog.open) return Promise.resolve(false);
  $("saveExpiry").textContent=expiryNotice(file);
  $("saveExpiry").hidden=!file.expires_at;
  $("saveFilename").value = proposedName(file);
  $("saveFilename").setCustomValidity("");
  $("saveTrack").textContent = file.artist + " — " + file.title;
  hideSaveNotice();
  $("confirmSave").disabled = false; $("cancelSave").disabled = false;
  $("saveFilename").disabled = false;
  const automatic = !personalMode || personalPreferences.auto_download;
  const delay = personalMode ? personalPreferences.download_delay : 5;
  $("saveCountdown").textContent = automatic ? "Automatic save in " + delay + " seconds" : "Tap Save MP3 when ready.";
  let resolve;
  const result = new Promise(r => { resolve = r; });
  activeSave = {file, resolve, browserOnly};
  saveDialog.showModal();
  // Focus the button rather than automatically opening the phone keyboard.
  $("confirmSave").focus();
  if (!automatic) return result;
  const deadline = performance.now() + delay * 1000;
  saveTimer = setInterval(() => {
    const seconds = Math.max(0, Math.ceil((deadline - performance.now()) / 1000));
    $("saveCountdown").textContent = "Automatic save in " + seconds + " seconds";
    if (seconds === 0) { clearSaveTimer(); beginSave(); }
  }, 100);
  return result;
}
function finishSave(success) {
  clearSaveTimer();
  const current = activeSave;
  activeSave = null;
  if (saveDialog.open) saveDialog.close();
  if (current) current.resolve(success);
}
async function beginSave() {
  if (!activeSave || activeSave.saving) return;
  if (!fileAvailable(activeSave.file)) {
    clearSaveTimer(); $("saveCountdown").textContent=expiryNotice(activeSave.file); return;
  }
  let name;
  try { name = validatedName($("saveFilename").value); }
  catch (error) {
    clearSaveTimer();
    $("saveCountdown").textContent = error.message;
    return;
  }
  if (localSave && !activeSave.browserOnly && activeSave.file.id) {
    clearSaveTimer();
    activeSave.saving = true;
    $("confirmSave").disabled = true; $("cancelSave").disabled = true; $("saveFilename").disabled = true;
    $("saveCountdown").textContent = "Saving…";
    try {
      const saved = await api("/api/library/" + encodeURIComponent(activeSave.file.id) + "/save-local",
        {method:"POST", headers:{"Content-Type":"application/json","X-MusicCatcher-Save":"1"}, body:JSON.stringify({filename:name})});
      $("saveNotice").textContent = "Saved: " + saved.path;
      $("saveNotice").hidden = false;
      finishSave(true);
      return;
    } catch (error) {
      $("saveCountdown").textContent = error.message;
      activeSave.saving = false;
      $("confirmSave").disabled = false; $("cancelSave").disabled = false; $("saveFilename").disabled = false;
      return;
    }
  }
  const original = activeSave.file.url;
  const url = original + (original.includes("?") ? "&" : "?") + new URLSearchParams({filename:name});
  const a = link("Download " + name, url);
  a.download = name;
  const notice = $("saveNotice");
  notice.classList.remove("download-cancelled");
  notice.replaceChildren(document.createTextNode("Download requested: " + name + ". Check your browser's Downloads or Files folder. If it did not start, use the link below."));
  notice.append(a); notice.hidden = false;
  clearTimeout(saveNoticeTimer);
  saveNoticeTimer = setTimeout(hideSaveNotice, 8000);
  const requestedFile = activeSave.file;
  finishSave(true);
  a.click();

  if (displayedDownload === requestedFile) {
    displayedDownload = null;
    $("result").hidden = true;
  }
}
$("saveFilename").addEventListener("input", () => {
  clearSaveTimer();
  $("saveCountdown").textContent = "Name changed. Tap Save MP3 when ready.";
});
$("saveForm").addEventListener("submit", event => { event.preventDefault(); beginSave(); });
function cancelDownload() {
  if (!activeSave || activeSave.saving) return;

  const file = activeSave.file;
  finishSave(false);

  if (!personalMode) return;

  if (displayedDownload === file) {
    displayedDownload = null;
    $("result").hidden = true;
  }

  const notice = $("saveNotice");
  notice.textContent =
    "Download cancelled. Your MP3 is still available in My Library until it expires.";

  notice.classList.add("download-cancelled");
  notice.hidden = false;

  clearTimeout(saveNoticeTimer);
  saveNoticeTimer = setTimeout(hideSaveNotice, 8000);
}

$("cancelSave").addEventListener("click", cancelDownload);
saveDialog.addEventListener("cancel", event => { event.preventDefault(); if (!activeSave?.saving) cancelDownload(); });
function saveControl(file, label = "Save MP3 to device") {
  const button = document.createElement("button");
  button.className = "download-button";
  button.type = "button";
  button.textContent = label;
  button.addEventListener("click", () => openSave(file));
  return button;
}
function showTrack(track, label) {
  displayedDownload = null;
  $("musicSearchStatus").classList.remove("download-requested");
  $("result").hidden = false;
  $("resultLabel").textContent = label;
  $("title").textContent = track.title; $("artist").textContent = track.artist;
  $("timing").textContent = track.seconds != null ? "Recognized in " + track.seconds + " s" : "";
  $("jobPanel").hidden = false;
  $("musicSources").replaceChildren();
  $("alternatives").replaceChildren(); $("alternatives").hidden = true;
  $("jobProgress").hidden = true;
  $("spotifyPanel").replaceChildren(); $("spotifyPanel").hidden = true;
}
async function renderAlternatives(track, requestId) {
  const panel = $("alternatives");
  panel.hidden = false;
  const query = encodeURIComponent(track.artist + " " + track.title);
  panel.replaceChildren(link("Search YouTube (watch)", "https://www.youtube.com/results?search_query=" + query, "provider-link"));
  try {
    const p = new URLSearchParams({artist: track.artist, title: track.title});
    const data = await api("/api/youtube?" + p);
    if (requestId !== sequence || data.status !== "ok") return;
    for (const video of data.videos || []) {
      if (!/^https:\/\/www\.youtube\.com\/watch\?v=[A-Za-z0-9_-]{11}$/.test(video.url)) continue;
      panel.append(link("Watch: " + video.title + " · " + video.channel, video.url, "provider-link"));
    }
  } catch (_) { /* manual discovery links remain available */ }
}
async function renderSpotify(track, requestId) {
  const panel = $("spotifyPanel");
  panel.hidden = false;
  const fallback = "https://open.spotify.com/search/" + encodeURIComponent(track.artist + " " + track.title);
  const heading = document.createElement("h3");
  heading.textContent = "Alternative sources";
  panel.replaceChildren(heading, detail("Listen or search for the track. These links are not MP3 downloads."),
    link("Search Spotify", fallback, "provider-link"));
  try {
    const p = new URLSearchParams({artist: track.artist, title: track.title});
    const data = await api("/api/spotify?" + p);
    if (requestId !== sequence) return;
    if (data.status === "unavailable") {
      panel.append(detail("Free catalog temporarily unavailable. Use Search Spotify."));
      return;
    }
    if (data.status !== "ok") return;
    for (const candidate of data.tracks || []) {
      if (!/^https:\/\/open\.spotify\.com\/track\/[A-Za-z0-9]{22}$/.test(candidate.url)) continue;
      panel.append(link(candidate.artist + " — " + candidate.title +
        (candidate.album ? " · " + candidate.album : ""), candidate.url, "provider-link"));
      if (!telegramAvailable) continue;
      const send = document.createElement("button");
      send.type = "button"; send.className = "primary";
      send.textContent = "Send Spotify link to Telegram";
      const message = detail("");
      send.addEventListener("click", async () => {
        if (!window.confirm("Send this exact Spotify link to DeezLoad? Confirm you have permission to obtain the audio file. Only the link will be sent.")) return;
        send.disabled = true; message.textContent = "Sending link to Telegram…";
        try {
          const result = await api("/api/telegram/share-spotify", {method:"POST",
            headers:{"Content-Type":"application/json","X-MusicCatcher-Share":"1"},
            body:JSON.stringify({artist:track.artist,title:track.title,track_id:candidate.id,authorized:true})});
          message.textContent = result.status === "sent" ? "Spotify link sent. Open Telegram to review the response." : "Sending not confirmed.";
        } catch(error) { message.textContent = error.message; }
        finally { send.disabled = false; }
      });
      panel.append(send, message);
    }
    if (!data.tracks.length) panel.append(detail("No exact Spotify link in the available catalog. Search Spotify to find the track."));
  } catch (_) { /* the manual search link remains available */ }
}
async function renderFallbackSources(track, requestId) {
  if (requestId !== sequence) return;
  await Promise.all([
    renderSpotify(track, requestId),
    renderAlternatives(track, requestId)
  ]);
}
// A release must be approved explicitly; dismissing or timing out always rejects.
const albumDialog = $("albumDialog");
let albumDecision = null;
function finishAlbumDecision(approved) {
  if (!albumDecision) return;
  const current = albumDecision;
  albumDecision = null;
  clearTimeout(current.timer);
  if (albumDialog.open) albumDialog.close();
  current.resolve(approved === true);
}
function openAlbumDialog(track, job) {
  if (albumDecision || albumDialog.open) return Promise.resolve(false);
  const candidate = job.candidate || {};
  $("albumOriginalTrack").textContent = [track.artist, track.title].filter(Boolean).join(" — ");
  $("albumOriginalName").textContent = job.recognized_album || "Unknown album";
  $("albumFoundTrack").textContent = [candidate.artist, candidate.title].filter(Boolean).join(" — ") || "Matching track";
  $("albumFoundName").textContent = candidate.album || "Unknown album";
  const spotifyLink = $("albumSpotifyLink");
  const safeUrl = /^https:\/\/open\.spotify\.com\/track\/[A-Za-z0-9]{22}$/.test(candidate.url || "");
  spotifyLink.hidden = !safeUrl;
  if (safeUrl) spotifyLink.href = candidate.url;
  else spotifyLink.removeAttribute("href");

  return new Promise(resolve => {
    albumDecision = {resolve, timer: setTimeout(() => finishAlbumDecision(false), 165000)};
    try {
      albumDialog.showModal();
      $("albumDecline").focus();
    } catch (_) {
      finishAlbumDecision(false);
    }
  });
}
$("albumDecline").addEventListener("click", () => finishAlbumDecision(false));
$("albumApprove").addEventListener("click", () => finishAlbumDecision(true));
albumDialog.addEventListener("cancel", e => {
  e.preventDefault();
  finishAlbumDecision(false);
});
albumDialog.addEventListener("close", () => {
  if (!albumDialog.open) finishAlbumDecision(false);
});

const botSetup = $("botSetup");
const SETTINGS_KEY = "musiccatcher.botSettings.v1";
let botSettings = null;
let telegramAvailable = false;
let sourcePriority = "spotify";
let sourceFallback = true;
try {
  const prefs = JSON.parse(localStorage.getItem("musiccatcher.sourcePriority.v1"));
  if (["spotify","youtube","automatic"].includes(prefs?.priority)) sourcePriority = prefs.priority;
  if (typeof prefs?.fallback === "boolean") sourceFallback = prefs.fallback;
} catch (_) {}
function selectedPriority() {
  return document.querySelector('input[name="sourcePriority"]:checked')?.value || "spotify";
}
function previewSourceOrder() {
  const priority=selectedPriority(), fallback=$("setupFallback").checked;
  const enabled=[];
  if ($("setupDeez").checked) enabled.push("Spotify");
  if ($("setupScdl").checked) enabled.push("YouTube");
  if (priority==="youtube") enabled.reverse();
  let text=enabled.length ? (priority==="automatic" && enabled.length===2 ? "Smart selection based on metadata" : (fallback?enabled.join(" → "):enabled[0])) : "No Telegram sources enabled.";
  if (enabled.length && !fallback) text += " · No automatic fallback";
  $("setupOrder").textContent=text;
}
for(const field of [$("setupDeez"),$("setupScdl"),$("setupFallback"),...document.querySelectorAll('input[name="sourcePriority"]')])
  field.addEventListener("change",previewSourceOrder);
try {
  const saved = JSON.parse(localStorage.getItem(SETTINGS_KEY));
  if (Array.isArray(saved)) botSettings = saved.filter(b => ["deezload","scdlbot"].includes(b));
} catch (_) {}
function refreshBotPermission() {
  $("authorizedBot").disabled = !telegramAvailable || !botSettings?.length;
  if (!telegramAvailable || !botSettings?.length) $("authorizedBot").checked = false;
}
function showBotSetup() {
  $("setupDeez").checked = !!botSettings?.includes("deezload");
  $("setupScdl").checked = !!botSettings?.includes("scdlbot");
  document.querySelector('input[name="sourcePriority"][value="'+sourcePriority+'"]').checked=true;
  $("setupFallback").checked=sourceFallback;
  previewSourceOrder();
  if (!botSetup.open) botSetup.showModal();
}
$("botSettings").addEventListener("click", () => personalMode ? showPersonalSettings() : showBotSetup());
$("setupCancel").addEventListener("click", () => botSetup.close());
$("setupSave").addEventListener("click", () => {
  botSettings = [];
  if ($("setupDeez").checked) botSettings.push("deezload");
  if ($("setupScdl").checked) botSettings.push("scdlbot");
  sourcePriority=selectedPriority();
  sourceFallback=$("setupFallback").checked;
  try {
    localStorage.setItem(SETTINGS_KEY,JSON.stringify(botSettings));
    localStorage.setItem("musiccatcher.sourcePriority.v1",JSON.stringify({priority:sourcePriority,fallback:sourceFallback}));
  } catch (_) {}
  refreshBotPermission();
  botSetup.close();
});
async function searchRecognizedTrack(track) {
  const requestId = ++sequence;
  const authorized = telegramAvailable && !$("botPermission").hidden && $("authorizedBot").checked && !!botSettings?.length;
  const info = $("musicSearchStatus");
  const progress = $("jobProgress");
  const auto = $("autoSave").checked;
  info.textContent = authorized ? "Searching preferred source…" : "Finding an exact downloadable match…";
  try {
    const started = await api("/api/jobs", {method: "POST", headers: {"Content-Type": "application/json", "X-MusicCatcher-Share":"1"},
      body: JSON.stringify({artist: track.artist, title: track.title, authorized, bots: authorized ? botSettings : [], priority: sourcePriority, fallback: sourceFallback, album: track.album || null, shazam_id: track.track_id ? String(track.track_id) : null})});
    // One status request at a time. A job can continue if the phone backgrounds the tab.
    for (let elapsed = 0; elapsed < 900; elapsed += 2) {
      const job = await api("/api/jobs/" + encodeURIComponent(started.id));
      if (requestId !== sequence) return;
      if (job.state === "album_confirmation" && job.album_approved === undefined) {
        const approved = await openAlbumDialog(track, job);
        if (requestId !== sequence) return;
        await api("/api/jobs/" + encodeURIComponent(job.id) + "/album-decision", {
          method: "POST", headers: {"Content-Type":"application/json", "X-MusicCatcher-Share":"1"},
          body: JSON.stringify({approved})
        });
        await sleep(1000);
        continue;
      }
      if (job.state === "ready") {
        const file = job.file;
        displayedDownload = file;
        info.textContent = job.cached ? "Found in your saved music." : "MP3 ready.";
        progress.hidden = true;
        const a = saveControl(file);
        $("musicSources").replaceChildren(detail(fileDetail(file)), a);
        if (file.expires_at) {
          const warning = detail(expiryNotice(file), "expiry-warning");
          warning.id = "resultExpiryWarning";
          $("musicSources").append(warning);
        }
        if (auto) await openSave(file);
        loadLibrary();
        return;
      }
      if (job.state === "no_match" || job.state === "failed") {
        progress.hidden = true;
        info.textContent = job.message || "Download unavailable.";
        await renderFallbackSources(track, requestId);
        return;
      }
      const labels = {spotify_search: "Searching Spotify…", youtube_search: "Searching YouTube…", video_conversion: "Preparing authorized YouTube MP3…", queued: "Waiting in download queue…", searching: "Finding the exact track…",
        downloading: (job.delivery === "Telegram" ? "Checking source from " : "Downloading from ") + (job.provider || "provider") + "…", telegram_waiting: "Telegram: waiting for audio…", telegram_receiving: "Telegram: receiving MP3…", converting: "Converting audio to MP3…"};
      info.textContent = labels[job.state] || job.state;
      progress.hidden = false;
      if (job.state === "downloading" && job.total > 0) {
        progress.max = job.total; progress.value = job.bytes || 0;
        info.textContent += " " + Math.min(100, Math.floor(100 * job.bytes / job.total)) + "%";
      } else {
        progress.removeAttribute("value");
        if (job.state === "downloading") info.textContent += " " + formatSize(job.bytes || 0);
      }
      await sleep(2000);
    }
    info.textContent = "Still processing. Refresh your saved music later.";
  } catch (error) {
    if (requestId === sequence) { info.textContent = error.message; await renderFallbackSources(track, requestId); }
  } finally { progress.hidden = true; }
}
record.addEventListener("click", async () => {
  if (busy) return;
  setBusy(true);
  $("result").hidden = true;
  let stream;
  try {
    if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) throw Error("Microphone requires HTTPS or localhost.");
    statusText.textContent = "Waiting for microphone…";
    stream = await navigator.mediaDevices.getUserMedia({audio: {echoCancellation: false, noiseSuppression: false, autoGainControl: false, channelCount: 1}});
    const track = await recognizeWithin({
      stream,
      onTick: (seconds, pending, recording) => {
        statusText.textContent = (!recording ? "Identifying" : pending ? "Listening & identifying" : "Listening") + " · " + seconds + " s left";
      },
      onSample: blob => {
        if (new URLSearchParams(location.search).get("debug") === "1") {
          const preview = $("audioPreview");
          if (preview.src.startsWith("blob:")) URL.revokeObjectURL(preview.src);
          preview.src = URL.createObjectURL(blob); preview.hidden = false;
        }
      },
      request: async (blob, signal, remainingMs) => {
        const form = new FormData(); form.append("audio", blob, "recording.audio");
        const budget = Math.max(1, Math.min(8, Math.floor(remainingMs / 1000)));
        return api("/api/recognize?budget_seconds=" + budget, {method: "POST", body: form, signal});
      }
    });
    if (!track.matched) {
      statusText.textContent = track.completed === 0 && track.errors
        ? "No song identified in 30 seconds. Recognition service unavailable; try again."
        : "No song identified in 30 seconds. Try again.";
      return;
    }
    statusText.textContent = "Song identified";
    $("artistInput").value = track.artist || ""; $("titleInput").value = track.title || "";
    showTrack(track, "Recognized track");
    await searchRecognizedTrack(track);
  } catch (error) { statusText.textContent = error.message; }
  finally { stream?.getTracks().forEach(t => t.stop()); setBusy(false); }
});
$("manualSearch").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (busy) return;
  const artist = $("artistInput").value.trim(), title = $("titleInput").value.trim();
  if (!artist || !title) return;
  setBusy(true);
  try { showTrack({artist, title}, "Manual search"); await searchRecognizedTrack({artist, title}); }
  finally { setBusy(false); }
});
let libraryPage = 1, libraryRequest = 0, librarySearchTimer;
let selectedLibraryTrack = null, playingLibraryId = null, deletingLibrary = false;
const trackDialog = $("libraryTrackDialog");
function libraryButton(symbol,label,handler) {
  const button=document.createElement("button"); button.type="button";
  button.className="lib-icon"; button.textContent=symbol;
  button.title=label; button.setAttribute("aria-label",label);
  button.addEventListener("click",handler); return button;
}
function stopLibrary() {
  const audio=$("libraryAudio"); audio.pause(); audio.removeAttribute("src"); audio.load();
  playingLibraryId=null; $("libraryPlayer").hidden=true;
}
function playLibrary(file) {
  if(!fileAvailable(file)){ $("libraryStatus").textContent=expiryNotice(file); return; }
  stopLibrary(); playingLibraryId=file.id;
  $("libraryPlaying").textContent=file.artist+" — "+file.title;
  $("libraryPlayer").hidden=false;
  const audio=$("libraryAudio"); audio.src=file.play_url||"/api/library/"+encodeURIComponent(file.id)+"/play";
  audio.play().catch(()=>{$("libraryStatus").textContent="Tap Play in the audio player.";});
}
function showLibraryActions(file) {
  selectedLibraryTrack=file;
  $("libraryTrackTitle").textContent=file.title;
  const seconds=Math.max(0, Math.round(Number(file.duration)||0));
  $("libraryTrackDetails").textContent=file.artist+" · "+fileDetail(file)+" · "+Math.floor(seconds/60)+":"+String(seconds%60).padStart(2,"0");
  const source=$("libraryOpenSource");
  const url=file.source_url||"";
  const valid=/^https:\/\/(?:open\.spotify\.com\/track\/[A-Za-z0-9]{22}|www\.youtube\.com\/watch\?v=[A-Za-z0-9_-]{11})$/.test(url);
  source.hidden=!valid; $("librarySourceMissing").hidden=valid;
  if(valid) source.href=url; else source.removeAttribute("href");
  $("libraryPlay").hidden=!fileAvailable(file);
  $("librarySave").hidden=!fileAvailable(file);
  $("libraryRetry").hidden=fileAvailable(file);
  $("libraryTrackActions").hidden=false; $("libraryDeleteConfirm").hidden=true;
  $("libraryActionStatus").textContent=expiryNotice(file); trackDialog.showModal();
}
$("libraryStop").addEventListener("click",stopLibrary);
$("libraryTrackClose").addEventListener("click",()=>{if(!deletingLibrary)trackDialog.close();});
trackDialog.addEventListener("cancel", event=>{if(deletingLibrary)event.preventDefault();});
$("libraryPlay").addEventListener("click",()=>{trackDialog.close();playLibrary(selectedLibraryTrack);});
$("librarySave").addEventListener("click",()=>{trackDialog.close();openSave(selectedLibraryTrack,true);});
async function retryLibrary(file) {
  if(busy)return;
  setBusy(true);
  try {
    showTrack(file,"SAVED TRACK");
    $("result").scrollIntoView({behavior:"smooth"});
    await searchRecognizedTrack(file);
  }finally{setBusy(false)}
}
$("libraryRetry").addEventListener("click",()=>{trackDialog.close();retryLibrary(selectedLibraryTrack);});
$("libraryDelete").addEventListener("click",()=>{$("libraryTrackActions").hidden=true;$("libraryDeleteConfirm").hidden=false;});
$("libraryDeleteNo").addEventListener("click",()=>{$("libraryTrackActions").hidden=false;$("libraryDeleteConfirm").hidden=true;$("libraryActionStatus").textContent="";});
$("libraryDeleteYes").addEventListener("click",async()=>{
  if(deletingLibrary||!selectedLibraryTrack)return;
  deletingLibrary=true;
  for(const id of ["libraryDeleteYes","libraryDeleteNo","libraryTrackClose"])$(id).disabled=true;
  try {
    const id=selectedLibraryTrack.id;
    if(playingLibraryId===id)stopLibrary();
    await api("/api/library/"+encodeURIComponent(id),{method:"DELETE",headers:{"X-MusicCatcher-Library":"1"}});
    trackDialog.close(); await loadLibrary();
  } catch(error){$("libraryActionStatus").textContent=error.message;}
  finally{deletingLibrary=false;for(const id of ["libraryDeleteYes","libraryDeleteNo","libraryTrackClose"])$(id).disabled=false;}
});
async function loadLibrary() {
  const request=++libraryRequest;
  const panel=$("libraryItems");
  $("libraryStatus").textContent="Loading library…";
  try {
    const query=new URLSearchParams({q:$("librarySearch").value.trim(),source:$("librarySource").value,
      sort:$("librarySort").value,page:String(libraryPage),limit:$("libraryLimit").value});
    const result=await api("/api/library?"+query);
    if(request!==libraryRequest)return;
    libraryPage=result.page;
    $("libraryTrackCount").textContent=result.total.toLocaleString();
    $("libraryArtistCount").textContent=Number.isFinite(result.artist_count)?result.artist_count.toLocaleString():"—";
    $("libraryTotalSize").textContent=Number.isFinite(result.total_bytes)?
      (result.total_bytes>=1073741824?(result.total_bytes/1073741824).toFixed(1)+" GB":(result.total_bytes/1048576).toFixed(1)+" MB"):"—";
    panel.replaceChildren();
    $("libraryStatus").textContent=result.total===0?"No saved music yet.":result.filtered_total+" of "+result.total+" tracks";
    $("libraryPage").textContent=result.page+" / "+result.pages;
    $("libraryPrev").disabled=result.page<=1; $("libraryNext").disabled=result.page>=result.pages;
    for(const file of result.tracks){
      const item=document.createElement("div");item.className="lib-row";
      const copy=document.createElement("div");copy.className="lib-copy";
      const title=document.createElement("h3");title.textContent=file.title; title.title=file.title;
      const artist=document.createElement("div");artist.className="lib-artist";artist.textContent=file.artist;artist.title=file.artist;
      const meta=document.createElement("div");meta.className="lib-meta";
      const badge=document.createElement("span");badge.className="lib-badge";badge.dataset.source=file.source;badge.textContent=file.source;
      meta.append(badge,document.createTextNode(fileAvailable(file)?formatSize(file.size):"Link expired"));
      copy.append(title,artist,meta);
      if(file.expires_at) {
        const expiry = fileAvailable(file)
          ? "Available until " + new Date(file.expires_at * 1000).toLocaleString("en-GB", {
              day: "2-digit",
              month: "2-digit",
              year: "numeric",
              hour: "2-digit",
              minute: "2-digit"
            })
          : "Download link expired";

        copy.append(detail(expiry, "expiry-warning"));
      }
      const artwork=document.createElement("span"); artwork.className="lib-artwork";
      artwork.setAttribute("aria-hidden","true"); artwork.textContent="♫";
      const available=fileAvailable(file);
      item.append(artwork,copy,available?libraryButton("↓","Save MP3 to this device: "+file.title,()=>openSave(file,true)):
        libraryButton("↻","Find MP3 again: "+file.title,()=>retryLibrary(file)),
        libraryButton("⋯","More actions: "+file.title,()=>showLibraryActions(file)));
      panel.append(item);
    }
    if(!result.tracks.length&&result.total)panel.append(detail("No matching tracks."));
  }catch(error){if(request===libraryRequest){$("libraryStatus").textContent=error.message;}}
}
$("refreshLibrary").addEventListener("click",loadLibrary);
$("librarySearch").addEventListener("input",()=>{libraryPage=1;++libraryRequest;clearTimeout(librarySearchTimer);librarySearchTimer=setTimeout(loadLibrary,250);});
for(const id of ["librarySource","librarySort","libraryLimit"])$(id).addEventListener("change",()=>{libraryPage=1;loadLibrary();});
$("libraryPrev").addEventListener("click",()=>{libraryPage=Math.max(1,libraryPage-1);loadLibrary();});
$("libraryNext").addEventListener("click",()=>{libraryPage++;loadLibrary();});
// Initial library load follows account preference initialization.

// Unified LTR account menu. Server authorization remains the source of truth.
function updateUserMenu(user) {
  const active = !!user;
  const name = active ? String(user.display_name || "Account").trim() || "Account" : "Menu";
  const words = name.split(/\s+/);
  const initials = active
    ? (words.length > 1 ? Array.from(words[0])[0] + Array.from(words[words.length - 1])[0]
                       : Array.from(words[0]).slice(0, 2).join("")).toUpperCase()
    : "MC";
  $("menuAvatar").textContent = initials;
  $("menuAvatarLarge").textContent = initials;
  $("menuShortName").textContent = words[0];
  $("menuFullName").textContent = name;
  $("menuIdentity").hidden = !active;
  $("accountPilotLink").hidden = !active;
  $("menuSignOutGroup").hidden = !active;
  $("signOut").hidden = !active;
  const administrator = active && user.is_admin === true;
  $("menuAdminGroup").hidden = !administrator;
  $("menuAccountRole").textContent = administrator ? "Administrator" : "Account";
  $("userMenuToggle").setAttribute("aria-label", active ? name + " – navigation menu" : "Open navigation menu");
}
const userMenu = $("userMenu");
function closeUserMenu(focusToggle = false) {
  if (!userMenu.open) return;
  userMenu.open = false;
  if (focusToggle) $("userMenuToggle").focus({preventScroll:true});
}
document.addEventListener("pointerdown", event => {
  if (!userMenu.contains(event.target)) closeUserMenu();
});
document.addEventListener("focusin", event => {
  if (!userMenu.contains(event.target)) closeUserMenu();
});
document.addEventListener("keydown", event => {
  if (event.key === "Escape" && userMenu.open) {
    event.preventDefault();
    closeUserMenu(true);
  }
});
userMenu.addEventListener("click", event => {
  if (event.target.closest(".user-menu-panel a, .user-menu-panel button")) closeUserMenu(true);
}, true);

const personalSettingsDialog = $("personalSettings");
let preferenceSaving = false;
let preferenceUser = null;
function preferenceMessage(message) {
  $("preferenceNotice").textContent = message;
  $("preferenceNotice").hidden = !message;
}
function applyPersonalPreferences(prefs) {
  if (!prefs || typeof prefs.auto_download !== "boolean" ||
      !Number.isInteger(prefs.download_delay) || prefs.download_delay < 3 || prefs.download_delay > 30 ||
      !["artist_title","title_artist","title"].includes(prefs.filename_format)) throw Error("Invalid account settings");
  personalPreferences = {...prefs};
  $("autoSave").checked = prefs.auto_download;
  $("autoSaveLabel").textContent = "Save available MP3 automatically after " + prefs.download_delay + " seconds";
}
function preferenceControls(disabled) {
  preferenceSaving = disabled;
  $("autoSave").disabled = disabled;
  $("botSettings").disabled = disabled;
  $("personalSettingsSave").disabled = disabled;
  $("personalSettingsCancel").disabled = disabled;
  $("prefAuto").disabled = disabled;
  $("prefDelay").disabled = disabled || !$("prefAuto").checked;
  $("prefFilename").disabled = disabled;
}
async function savePersonalPreferences(changes) {
  const prefs = await api("/api/preferences", {
    method:"PATCH",headers:{"Content-Type":"application/json"},body:JSON.stringify(changes)
  });
  applyPersonalPreferences(prefs);
}
async function showPersonalSettings() {
  if (preferenceSaving || personalSettingsDialog.open) return;
  preferenceControls(true);
  preferenceMessage("");
  try {
    applyPersonalPreferences(await api("/api/preferences"));
    $("prefAuto").checked = personalPreferences.auto_download;
    $("prefDelay").value = personalPreferences.download_delay;
    $("prefFilename").value = personalPreferences.filename_format;
    $("prefTelegram").textContent = preferenceUser?.methods?.includes("telegram") ? "Connected" : "Not linked";
    $("personalSettingsStatus").textContent = "";
    personalSettingsDialog.showModal();
  } catch (error) { preferenceMessage(error.message); }
  finally { preferenceControls(false); }
}
$("prefAuto").addEventListener("change", () => { $("prefDelay").disabled = !$("prefAuto").checked; });
$("personalSettingsCancel").addEventListener("click", () => personalSettingsDialog.close());
personalSettingsDialog.addEventListener("cancel", event => { if (preferenceSaving) event.preventDefault(); });
$("personalSettingsForm").addEventListener("submit", async event => {
  event.preventDefault();
  if (preferenceSaving) return;
  const changes = {auto_download:$("prefAuto").checked,download_delay:Number($("prefDelay").value),filename_format:$("prefFilename").value};
  preferenceControls(true);
  $("personalSettingsStatus").textContent = "Saving settings…";
  try {
    await savePersonalPreferences(changes);
    personalSettingsDialog.close();
    preferenceMessage("");
  } catch (error) { $("personalSettingsStatus").textContent = error.message; }
  finally { preferenceControls(false); }
});
$("autoSave").addEventListener("change", async () => {
  if (!personalMode || preferenceSaving) return;
  const value = $("autoSave").checked;
  preferenceControls(true);
  preferenceMessage("");
  try { await savePersonalPreferences({auto_download:value}); }
  catch (error) {
    $("autoSave").checked = personalPreferences.auto_download;
    preferenceMessage("Could not save preference: " + error.message);
  } finally { preferenceControls(false); }
});
setBusy(true);
preferenceControls(true);
api("/api/mode").then(mode => {
  personalMode=!!mode.account_pilot;
  accountId=mode.user?.user_id||null;
  updateUserMenu(personalMode ? mode.user : null);
  preferenceUser = personalMode ? mode.user : null;
  if (personalMode) applyPersonalPreferences(mode.preferences);
  $("cacheNotice").hidden=!personalMode;
  if(personalMode) $("cacheNotice").textContent="New MP3 files and download links expire after "+mode.cache_ttl_hours+
    " hours.";
  telegramAvailable = !personalMode && !!mode.telegram;
  $("botPermission").hidden = !telegramAvailable;
  const messages = {
    ready:"Telegram is available. Select the services you authorize.",
    disabled:"Telegram is disabled on this installation. You can save preferences; bot downloads are unavailable.",
    setup_required:"Telegram needs a private server session. Ask the server administrator to complete setup.",
    authentication_required:"Server Telegram requires application authentication.",
    local_only:"Telegram is only available on the local installation."
  };
  $("telegramStatus").textContent = messages[mode.telegram_status] || (telegramAvailable ? messages.ready : messages.disabled);
  localSave = !!mode.local_save;
  refreshBotPermission();
  if (!personalMode && mode.telegram && botSettings === null) showBotSetup();
  preferenceControls(false);
  setBusy(false);
  loadLibrary();
}).catch(() => {
  preferenceMessage("Could not load account settings. Refresh the page to try again.");
  $("telegramStatus").textContent = "Could not check availability. Telegram downloads are disabled until the page reconnects.";
});

$("signOut").addEventListener("click", async()=>{
  try{
    await api("/api/accounts/logout",{method:"POST",headers:{"X-MusicCatcher-Account":"1"}});
    location.replace("/account");
  }catch(e){$("libraryStatus").textContent=e.message}
});
window.addEventListener("pageshow",e=>{if(e.persisted)location.reload()});
document.addEventListener("visibilitychange",async()=>{
  if(!personalMode||document.hidden)return;
  try{
    const status=await api("/api/accounts/status");
    if(!status.user||status.user.user_id!==accountId) location.replace("/account");
    else {
      updateUserMenu(status.user);
      preferenceUser = status.user;
      if (!preferenceSaving && !personalSettingsDialog.open && !busy) {
        preferenceControls(true);
        try { applyPersonalPreferences(await api("/api/preferences")); }
        finally { preferenceControls(false); }
      }
      loadLibrary();
    }
  }catch(e){$("libraryStatus").textContent=e.message}
});
