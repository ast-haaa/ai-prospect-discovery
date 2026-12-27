"use strict";

async function workspaceRequest(path, method = "GET", data, signal) {
  const options = {method, credentials: "same-origin", headers: {"X-Workspace-Request": "1"}, signal};
  if (method !== "GET") {
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(data || {});
  }
  const response = await fetch("/api/workspace/" + path, options);
  if (response.status === 401 && document.body.classList.contains("workspace")) {
    location.replace("/login");
    throw new Error("Please sign in again.");
  }
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(payload.detail || "The request could not be completed.");
  return payload;
}

function feedback(node, message, failed = false) {
  node.textContent = message;
  node.classList.toggle("error", failed);
}

function initials(name) {
  return name.trim().split(/\s+/u).slice(0, 2).map(part => Array.from(part)[0]).join("").toUpperCase();
}

const resetForm = document.querySelector('[data-account="reset-password"]');
let resetToken = "";
if (resetForm) {
  resetToken = new URLSearchParams(location.hash.slice(1)).get("token") || "";
  history.replaceState(null, "", location.pathname);
  if (!/^[\w-]{43}$/.test(resetToken)) {
    resetForm.querySelector('[type="submit"]').disabled = true;
    feedback(resetForm.querySelector(".form-status"), "Open the reset link from your email, or request a new one.", true);
    const link = document.createElement("a");
    link.href = "/forgot-password";
    link.className = "text-link";
    link.textContent = "Request a new reset link";
    resetForm.after(link);
  }
}

for (const form of document.querySelectorAll("[data-account]")) {
  form.addEventListener("submit", async event => {
    event.preventDefault();
    const mode = form.dataset.account;
    const data = Object.fromEntries(new FormData(form));
    const status = form.querySelector(".form-status");
    if (data.confirm && data.confirm !== data.password) {
      feedback(status, "The passwords must match.", true);
      form.elements.confirm.focus();
      return;
    }
    const submit = form.querySelector("button:not([type=button])");
    submit.disabled = true;
    form.setAttribute("aria-busy", "true");
    feedback(status, "Please wait…");
    if (mode === "reset-password") data.token = resetToken;
    try {
      const result = await workspaceRequest(mode, mode === "profile" ? "PATCH" : "POST", data);
      if (mode === "signup") {
        try {
          await workspaceRequest("login", "POST", {email: data.email, password: data.password});
          location.assign("/dashboard");
        } catch {
          location.assign("/login");
        }
      } else if (mode === "login") {
        location.assign("/dashboard");
      } else if (mode === "profile") {
        document.querySelectorAll(".user-name").forEach(el => el.textContent = result.name);
        document.querySelectorAll(".user-initials").forEach(el => el.textContent = initials(result.name));
        feedback(status, "Profile updated.");
      } else {
        form.reset();
        feedback(status, result.message);
        if (mode === "reset-password") {
          resetToken = "";
          form.querySelector(".fields").hidden = true;
          submit.hidden = true;
        }
      }
    } catch (err) {
      feedback(status, err.message, true);
    } finally {
      submit.disabled = false;
      form.removeAttribute("aria-busy");
    }
  });
}

document.addEventListener("click", async event => {
  const button = event.target.closest("button");
  if (!button) return;
  if (button.matches(".reveal")) {
    const input = button.previousElementSibling;
    const show = input.type === "password";
    input.type = show ? "text" : "password";
    button.setAttribute("aria-pressed", String(show));
    button.setAttribute("aria-label", (show ? "Hide " : "Show ") + input.labels[0].textContent.toLowerCase());
    return;
  }
  if (!button.matches("[data-delete],[data-clear-history],[data-logout]")) return;
  if (button.hasAttribute("data-clear-history") && !window.confirm("Delete all of your search history? Saved prospects will stay in your workspace.")) return;
  button.disabled = true;
  try {
    if (button.hasAttribute("data-logout")) {
      await workspaceRequest("logout", "POST");
      location.replace("/");
    } else {
      await workspaceRequest(button.dataset.delete || "history", "DELETE");
      location.reload();
    }
  } catch (err) {
    feedback(document.getElementById("workspace-status"), err.message, true);
    button.disabled = false;
  }
});

const sidebar = document.getElementById("sidebar");
if (sidebar) {
  const small = matchMedia("(max-width: 800px)");
  const toggle = document.querySelector('.desk-head [data-sidebar]');
  const backdrop = document.querySelector(".backdrop");
  let collapsed = false;
  let mobileOpen = false;
  function updateSidebar() {
    document.body.classList.toggle("collapsed", !small.matches && collapsed);
    document.body.classList.toggle("mobile-open", small.matches && mobileOpen);
    sidebar.inert = small.matches && !mobileOpen;
    backdrop.hidden = !small.matches || !mobileOpen;
    document.querySelector(".workspace-main").inert = small.matches && mobileOpen;
    toggle.setAttribute("aria-expanded", String(small.matches ? mobileOpen : !collapsed));
  }
  function closeMenu() {
    mobileOpen = false;
    updateSidebar();
    toggle.focus();
  }
  document.querySelectorAll("[data-sidebar]").forEach(el => el.addEventListener("click", () => {
    if (small.matches && mobileOpen) return closeMenu();
    if (small.matches) mobileOpen = true;
    else collapsed = !collapsed;
    updateSidebar();
    if (small.matches) sidebar.querySelector(".mobile-close").focus();
  }));
  small.addEventListener("change", () => { mobileOpen = false; updateSidebar(); });
  updateSidebar();
  const account = document.querySelector(".account");
  document.addEventListener("pointerdown", e => {
    if (!account.contains(e.target)) account.open = false;
  });
  document.addEventListener("keydown", e => {
    if (e.key !== "Escape") return;
    if (mobileOpen) closeMenu();
    if (account.open) { account.open = false; account.querySelector("summary").focus(); }
  });
  window.addEventListener("pageshow", event => { if (event.persisted) location.reload(); });
  const dates = new Intl.DateTimeFormat(undefined, {dateStyle:"medium", timeStyle:"short"});
  for (const el of document.querySelectorAll("time[datetime]")) el.textContent = dates.format(new Date(el.dateTime));
}
