"use strict";

const byId = id => document.getElementById(id);
const icons = {LinkedIn: "LinkedIn", X: "X", YouTube: "YouTube", Instagram: "Instagram",
  Facebook: "Facebook", Threads: "Threads", WhatsApp: "WhatsApp", Email: "mail", Phone: "phone"};

const domains = {
  LinkedIn: ["www.linkedin.com", "linkedin.com"],
  X: ["x.com", "www.x.com", "twitter.com", "www.twitter.com"],
  YouTube: ["www.youtube.com", "youtube.com", "m.youtube.com", "music.youtube.com"],
  Instagram: ["www.instagram.com", "instagram.com", "m.instagram.com"],
  Facebook: ["www.facebook.com", "facebook.com", "web.facebook.com", "m.facebook.com"],
  Threads: ["www.threads.net", "threads.net", "www.threads.com", "threads.com"],
  WhatsApp: ["wa.me", "api.whatsapp.com"]
};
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

let record = null;
let selected = "";
let saved = new Set();

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text) node.textContent = text;
  return node;
}

function symbol(name, size = 16) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  const use = document.createElementNS(svg.namespaceURI, "use");
  svg.setAttribute("width", size);
  svg.setAttribute("height", size);
  svg.setAttribute("class", "icon");
  svg.setAttribute("aria-hidden", "true");
  use.setAttribute("href", "/static/symbols.svg#" + name);
  svg.append(use);
  return svg;
}

function prospectCard(person, index) {
  const card = element("article", "prospect-card");
  const head = element("div", "person-head");
  const details = element("div");
  details.append(element("h3", "", person.name), element("p", "", person.location || "Location unavailable"));
  head.append(element("span", "avatar", initials(person.name)), details);
  card.append(head);
  const links = element("div", "profile-links");
  for (const link of person.social_link) {
    const platform = getPlatformKey(link.platform);
    const href = safeLink(platform, link.link);
    if (!href) continue;
    const anchor = element("a");
    anchor.href = href;
    if (!["Email","Phone"].includes(platform)) {
      anchor.target = "_blank";
      anchor.rel = "noopener noreferrer";
    }
    const badge = element("span", "platform p-" + platform.toLowerCase());
    badge.append(symbol(icons[platform],15));
    anchor.append(badge, document.createTextNode(platform));
    links.append(anchor);
  }
  card.append(links.childElementCount ? links : element("p", "profile-links-unavailable", "Profile links unavailable"));
  const button = element("button", "small-btn");
  button.append(symbol(saved.has(index) ? "check" : "bookmark"), document.createTextNode(saved.has(index) ? "Saved" : "Save prospect"));
  button.disabled = saved.has(index);
  button.addEventListener("click", async () => {
    const current = record;
    button.disabled = true;
    try {
      await workspaceRequest("saved", "POST", {history_id:current.id, index});
      if (record !== current) return;
      saved.add(index);
      button.replaceChildren(symbol("check"), document.createTextNode("Saved"));
    } catch (err) {
      feedback(byId("status"), err.message, true);
      button.disabled = false;
    }
  });
  card.append(button);
  return card;
}

function renderCards() {
  const cards = byId("cards");
  cards.replaceChildren();
  record.result.prospects.forEach((person, index) => {
    if (!selected || person.social_link.some(link => link.platform === selected)) cards.append(prospectCard(person,index));
  });
  const total = record.result.total_prospects;
  byId("count").textContent = (selected ? cards.childElementCount + " of " : "") + total + (total === 1 ? " prospect" : " prospects");
}

function showResult(entry) {
  record = entry;
  selected = "";
  saved = new Set();
  const payload = entry.result;
  const platforms = new Set(payload.prospects.flatMap(p => p.social_link.filter(s => safeLink(s.platform,s.link)).map(s => s.platform)));
  const filters = byId("filters");
  filters.replaceChildren();
  for (const platform of ["", ...Array.from(platforms).sort()]) {
    const button = element("button", "", platform || "All platforms");
    button.setAttribute("aria-pressed", String(!platform));
    button.addEventListener("click", () => {
      selected = platform;
      for (const chip of filters.children) chip.setAttribute("aria-pressed", String(chip === button));
      renderCards();
    });
    filters.append(button);
  }
  filters.hidden = !platforms.size;
  byId("duration").textContent = (entry.duration_ms / 1000).toFixed(2) + " s";
  byId("json").textContent = JSON.stringify(payload,null,2);
  byId("initial").hidden = true;
  feedback(byId("status"), payload.total_prospects ? "" : "No profiles had enough public evidence for this search.");
  renderCards();
  byId("results").hidden = false;
}

const form = byId("search-form");
form.addEventListener("submit", async event => {
  event.preventDefault();
  const query = byId("query").value;
  if (!query.trim()) return feedback(byId("status"), "Enter an audience to search.", true);
  const submit = form.querySelector("button");
  if (submit.disabled) return;
  submit.disabled = true;
  form.setAttribute("aria-busy","true");
  byId("initial").hidden = true;
  byId("results").hidden = true;
  byId("loading").hidden = false;
  byId("copy-status").textContent = "";
  feedback(byId("status"), "Searching public profile indexes…");
  try {
    const entry = await workspaceRequest("discover","POST",{query},AbortSignal.timeout(45000));
    showResult(entry);
    history.replaceState(null,"","/dashboard?history=" + encodeURIComponent(entry.id));
  } catch (err) {
    feedback(byId("status"), err.name === "TimeoutError" ? "Discovery timed out. Try again." : err.message, true);
  } finally {
    submit.disabled = false;
    form.removeAttribute("aria-busy");
    byId("loading").hidden = true;
  }
});

byId("examples").addEventListener("click", event => {
  if (event.target.matches("button")) {
    byId("query").value = event.target.textContent;
    byId("query").focus();
  }
});
byId("copy").addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText(byId("json").textContent);
    byId("copy-status").textContent = "JSON copied.";
  } catch {
    byId("copy-status").textContent = "Clipboard unavailable. Select the JSON to copy it.";
  }
});

async function restore() {
  const params = new URLSearchParams(location.search);
  const key = params.get("history") || params.get("rerun");
  if (!key) return;
  try {
    const entry = await workspaceRequest("history/" + encodeURIComponent(key));
    byId("query").value = entry.result.query;
    if (params.has("rerun")) {
      history.replaceState(null,"","/dashboard");
      form.requestSubmit();
    } else showResult(entry);
  } catch (err) {
    feedback(byId("status"),err.message,true);
  }
}
restore();
