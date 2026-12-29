const state = {
  width: 1920,
  height: 1080,
  template: null,
  templates: [],
  labelOverrides: {},
  labelsVisible: {}
};
const $ = (id) => document.getElementById(id);
const LABEL_STORAGE_KEY = "textframe-studio-labels-v1";

function loadLabelState() {
  try {
    const saved = JSON.parse(localStorage.getItem(LABEL_STORAGE_KEY) || "{}");
    state.labelOverrides = saved.overrides || {};
    state.labelsVisible = saved.visible || {};
  } catch {
    state.labelOverrides = {};
    state.labelsVisible = {};
  }
}

function persistLabelState() {
  localStorage.setItem(LABEL_STORAGE_KEY, JSON.stringify({
    overrides: state.labelOverrides,
    visible: state.labelsVisible
  }));
}

function escapeHtml(value) {
  return String(value).replace(/[&<>"']/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[char]);
}

let toastTimer;
function showToast(message, isError = false) {
  const toast = $("toast");
  toast.textContent = message;
  toast.classList.toggle("error", isError);
  toast.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { toast.hidden = true; }, isError ? 9000 : 7000);
}

function templateHtml(template) {
  let html = template.html
    .replaceAll("{{title}}", escapeHtml($("title").value.trim()))
    .replaceAll("{{body}}", escapeHtml($("body").value.trim()));

  const labels = normalizeTemplateLabels(template);
  labels.forEach((slot) => {
    const value = state.labelsVisible[template.id] === false
      ? ""
      : (state.labelOverrides[template.id]?.[slot.id] ?? slot.default ?? slot.id);
    html = html.replaceAll(`{{label:${slot.id}}}`, escapeHtml(value));
  });

  // Custom templates can omit label metadata; infer sensible defaults from placeholders.
  html = html.replace(/\{\{label:([a-zA-Z0-9_-]+)\}\}/g, (_, slotId) => {
    const value = state.labelsVisible[template.id] === false
      ? ""
      : (state.labelOverrides[template.id]?.[slotId] ?? slotId.replace(/[-_]/g, " ").toUpperCase());
    return escapeHtml(value);
  });
  return html;
}

function normalizeTemplateLabels(template) {
  if (Array.isArray(template.labels)) return template.labels;
  const ids = [...template.html.matchAll(/\{\{label:([a-zA-Z0-9_-]+)\}\}/g)].map((match) => match[1]);
  return [...new Set(ids)].map((id) => ({
    id,
    name: id.replace(/[-_]/g, " ").replace(/\b\w/g, (char) => char.toUpperCase()),
    default: id.replace(/[-_]/g, " ").toUpperCase()
  }));
}

function renderLabelControls() {
  const template = state.template;
  const container = $("templateLabelInputs");
  container.replaceChildren();
  const labels = normalizeTemplateLabels(template);
  const visible = state.labelsVisible[template.id] !== false;
  $("showTemplateLabels").checked = visible;
  $("labelSummary").textContent = labels.length
    ? `${labels.length} editable slot${labels.length === 1 ? "" : "s"}`
    : "No extra labels";
  $("templateLabelsSection").open = labels.length > 0;

  labels.forEach((slot) => {
    const label = document.createElement("label");
    label.textContent = slot.name || slot.id;
    const input = document.createElement("input");
    input.type = "text";
    input.dataset.labelId = slot.id;
    input.value = state.labelOverrides[template.id]?.[slot.id] ?? slot.default ?? "";
    input.maxLength = 160;
    input.addEventListener("input", () => {
      state.labelOverrides[template.id] ||= {};
      state.labelOverrides[template.id][slot.id] = input.value;
      persistLabelState();
      renderPreview();
    });
    label.append(input);
    container.append(label);
  });
}

function variables() {
  return {
    "--font": $("fontFamily").value,
    "--text": $("textColor").value,
    "--background": $("backgroundColor").value,
    "--align": $("alignment").value,
    "--padding": `${$("padding").value}px`
  };
}

function applyVariables(root) {
  Object.entries(variables()).forEach(([key, value]) => root.style.setProperty(key, value));
  root.style.fontSize = `${$("fontSize").value}px`;
  root.style.width = `${state.width}px`;
  root.style.height = `${state.height}px`;
  root.style.textAlign = $("alignment").value;
}

function renderPreview() {
  const frame = $("previewFrame");
  frame.replaceChildren();
  frame.innerHTML = templateHtml(state.template);
  applyVariables(frame);

  const style = document.createElement("style");
  style.textContent = state.template.css;
  frame.append(style);

  const stage = $("previewStage");
  const scale = Math.min((stage.clientWidth - 64) / state.width, (stage.clientHeight - 64) / state.height);
  frame.style.transform = `scale(${Math.max(.05, scale)})`;
  frame.style.margin = `${-state.height * (1 - scale) / 2}px ${-state.width * (1 - scale) / 2}px`;
  $("dimensionBadge").textContent = `${state.width} × ${state.height}`;
  $("exportSize").textContent = `${state.width} × ${state.height}`;
  $("aspectBadge").textContent = `${(state.width / state.height).toFixed(2)}:1`;
}

function renderTemplateGrid() {
  const grid = $("templateGrid");
  grid.replaceChildren();
  state.templates.forEach((template) => {
    const card = document.createElement("button");
    card.type = "button";
    card.className = `template-card${template.id === state.template.id ? " active" : ""}`;
    card.dataset.id = template.id;
    card.innerHTML = '<div class="template-thumb"></div><strong></strong><small>CSS template</small>';
    card.querySelector("strong").textContent = template.name;
    card.addEventListener("click", () => {
      state.template = template;
      renderTemplateGrid();
      renderLabelControls();
      renderPreview();
    });
    grid.append(card);
  });
}

async function loadTemplates() {
  loadLabelState();
  const response = await fetch("/api/templates");
  state.templates = await response.json();
  state.template = state.templates.find((item) => item.id === "minimal-dark") || state.templates[0];
  renderTemplateGrid();
  renderLabelControls();
  renderPreview();
}

function updateSize() {
  const preset = $("sizePreset").value;
  if (preset !== "custom") {
    [state.width, state.height] = preset.split("x").map(Number);
    $("width").value = state.width;
    $("height").value = state.height;
  } else {
    state.width = Math.max(320, Math.min(4096, Number($("width").value) || 1920));
    state.height = Math.max(320, Math.min(4096, Number($("height").value) || 1080));
  }
  renderPreview();
}

async function exportPng() {
  const canvasPixels = state.width * state.height;
  if (canvasPixels > 12_000_000 && !window.confirm(
    `This ${state.width} × ${state.height} canvas is close to the renderer's memory limit. Continue exporting?`
  )) {
    return;
  }

  const button = $("exportButton");
  button.disabled = true;
  button.firstChild.textContent = "Rendering… ";
  const exportFrame = document.createElement("div");
  exportFrame.style.cssText = `position:fixed;left:-10000px;top:0;width:${state.width}px;height:${state.height}px;overflow:hidden;background:#000;`;
  exportFrame.innerHTML = templateHtml(state.template);
  applyVariables(exportFrame);
  const style = document.createElement("style");
  style.textContent = state.template.css;
  exportFrame.append(style);
  document.body.append(exportFrame);

  try {
    const canvas = await html2canvas(exportFrame, {
      width: state.width,
      height: state.height,
      scale: 1,
      backgroundColor: null,
      useCORS: true,
      logging: false,
      windowWidth: state.width,
      windowHeight: state.height
    });
    const response = await fetch("/api/export", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        data_url: canvas.toDataURL("image/png"),
        width: state.width,
        height: state.height,
        template_id: state.template.id,
        prefix: "textframe",
        output_directory: $("outputDirectory").value.trim() || null,
        save_as: $("saveAsDialog").checked
      })
    });
    const result = await response.json();
    if (!response.ok) {
      throw new Error(result.error || "Export failed.");
    }
    const locationMessage = result.fallback_used
      ? "Save As unavailable; saved to fallback folder"
      : result.save_as_dialog
        ? "Saved using Save As"
        : result.custom_directory
          ? "Saved to custom folder"
          : "Saved to project exports folder";
    showToast(`${locationMessage}: ${result.path}`);
  } catch (error) {
    showToast(error.message || "The PNG could not be exported.", true);
  } finally {
    exportFrame.remove();
    button.disabled = false;
    button.firstChild.textContent = "Export PNG ";
  }
}

async function openExportsFolder() {
  try {
    const response = await fetch("/api/open-exports", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ output_directory: $("outputDirectory").value.trim() || null })
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "Could not open exports folder.");
    showToast(`Opened: ${result.path}`);
  } catch (error) {
    showToast(error.message || "Could not open exports folder.", true);
  }
}

async function saveTemplate() {
  const error = $("modalError");
  error.hidden = true;
  let labels = [];
  const labelsText = $("newTemplateLabels").value.trim();
  try {
    if (labelsText) labels = JSON.parse(labelsText);
  } catch {
    error.textContent = "Label slots must contain valid JSON.";
    error.hidden = false;
    return;
  }
  const payload = {
    name: $("newTemplateName").value,
    html: $("newTemplateHtml").value,
    css: $("newTemplateCss").value,
    labels
  };
  const response = await fetch("/api/templates", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
  const data = await response.json();
  if (!response.ok) {
    error.textContent = data.error || "Could not save template.";
    error.hidden = false;
    return;
  }
  state.templates.push(data);
  state.template = data;
  $("templateModal").hidden = true;
  renderTemplateGrid();
  renderLabelControls();
  renderPreview();
  $("newTemplateName").value = "";
  $("newTemplateHtml").value = "";
  $("newTemplateCss").value = "";
  $("newTemplateLabels").value = "";
}

document.querySelectorAll("input,textarea,select").forEach((control) => control.addEventListener("input", () => {
  if (control.id === "width" || control.id === "height") updateSize();
  else renderPreview();
}));
$("sizePreset").addEventListener("change", updateSize);
$("exportButton").addEventListener("click", exportPng);
$("openExportsButton").addEventListener("click", openExportsFolder);
$("addTemplate").addEventListener("click", () => { $("templateModal").hidden = false; });
$("closeModal").addEventListener("click", () => { $("templateModal").hidden = true; });
$("saveTemplate").addEventListener("click", saveTemplate);
$("showTemplateLabels").addEventListener("change", () => {
  state.labelsVisible[state.template.id] = $("showTemplateLabels").checked;
  persistLabelState();
  renderPreview();
});
$("resetLabels").addEventListener("click", () => {
  delete state.labelOverrides[state.template.id];
  state.labelsVisible[state.template.id] = true;
  persistLabelState();
  renderLabelControls();
  renderPreview();
  showToast("Template labels reset to defaults.");
});
$("templateModal").addEventListener("click", (event) => { if (event.target === $("templateModal")) $("templateModal").hidden = true; });
window.addEventListener("resize", renderPreview);
loadTemplates();
