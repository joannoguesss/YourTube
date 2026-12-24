const $ = (selector) => document.querySelector(selector);

const form = $("#open-form");
const input = $("#open-input");
const formError = $("#form-error");
const player = $("#player");
const overlay = $("#player-overlay");
const quality = $("#quality");

const YOUTUBE_LINK = /^\s*(https?:\/\/)?([\w-]+\.)*(youtube\.com|youtube-nocookie\.com|youtu\.be)\/\S+\s*$/i;
const compactNumber = new Intl.NumberFormat("en", { notation: "compact", maximumFractionDigits: 1 });
const longDate = new Intl.DateTimeFormat("en", { dateStyle: "medium", timeZone: "UTC" });

async function api(path, signal) {
  let response;
  try {
    response = await fetch(path, { signal });
  } catch (error) {
    if (error.name === "AbortError") throw error;
    throw new Error("Could not reach YourTube. Check that it is still running.");
  }
  if (response.status === 401) {
    location.assign("/login");
    throw new Error("Sign in first.");
  }
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(body.error ?? "Something went wrong. Try again.");
  return body;
}

function formatDuration(total) {
  const seconds = Math.round(total);
  const parts = [Math.floor(seconds / 3600), Math.floor(seconds / 60) % 60, seconds % 60];
  if (!parts[0]) parts.shift();
  return parts.map((part, index) => (index ? String(part).padStart(2, "0") : part)).join(":");
}

function formatViews(views) {
  if (views == null) return "";
  return `${compactNumber.format(views)} ${views === 1 ? "view" : "views"}`;
}

/* Navigation */

let searchScroll = 0;

function navigate(url) {
  if (document.body.dataset.view === "search") searchScroll = scrollY;
  history.pushState(null, "", url);
  render();
}

function render() {
  const url = new URL(location.href);
  const videoId = url.pathname === "/watch" ? url.searchParams.get("v") : null;
  const query = url.searchParams.get("q")?.trim();
  const view = videoId ? "watch" : query ? "search" : "home";

  document.body.dataset.view = view;
  $("#watch-view").hidden = view !== "watch";
  $("#search-view").hidden = view !== "search";
  formError.hidden = true;
  input.value = view === "search" ? query : "";
  document.title = view === "search" ? `${query} · YourTube` : "YourTube";

  stopPlayback();
  if (view === "watch") {
    scrollTo(0, 0);
    watch(videoId, Number(url.searchParams.get("t")) || 0);
  } else if (view === "search") {
    showSearch(query);
  } else {
    input.focus();
  }
}

async function openText(text) {
  if (!text.trim()) return;
  formError.hidden = true;
  try {
    const target = await api(`/api/open?${new URLSearchParams({ text })}`);
    input.blur();
    if (target.kind === "video") {
      const start = target.start ? `&t=${target.start}` : "";
      navigate(`/watch?v=${target.id}${start}`);
    } else {
      navigate(`/?${new URLSearchParams({ q: target.query })}`);
    }
  } catch (error) {
    formError.textContent = error.message;
    formError.hidden = false;
  }
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  openText(input.value);
});

document.addEventListener("paste", (event) => {
  const text = event.clipboardData?.getData("text/plain") ?? "";
  if (YOUTUBE_LINK.test(text)) {
    event.preventDefault();
    input.value = text.trim();
    openText(text);
  }
});

document.addEventListener("click", (event) => {
  const link = event.target.closest("a[data-link]");
  if (!link || event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
  event.preventDefault();
  navigate(link.href);
});

addEventListener("popstate", render);

/* Search */

const search = { query: null, next: null, loading: false, failed: false, controller: null };

function showSearch(query) {
  if (search.query === query && !search.failed) {
    scrollTo(0, searchScroll);
    return;
  }
  search.controller?.abort();
  Object.assign(search, { query, next: 0, loading: false, failed: false, controller: new AbortController() });
  $("#search-title").textContent = `Results for “${query}”`;
  $("#results").replaceChildren();
  scrollTo(0, 0);
  loadMore();
}

async function loadMore() {
  if (search.loading || search.next === null) return;
  const { query, next, controller } = search;
  const status = $("#search-status");
  search.loading = true;
  search.failed = false;
  $("#search-retry").hidden = true;
  status.textContent = "Loading…";
  try {
    const page = await api(`/api/search?${new URLSearchParams({ q: query, offset: next })}`, controller.signal);
    $("#results").append(...page.results.map(createCard));
    search.next = page.next !== null && page.next <= 480 ? page.next : null;
    const empty = !$("#results").childElementCount;
    status.textContent = empty ? "No videos found. Try other words." : search.next === null ? "No more results." : "";
  } catch (error) {
    if (controller.signal.aborted) return;
    search.failed = true;
    status.textContent = error.message;
    $("#search-retry").hidden = false;
  }
  search.loading = false;
  // The observer only reports changes, so start it again in case the end is still visible.
  endObserver.unobserve($("#search-end"));
  if (!search.failed) endObserver.observe($("#search-end"));
}

function createCard(video) {
  const card = document.createElement("a");
  card.className = "card";
  card.href = `/watch?v=${video.id}`;
  card.dataset.link = "";

  const thumb = document.createElement("span");
  thumb.className = "thumb";
  const image = document.createElement("img");
  Object.assign(image, { src: video.thumbnail, alt: "", loading: "lazy", decoding: "async" });
  thumb.append(image);
  if (video.live || video.duration) {
    const badge = document.createElement("span");
    badge.className = video.live ? "badge live" : "badge";
    badge.textContent = video.live ? "Live" : formatDuration(video.duration);
    thumb.append(badge);
  }

  const title = document.createElement("span");
  title.className = "card-title";
  title.textContent = video.title;
  const facts = document.createElement("span");
  facts.className = "card-facts";
  facts.textContent = [video.channel, formatViews(video.views)].filter(Boolean).join(" · ");
  card.append(thumb, title, facts);
  return card;
}

const endObserver = new IntersectionObserver(
  (entries) => entries.some((entry) => entry.isIntersecting) && loadMore(),
  { rootMargin: "600px" },
);

$("#search-retry").addEventListener("click", loadMore);

/* Playback */

let hls = null;
let watchController = null;
let recoveries = 0;

function setOverlay(message, failed = false) {
  overlay.hidden = message === null;
  overlay.classList.toggle("failed", failed);
  $("#player-message").textContent = message ?? "";
  $("#player-retry").hidden = !failed;
}

function stopPlayback() {
  watchController?.abort();
  watchController = null;
  hls?.destroy();
  hls = null;
  player.pause();
  player.removeAttribute("src");
  player.load();
}

function fail(message) {
  stopPlayback();
  setOverlay(message, true);
}

function fillDetails(video) {
  document.title = `${video.title} · YourTube`;
  $("#video-title").textContent = video.title;
  $("#video-channel").textContent = video.channel;
  const date = video.date?.replace(/(\d{4})(\d{2})(\d{2})/, "$1-$2-$3");
  const facts = [formatViews(video.views), date && longDate.format(new Date(date))].filter(Boolean);
  $("#video-facts").textContent = facts.map((fact) => ` · ${fact}`).join("");
  $("#video-description").textContent = video.description;
  $("#description-box").hidden = !video.description;
}

async function watch(videoId, start) {
  const controller = (watchController = new AbortController());
  recoveries = 0;
  quality.replaceChildren();
  $("#quality-field").hidden = true;
  $("#description-box").open = false;
  $("#youtube-link").href = `https://www.youtube.com/watch?v=${encodeURIComponent(videoId)}`;
  fillDetails({ title: "", channel: "", description: "" });
  document.title = "YourTube";
  setOverlay("Opening video…");
  try {
    const video = await api(`/api/video/${encodeURIComponent(videoId)}`, controller.signal);
    fillDetails(video);
    play(`/stream/${videoId}/master.m3u8`, start);
  } catch (error) {
    if (!controller.signal.aborted) fail(error.message);
  }
}

function play(source, start) {
  // Safari and every iPhone browser play HLS by themselves. The others need hls.js.
  const isWebKit = /iP(hone|ad|od)/.test(navigator.userAgent) || /^((?!chrome|chromium|android).)*safari/i.test(navigator.userAgent);
  if (isWebKit && player.canPlayType("application/vnd.apple.mpegurl")) {
    player.src = source;
    if (start) player.addEventListener("loadedmetadata", () => (player.currentTime = start), { once: true });
  } else if (window.Hls?.isSupported()) {
    // Small buffers keep memory use low. Nothing is written to disk.
    hls = new Hls({
      startPosition: start || -1,
      maxBufferLength: 30,
      maxMaxBufferLength: 60,
      maxBufferSize: 60 * 1000 * 1000,
      backBufferLength: 30,
      capLevelToPlayerSize: true,
      abrEwmaDefaultEstimate: 6_000_000,
    });
    hls.on(Hls.Events.MANIFEST_PARSED, showQualities);
    hls.on(Hls.Events.LEVEL_SWITCHED, updateAutoLabel);
    hls.on(Hls.Events.ERROR, recover);
    hls.loadSource(source);
    hls.attachMedia(player);
  } else {
    fail("This browser cannot play the video. Try Safari, Chrome, Edge or Firefox.");
    return;
  }
  player.play().catch(() => {
    // The browser wants a click first. Its own play button is already visible.
    if (player.readyState >= 2) setOverlay(null);
  });
}

function recover(_event, data) {
  if (!data.fatal) return;
  recoveries += 1;
  if (recoveries <= 3 && data.type === Hls.ErrorTypes.MEDIA_ERROR) {
    hls.recoverMediaError();
  } else if (recoveries <= 3 && data.type === Hls.ErrorTypes.NETWORK_ERROR && hls.levels.length) {
    hls.startLoad();
  } else {
    fail("The video stopped loading. Check your connection and try again.");
  }
}

const levelName = (level) => `${Math.min(level.width, level.height)}p`;

function showQualities() {
  const options = hls.levels.map((level, index) => new Option(levelName(level), index)).reverse();
  quality.replaceChildren(new Option("Auto", -1), ...options);
  $("#quality-field").hidden = hls.levels.length < 2;
}

function updateAutoLabel(_event, data) {
  if (quality.options.length) quality.options[0].text = `Auto (${levelName(hls.levels[data.level])})`;
}

quality.addEventListener("change", () => {
  if (hls) hls.nextLevel = Number(quality.value);
});

for (const name of ["waiting", "seeking"]) {
  player.addEventListener(name, () => player.hasAttribute("src") && setOverlay("Loading…"));
}
for (const name of ["playing", "canplay", "seeked"]) {
  player.addEventListener(name, () => {
    if (player.readyState >= 3) setOverlay(null);
  });
}
player.addEventListener("playing", () => (recoveries = 0));
player.addEventListener("error", () => {
  if (!hls && player.hasAttribute("src")) fail("The video could not be played. Try again.");
});

$("#player-retry").addEventListener("click", () => {
  const url = new URL(location.href);
  watch(url.searchParams.get("v"), Number(url.searchParams.get("t")) || 0);
});

document.addEventListener("keydown", (event) => {
  const busy = event.target.closest?.("input, select, button, a, summary, video");
  if (busy || document.body.dataset.view !== "watch" || event.metaKey || event.ctrlKey || event.altKey) return;
  const actions = {
    " ": () => (player.paused ? player.play() : player.pause()),
    ArrowLeft: () => (player.currentTime -= 5),
    ArrowRight: () => (player.currentTime += 5),
    m: () => (player.muted = !player.muted),
    f: () => (document.fullscreenElement ? document.exitFullscreen() : player.requestFullscreen?.()),
  };
  if (actions[event.key]) {
    event.preventDefault();
    actions[event.key]();
  }
});

render();
