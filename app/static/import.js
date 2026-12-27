"use strict";

const form = document.getElementById("import-form");
const text = document.getElementById("import-text");
const file = document.getElementById("import-file");
const status = document.getElementById("import-status");

file.addEventListener("change", async () => {
  const selected = file.files && file.files[0];
  if (!selected) return;
  if (!selected.name.toLowerCase().endsWith(".csv")) {
    status.textContent = "Choose a CSV file.";
    status.classList.add("error");
    return;
  }
  text.value = await selected.text();
  status.textContent = selected.name + " loaded.";
  status.classList.remove("error");
});

async function request(path, method, data) {
  const response = await fetch("/api/workspace/" + path, {
    method,
    credentials: "same-origin",
    headers: {
      "Content-Type": "application/json",
      "X-Workspace-Request": "1",
    },
    body: method === "GET" ? undefined : JSON.stringify(data || {}),
  });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(payload.detail || "The import could not be completed.");
  return payload;
}

form.addEventListener("submit", async event => {
  event.preventDefault();
  if (!text.value.trim()) {
    status.textContent = "Enter at least one email, company, or domain.";
    status.classList.add("error");
    return;
  }
  const submit = form.querySelector("button[type=submit]");
  submit.disabled = true;
  status.classList.remove("error");
  status.textContent = "Importing and checking evidence…";
  try {
    const result = await request("import", "POST", {text: text.value});
    status.textContent = result.count + " source" + (result.count === 1 ? "" : "s") + " imported.";
    location.reload();
  } catch (error) {
    status.textContent = error.message;
    status.classList.add("error");
  } finally {
    submit.disabled = false;
  }
});

document.addEventListener("click", async event => {
  const save = event.target.closest("[data-save-import]");
  if (save) {
    save.disabled = true;
    try {
      await request(
        "imports/" + encodeURIComponent(save.dataset.saveImport) + "/save",
        "POST",
        {index: Number(save.dataset.index)},
      );
      save.textContent = "Saved";
    } catch (error) {
      status.textContent = error.message;
      status.classList.add("error");
      save.disabled = false;
    }
    return;
  }
  const remove = event.target.closest("[data-delete-import]");
  if (remove) {
    remove.disabled = true;
    try {
      await request("imports/" + encodeURIComponent(remove.dataset.deleteImport), "DELETE");
      location.reload();
    } catch (error) {
      status.textContent = error.message;
      status.classList.add("error");
      remove.disabled = false;
    }
  }
});
