"use strict";

const byId = (id) => document.getElementById(id);
const form = byId("search-form");
const input = byId("query");
const submit = form.querySelector("button");
const filter = byId("filter");
const status = byId("status");
const copyStatus = byId("copy-status");
const icons = {LinkedIn: "in", X: "𝕏", YouTube: "▶", Instagram: "◎", Facebook: "f", Threads: "@",
  WhatsApp: "↗", Email: "✉", Phone: "☎"};
const domains = {LinkedIn: "www.linkedin.com", X: "x.com", YouTube: "www.youtube.com",
  Instagram: "www.instagram.com", Facebook: "www.facebook.com", Threads: "www.threads.com",
  WhatsApp: "wa.me"};
let result = null;
let active = null;

function showStatus(state, message) {
  status.dataset.state = state;
  status.textContent = message;
}

function safeLink(platform, value) {
  try {
    const url = new URL(value);
    if (platform === "Email" && /^mailto:[^?\s]+@[^?\s]+$/i.test(value)) return url.href;
    if (platform === "Phone" && /^tel:\+[1-9]\d{7,14}$/.test(value)) return url.href;
    if (url.protocol === "https:" && Object.hasOwn(domains, platform)
      && url.host === domains[platform] && !url.username && !url.password) {
      return url.href;
    }
  } catch (error) {
    if (!(error instanceof TypeError)) throw error;
  }
  return null;
}

function renderCards() {
  if (!result) return;
  const cards = byId("cards");
  cards.replaceChildren();
  const records = result.prospects.filter((record) =>
    !filter.value || record.social_link.some((item) => item.platform === filter.value));
  byId("count").textContent = filter.value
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
      const href = safeLink(platform, link);
      if (!href) continue;
      const anchor = document.createElement("a");
      const icon = document.createElement("span");
      icon.className = "platform-icon";
      icon.setAttribute("aria-hidden", "true");
      icon.textContent = icons[platform];
      anchor.href = href;
      anchor.target = "_blank";
      anchor.rel = "noopener noreferrer";
      anchor.append(icon, document.createTextNode(platform));
      links.append(anchor);
    }
    if (links.childElementCount) card.append(links);
    cards.append(card);
  }
}

function showResult(payload) {
  result = payload;
  const platforms = [...new Set(payload.prospects.flatMap((record) =>
    record.social_link.map((item) => item.platform)))].sort();
  filter.replaceChildren(new Option("All platforms", ""),
    ...platforms.map((name) => new Option(name, name)));
  filter.disabled = !platforms.length;
  byId("json").textContent = JSON.stringify(payload, null, 2);
  byId("results").hidden = false;
  if (payload.total_prospects) {
    showStatus("", "");
  } else {
    showStatus("empty", "No profiles had enough evidence for this search.");
  }
  renderCards();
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
  showStatus("loading", "Searching public profile indexes…");
  byId("loading").hidden = false;
  byId("results").hidden = true;
  const timer = setTimeout(() => request.abort(), 35000);
  try {
    const response = await fetch("/prospect-discovery", {
      method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({query}), signal: request.signal,
    });
    if (active !== request) return;
    if (response.ok) {
      const payload = await response.json();
      if (active === request) showResult(payload);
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
    }
  }
});

byId("examples").addEventListener("click", (event) => {
  if (event.target instanceof HTMLButtonElement) {
    input.value = event.target.textContent;
    input.focus();
  }
});
filter.addEventListener("change", renderCards);
byId("copy").addEventListener("click", async () => {
  const copiedResult = result;
  try {
    await navigator.clipboard.writeText(byId("json").textContent);
    if (result === copiedResult) copyStatus.textContent = "JSON copied.";
  } catch {
    if (result === copiedResult) copyStatus.textContent = "Clipboard unavailable. Select the JSON to copy it.";
  }
});
