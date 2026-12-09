"use strict";
// Also correct pages from a still-running server's cached older template.
// no-referrer makes native form POSTs send Origin: null; same-origin keeps
// valid saves working while hiding referrers from external destinations.
let formReferrerPolicy = document.querySelector('meta[name="referrer"]');
if (!formReferrerPolicy) {
  formReferrerPolicy = document.createElement("meta");
  formReferrerPolicy.name = "referrer";
  formReferrerPolicy.content = "same-origin";
  document.head.appendChild(formReferrerPolicy);
} else {
  formReferrerPolicy.content = "same-origin";
}
let submitting = false;
const form = document.querySelector("#approval-form");
let updateSelectionSummary = () => {};
if (form && document.body.dataset.status === "pending") {
  const allBoxes = [...form.querySelectorAll('input[name="selected"]')];
  const boxes = allBoxes.filter(box => box.dataset.locked !== "true");
  const inputs = [...form.querySelectorAll(".email-input")];
  const button = document.querySelector("#send-button");
  const emailProbe = document.createElement("input");
  emailProbe.type = "email";
  const addressState = input => {
    const addresses = input.value.split(";").map(value => value.trim()).filter(Boolean);
    const invalid = /[\r\n]/.test(input.value) || (input.dataset.virtual === "true" && addresses.length > 1) || addresses.some(address => {
      emailProbe.value = address;
      return !emailProbe.checkValidity();
    });
    return {invalid, missing: !addresses.length};
  };
  updateSelectionSummary = () => {
    const chosen = boxes.filter(box => box.checked);
    const hidden = chosen.filter(box => box.closest(".recipient-row").hidden).length;
    const hiddenSummary = hidden ? ` (${hidden} durch Filter ausgeblendet)` : "";
    document.querySelector("#selection-summary").textContent = `${chosen.length} von ${allBoxes.length} Berichten ausgewählt${hiddenSummary}`;
  };
  const update = () => {
    inputs.forEach(input => {
      const state = addressState(input);
      input.setCustomValidity(state.invalid ? "Bitte gültige E-Mail-Adressen eingeben; mehrere mit Semikolon trennen. Virtuelle Einheiten benötigen eine Adresse." : "");
      const row = input.closest(".recipient-row");
      const box = row.querySelector('input[name="selected"]');
      if (box.dataset.locked === "true") return;
      box.disabled = state.invalid || (state.missing && row.dataset.demo !== "true");
      if (box.disabled) box.checked = false;
      const badge = row.querySelector("[data-address-status]");
      if (badge) {
        const unavailable = state.invalid || (state.missing && row.dataset.demo !== "true");
        badge.className = "badge " + (unavailable ? "blocked-badge" : box.dataset.noData === "true" ? "alert-badge" : "eligible-badge");
        badge.textContent = state.invalid ? "Ungültige Empfängeradresse" : unavailable ? "Empfängeradresse fehlt" : box.dataset.noData === "true" ? "Keine Daten · nur mit manueller Auswahl" : "Für Versand geeignet";
      }
    });
    const chosen = boxes.filter(box => box.checked);
    const overrides = chosen.filter(box => box.dataset.noData === "true").length;
    updateSelectionSummary();
    const recommendedCount = document.querySelector("#recommended-count");
    if (recommendedCount) recommendedCount.textContent = boxes.filter(box => !box.disabled && box.dataset.noData !== "true").length;
    const note = document.querySelector("#override-summary");
    note.hidden = !overrides;
    note.textContent = `${overrides} ausgewählte Berichte haben weder aktuell noch im Vorjahr Antworten und werden trotzdem versendet.`;
    const edited = inputs.some(input => input.value !== input.dataset.original);
    button.textContent = chosen.length ? `${chosen.length} ${chosen.length === 1 ? "Mail" : "Mails"} senden & Liste abschließen` : edited ? "Adressen speichern & ohne Versand abschließen" : "Ohne Versand abschließen";
  };
  inputs.forEach(input => input.addEventListener("input", update));
  boxes.forEach(box => box.addEventListener("change", update));
  document.querySelector("#select-recommended").addEventListener("click", () => {
    boxes.forEach(box => {
      if (!box.closest(".recipient-row").hidden && !box.disabled && box.dataset.noData !== "true") box.checked = true;
    });
    update();
  });
  document.querySelector("#clear-selection").addEventListener("click", () => {
    boxes.forEach(box => { box.checked = false; });
    update();
  });
  form.addEventListener("submit", () => {
    submitting = true;
    button.disabled = true;
    button.textContent = "Freigabe wird verarbeitet …";
  });
  update();
}
const search = document.querySelector("#search");
if (form && search) {
  const tableBody = form.querySelector(".recipient-table tbody");
  const rows = [...tableBody.rows];
  const pipelineFilter = document.querySelector("#pipeline-filter");
  const percent = (row, key) => row.dataset[key] === "" ? null : Number(row.dataset[key]);

  const applyFilters = () => {
    const query = search.value.trim().toLocaleLowerCase("de");
    const pipeline = pipelineFilter?.value ?? "";
    let visible = 0;
    rows.forEach(row => {
      const address = row.querySelector(".email-input").value.toLocaleLowerCase("de");
      row.hidden = (pipeline !== "" && row.dataset.pipeline !== pipeline)
        || !(row.dataset.search + " " + address).includes(query);
      if (!row.hidden) visible++;
    });
    document.querySelector("#visible-count").textContent = `${visible} von ${rows.length} Einträgen`;
    document.querySelector("#no-matches").hidden = visible !== 0;
    updateSelectionSummary();
  };
  search.addEventListener("input", applyFilters);
  pipelineFilter?.addEventListener("change", applyFilters);
  form.addEventListener("input", event => {
    if (search.value && event.target.matches(".email-input")) applyFilters();
  });
  form.addEventListener("invalid", event => {
    if (!event.target.closest(".recipient-row")?.hidden) return;
    search.value = "";
    if (pipelineFilter) pipelineFilter.value = "";
    applyFilters();
  }, true);

  const sortButtons = [...form.querySelectorAll("[data-sort]")];
  let sortKey;
  let ascending;
  sortButtons.forEach(button => button.addEventListener("click", () => {
    const key = button.dataset.sort;
    ascending = key === sortKey ? !ascending : key === "pipeline";
    sortKey = key;
    const order = ascending ? 1 : -1;
    const sorted = [...rows].sort((a, b) => {
      if (key === "pipeline") return order * a.dataset.pipeline.localeCompare(b.dataset.pipeline, "de");
      const left = percent(a, key);
      const right = percent(b, key);
      if (left === null || right === null) return left === right ? 0 : left === null ? 1 : -1;
      return order * (left - right);
    });
    sorted.forEach(row => tableBody.appendChild(row));
    sortButtons.forEach(control => {
      const header = control.closest("th");
      const active = control === button;
      if (active) header.setAttribute("aria-sort", ascending ? "ascending" : "descending");
      else header.removeAttribute("aria-sort");
      control.querySelector(".sort-indicator").textContent = active ? (ascending ? "↑" : "↓") : "↕";
    });
  }));
  applyFilters();
}
setInterval(async () => {
  if (submitting) return;
  try {
    const response = await fetch("/api/state", {cache: "no-store"});
    if (!response.ok) return;
    const state = await response.json();
    if (state.id !== document.body.dataset.batch || state.status !== document.body.dataset.status) location.reload();
  } catch (_) { /* A temporary network interruption keeps the current selection. */ }
}, 10000);
