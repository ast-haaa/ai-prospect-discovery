"use strict";

const byId = (id) => document.getElementById(id);
const form = byId("search-form");
const input = byId("query");
const submit = form.querySelector('button[type="submit"]');
const filter = byId("filter");
const filterValue = byId("filter-value");
const options = byId("platform-options");
const results = byId("results");
const duration = byId("duration");
const status = byId("status");
const copyStatus = byId("copy-status");
const icons = {LinkedIn: "in", X: "𝕏", YouTube: "▶", Instagram: "◎", Facebook: "f", Threads: "@",
  WhatsApp: "↗", Email: "✉", Phone: "☎"};
const domains = {
  LinkedIn: ["www.linkedin.com", "linkedin.com"],
  X: ["x.com", "www.x.com", "twitter.com", "www.twitter.com"],
  YouTube: ["www.youtube.com", "youtube.com", "m.youtube.com", "music.youtube.com"],
  Instagram: ["www.instagram.com", "instagram.com", "m.instagram.com"],
  Facebook: ["www.facebook.com", "facebook.com", "web.facebook.com", "m.facebook.com"],
  Threads: ["www.threads.net", "threads.net", "www.threads.com", "threads.com"],
  WhatsApp: ["wa.me", "api.whatsapp.com"]
};
let result = null;
let active = null;
let selectedPlatform = "";
let activeOption = null;

function showStatus(state, message) {
  status.dataset.state = state;
  status.textContent = message;
}

function getPlatformKey(platform) {
  if (!platform || typeof platform !== "string") return "";
  const lower = platform.trim().toLowerCase();
  for (const key of Object.keys(icons)) {
    if (key.toLowerCase() === lower) return key;
  }
  return platform.trim();
}

function safeLink(platform, value) {
  if (!platform || typeof value !== "string" || !value.trim()) return null;
  const canonicalPlatform = getPlatformKey(platform);
  const trimmed = value.trim();
  try {
    if (canonicalPlatform === "Email") {
      if (/^mailto:[A-Za-z0-9!$'*+\-/=?^_{}|~]+(?:\.[A-Za-z0-9!$'*+\-/=?^_{}|~]+)*@(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,63}$/i.test(trimmed) && !trimmed.includes("?")) {
        const url = new URL(trimmed);
        if (url.protocol === "mailto:") return url.href;
      }
      return null;
    }
    if (canonicalPlatform === "Phone") {
      if (/^tel:\+[1-9]\d{7,14}$/.test(trimmed)) {
        const url = new URL(trimmed);
        if (url.protocol === "tel:") return url.href;
      }
      return null;
    }
    const url = new URL(trimmed);
    if (url.protocol === "https:" && Object.hasOwn(domains, canonicalPlatform)) {
      const allowedHosts = domains[canonicalPlatform];
      const host = url.host.toLowerCase();
      const isAllowed = Array.isArray(allowedHosts) ? allowedHosts.includes(host) : allowedHosts === host;
      if (isAllowed && !url.username && !url.password) {
        return url.href;
      }
    }
  } catch {
    return null;
  }
  return null;
}

function renderCards() {
  if (!result) return;
  const cards = byId("cards");
  cards.replaceChildren();
  const records = result.prospects.filter((record) =>
    !selectedPlatform || record.social_link.some(({ platform, link }) =>
      getPlatformKey(platform) === selectedPlatform && safeLink(platform, link)));
  byId("count").textContent = selectedPlatform
    ? `${records.length} of ${result.total_prospects} matches`
    : `${result.total_prospects} ${result.total_prospects === 1 ? "match" : "matches"}`;
  for (const record of records) {
    const card = document.createElement("article");
    const name = document.createElement("h3");
    const location = document.createElement("p");
    const links = document.createElement("div");
    links.className = "profile-links";
    name.textContent = record.name;
    location.textContent = record.location || "Location unavailable";
    card.append(name, location);
    for (const { platform, link } of record.social_link) {
      const canonicalPlatform = getPlatformKey(platform);
      const href = safeLink(canonicalPlatform, link);
      if (!href) continue;
      const anchor = document.createElement("a");
      const icon = document.createElement("span");
      icon.className = "platform-icon";
      icon.setAttribute("aria-hidden", "true");
      icon.textContent = icons[canonicalPlatform] || "↗";
      anchor.href = href;
      if (canonicalPlatform !== "Email" && canonicalPlatform !== "Phone") {
        anchor.target = "_blank";
        anchor.rel = "noopener noreferrer";
      }
      anchor.append(icon, document.createTextNode(canonicalPlatform));
      links.append(anchor);
    }
    if (links.childElementCount) {
      card.append(links);
    } else {
      const notice = document.createElement("p");
      notice.className = "profile-links-unavailable";
      notice.textContent = "Profile links unavailable";
      card.append(notice);
    }
    cards.append(card);
  }
}

function filterIsOpen() {
  return filter.getAttribute("aria-expanded") === "true";
}

function highlightOption(option) {
  activeOption?.removeAttribute("data-active");
  activeOption = option;
  if (!option) {
    filter.removeAttribute("aria-activedescendant");
    return;
  }
  option.setAttribute("data-active", "");
  filter.setAttribute("aria-activedescendant", option.id);
  const top = option.offsetTop;
  const bottom = top + option.offsetHeight;
  options.scrollTop = Math.max(bottom - options.clientHeight, Math.min(top, options.scrollTop));
}

function closeFilter() {
  filter.setAttribute("aria-expanded", "false");
  options.setAttribute("aria-hidden", "true");
  highlightOption(null);
}

function openFilter() {
  filter.setAttribute("aria-expanded", "true");
  options.removeAttribute("aria-hidden");
  highlightOption(options.querySelector('[aria-selected="true"]'));
}

function selectOption(option) {
  if (!option) return;
  options.querySelector('[aria-selected="true"]')?.setAttribute("aria-selected", "false");
  option.setAttribute("aria-selected", "true");
  selectedPlatform = option.dataset.platform;
  filterValue.textContent = option.textContent;
  closeFilter();
  filter.focus({preventScroll: true});
  renderCards();
}

function populateFilter(prospects) {
  closeFilter();
  selectedPlatform = "";
  filterValue.textContent = "All platforms";
  const platforms = new Set();
  for (const record of prospects) {
    for (const { platform, link } of record.social_link) {
      const canonicalPlatform = getPlatformKey(platform);
      if (safeLink(canonicalPlatform, link)) platforms.add(canonicalPlatform);
    }
  }
  options.replaceChildren(...["", ...[...platforms].sort()].map((platform, index) => {
    const option = document.createElement("li");
    option.id = `platform-option-${index}`;
    option.setAttribute("role", "option");
    option.setAttribute("aria-selected", String(!platform));
    option.dataset.platform = platform;
    option.textContent = platform || "All platforms";
    return option;
  }));
  filter.disabled = !platforms.size;
}

function showResult(payload, elapsed) {
  result = payload;
  populateFilter(payload.prospects);
  duration.textContent = ` · ${(elapsed / 1000).toFixed(2)}s`;
  byId("json").textContent = JSON.stringify(payload, null, 2);
  if (payload.total_prospects) {
    showStatus("", "");
  } else {
    showStatus("empty", "No profiles had enough evidence for this search.");
  }
  renderCards();
  results.hidden = false;
}

function scrollToResults() {
  const section = byId("discovery-results");
  const { top, bottom } = section.getBoundingClientRect();
  if (top >= 0 && (top <= 16 || bottom <= window.innerHeight)) return;
  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  section.scrollIntoView({block: "start", behavior: reducedMotion ? "auto" : "smooth"});
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const query = input.value.trim();
  if (!query) {
    showStatus("error", "Enter an audience to search.");
    return;
  }
  if (active) active.abort();
  const request = new AbortController();
  active = request;
  result = null;
  submit.disabled = true;
  form.setAttribute("aria-busy", "true");
  copyStatus.textContent = "";
  duration.textContent = "";
  closeFilter();
  showStatus("loading", "Searching public profile indexes…");
  byId("loading").hidden = false;
  results.hidden = true;
  const timer = setTimeout(() => request.abort(), 35000);
  const startedAt = performance.now();
  try {
    const response = await fetch("/prospect-discovery", {
      method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({query}), signal: request.signal,
    });
    if (active !== request) return;
    if (response.ok) {
      const payload = await response.json();
      if (active === request) showResult(payload, performance.now() - startedAt);
      return;
    }
    const messages = {422: "Enter a valid audience search.", 429: "Discovery is busy. Try again shortly.",
      503: "Discovery providers are unavailable.", 504: "Discovery timed out. Try again."};
    showStatus("error", messages[response.status] || "Discovery failed. Try again later.");
  } catch {
    if (active === request) showStatus("error", request.signal.aborted
      ? "Discovery timed out. Try again." : "Discovery could not be reached. Try again later.");
  } finally {
    clearTimeout(timer);
    if (active === request) {
      active = null;
      submit.disabled = false;
      form.removeAttribute("aria-busy");
      byId("loading").hidden = true;
      if (!results.hidden) scrollToResults();
    }
  }
});

byId("examples").addEventListener("click", (event) => {
  if (event.target instanceof HTMLButtonElement) {
    input.value = event.target.textContent;
    input.focus();
  }
});
filter.addEventListener("click", () => {
  if (filterIsOpen()) closeFilter();
  else openFilter();
});

filter.addEventListener("keydown", (event) => {
  const open = filterIsOpen();
  switch (event.key) {
    case "ArrowDown":
    case "ArrowUp": {
      event.preventDefault();
      if (!open) {
        openFilter();
        break;
      }
      const next = event.key === "ArrowDown" ? activeOption.nextElementSibling : activeOption.previousElementSibling;
      if (next) highlightOption(next);
      break;
    }
    case "Home":
    case "End":
      event.preventDefault();
      if (!open) openFilter();
      highlightOption(event.key === "Home" ? options.firstElementChild : options.lastElementChild);
      break;
    case "Enter":
    case " ":
      if (open) {
        event.preventDefault();
        selectOption(activeOption);
      }
      break;
    case "Escape":
      if (open) {
        event.preventDefault();
        closeFilter();
      }
      break;
    case "Tab":
      closeFilter();
      break;
  }
});

options.addEventListener("click", (event) => {
  const option = event.target.closest('[role="option"]');
  if (filterIsOpen() && option) selectOption(option);
});

document.addEventListener("pointerdown", (event) => {
  if (filterIsOpen() && !filter.parentElement.contains(event.target)) closeFilter();
});

byId("copy").addEventListener("click", async () => {
  const copiedResult = result;
  try {
    await navigator.clipboard.writeText(byId("json").textContent);
    if (result === copiedResult) copyStatus.textContent = "JSON copied.";
  } catch {
    if (result === copiedResult) copyStatus.textContent = "Clipboard unavailable. Select the JSON to copy it.";
  }
});
