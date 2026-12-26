const ZOOM_STEPS = [1, 1.5, 2, 2.5];

const SVG_ICONS = {
  copy: `<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="9" y="9" width="13" height="13" rx="2" ry="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>`,
  check: `<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="20 6 9 17 4 12"/></svg>`,
  chevronRight: `<svg class="compact-chevron" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="9 18 15 12 9 6"/></svg>`,
};

const PLATE_COLOR_MAP = {
  blanco: "#ffffff",
  blanca: "#ffffff",
  amarillo: "#facc15",
  amarilla: "#facc15",
  azul: "#38bdf8",
  rojo: "#dc2626",
  roja: "#dc2626",
  verde: "#15803d",
  naranja: "#f97316",
  negro: "#181a1f",
  negra: "#181a1f",
};

const PLATE_INK_MAP = {
  negro: "#181a1f",
  blanco: "#ffffff",
  rojo: "#b91c1c",
  azul: "#1d4ed8",
};

const state = {
  singleFile: null,
  singleOriginalUrl: null,
  singleResult: null,
  singleRequestSeq: 0,
  viewMode: "interactive", // "interactive" | "annotated" | "original"
  zoomLevel: 1,
  baseCanvasScale: 1,
  selectedPlateIndex: 0,
  hoveredPlateIndex: null,
  inspectorFilter: "all", // "all" | "valid" | "special"
  inspectorQuery: "",
  batchResult: null,
  videoResult: null,
  historyRows: [],
  historyQuery: "",
  dragDepth: 0,
};

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => Array.from(document.querySelectorAll(sel));

function showToast(message) {
  const toast = $("#toast");
  toast.textContent = message;
  toast.classList.remove("hidden");
  clearTimeout(showToast._timer);
  showToast._timer = setTimeout(() => toast.classList.add("hidden"), 2200);
}

function escapeHtml(str) {
  return String(str ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function pct(val) {
  return `${Math.round((Number(val) || 0) * 100)}%`;
}

async function copyTextToClipboard(text) {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch (_) {}
  try {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    document.execCommand("copy");
    ta.remove();
    return true;
  } catch (_) {
    return false;
  }
}

function flashCopiedButton(btn, copiedLabel = "Copiado") {
  if (!btn) return;
  if (!btn.dataset.origHtml) {
    btn.dataset.origHtml = btn.innerHTML;
  }
  const iconOnly = !btn.querySelector("span") && btn.classList.contains("icon-action-btn");
  btn.classList.add("copied");
  btn.innerHTML = iconOnly
    ? SVG_ICONS.check
    : `${SVG_ICONS.check}<span>${escapeHtml(copiedLabel)}</span>`;
  clearTimeout(btn._copyTimer);
  btn._copyTimer = setTimeout(() => {
    btn.classList.remove("copied");
    if (btn.dataset.origHtml) btn.innerHTML = btn.dataset.origHtml;
  }, 1400);
}

function getInferenceParams() {
  return {
    min_confidence: Number($("#conf-threshold").value),
    apply_peru_correction: $("#apply-peru-fix").checked,
  };
}

// --- Miniature Peruvian Plate Color Swatch (18x11px) ---
function parsePlateVisualColors(visualColor) {
  const raw = String(visualColor || "").trim();
  if (!raw) return null;

  const parts = raw
    .split("·")
    .map((p) => p.trim().toLowerCase())
    .filter(Boolean);

  if (!parts.length) return null;

  const bgKey = parts[0].split(/\s+/)[0];
  const bg = PLATE_COLOR_MAP[bgKey] || "#f0f0ed";
  let stripe = null;
  let ink = "#181a1f";

  for (let i = 1; i < parts.length; i += 1) {
    const seg = parts[i];
    if (seg.startsWith("franja ")) {
      const colorWord = seg.slice(7).trim().split(/\s+/)[0];
      stripe = PLATE_COLOR_MAP[colorWord] || null;
    } else if (seg.startsWith("texto ")) {
      const colorWord = seg.slice(6).trim().split(/\s+/)[0];
      ink = PLATE_INK_MAP[colorWord] || "#181a1f";
    }
  }

  return { bg, stripe, ink };
}

function renderPlateSwatch(visualColor) {
  const parsed = parsePlateVisualColors(visualColor);
  if (!parsed) return "";
  const styleParts = [`--sw-bg:${parsed.bg}`, `--sw-ink:${parsed.ink}`];
  if (parsed.stripe) styleParts.push(`--sw-stripe:${parsed.stripe}`);
  const cls = parsed.stripe ? "plate-swatch" : "plate-swatch no-stripe";
  const stripeHtml = parsed.stripe ? `<span class="plate-swatch-stripe"></span>` : "";
  return `<span class="${cls}" style="${styleParts.join(";")}" title="${escapeHtml(visualColor)}" aria-hidden="true">${stripeHtml}<span class="plate-swatch-ink"></span></span>`;
}

function shortCategoryLabel(category) {
  const text = String(category || "").trim();
  if (!text) return "—";
  return text.replace(/\s*\([^)]*\)\s*/g, " ").replace(/\s+/g, " ").trim();
}

// --- Navigation Tabs ---
function activateTab(target) {
  $$(".nav-tab").forEach((b) => {
    const isActive = b.dataset.tab === target;
    b.classList.toggle("active", isActive);
    b.setAttribute("aria-selected", String(isActive));
  });
  $$(".view").forEach((panel) => {
    panel.classList.toggle("active", panel.id === `tab-${target}`);
  });
  if (target === "history") {
    loadHistory();
  } else if (target === "single" && state.singleFile) {
    requestAnimationFrame(() => updateCanvasLayout(true));
  }
}

$$(".nav-tab").forEach((btn) => {
  btn.addEventListener("click", () => activateTab(btn.dataset.tab));
});

// --- Inspector Parameters (Auto-Rerun on Release / Toggle) ---
function syncSliderVisual() {
  const slider = $("#conf-threshold");
  if (!slider) return;
  const min = Number(slider.min || 0);
  const max = Number(slider.max || 1);
  const val = Number(slider.value || 0);
  const pctVal = max > min ? ((val - min) / (max - min)) * 100 : 0;
  slider.style.setProperty("--slider-pct", `${pctVal.toFixed(2)}%`);
  $("#conf-value").textContent = val.toFixed(2);
}

$("#conf-threshold").addEventListener("input", syncSliderVisual);

$("#conf-threshold").addEventListener("change", () => {
  syncSliderVisual();
  if (state.singleFile) analyzeSingleImage(state.singleFile);
});

$("#apply-peru-fix").addEventListener("change", () => {
  if (state.singleFile) analyzeSingleImage(state.singleFile);
});

$("#btn-rerun-single").addEventListener("click", () => {
  if (state.singleFile) analyzeSingleImage(state.singleFile);
});

// --- Health Check ---
async function checkHealth() {
  const chip = $("#engine-status");
  const textEl = chip.querySelector(".engine-text");
  try {
    const res = await fetch("/api/health");
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    chip.classList.remove("loading", "error");
    chip.classList.add("ready");
    textEl.textContent = data.engine_loaded ? "Motor ONNX activo" : "Listo";
    const metaText = `${data.detector_model} · ${data.ocr_model}`;
    const metaEl = $("#model-meta");
    metaEl.textContent = metaText;
    metaEl.title = metaText;
  } catch (_) {
    chip.classList.remove("loading", "ready");
    chip.classList.add("error");
    textEl.textContent = "Sin conexión";
  }
}

// --- Dropzone helper ---
function setupDropzone(dropzoneEl, inputEl, triggerBtns, onFiles) {
  triggerBtns.forEach((btn) => {
    if (!btn) return;
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      inputEl.click();
    });
  });

  dropzoneEl.addEventListener("click", () => inputEl.click());
  dropzoneEl.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      inputEl.click();
    }
  });

  inputEl.addEventListener("change", () => {
    if (inputEl.files?.length) {
      onFiles(Array.from(inputEl.files));
      inputEl.value = "";
    }
  });

  ["dragenter", "dragover"].forEach((evt) => {
    dropzoneEl.addEventListener(evt, (e) => {
      e.preventDefault();
      dropzoneEl.classList.add("dragover");
    });
  });

  ["dragleave", "drop"].forEach((evt) => {
    dropzoneEl.addEventListener(evt, (e) => {
      e.preventDefault();
      dropzoneEl.classList.remove("dragover");
    });
  });

  dropzoneEl.addEventListener("drop", (e) => {
    const files = Array.from(e.dataTransfer?.files || []);
    if (files.length) onFiles(files);
  });
}

// --- Window-Wide Drag-and-Drop Overlay ---
function hideGlobalDropOverlay() {
  state.dragDepth = 0;
  $("#global-drop-overlay").classList.add("hidden");
}

function updateGlobalDropCopy() {
  const activeView = $(".view.active")?.id;
  const titleEl = $("#global-drop-title");
  const subEl = $("#global-drop-sub");
  if (activeView === "tab-batch") {
    titleEl.textContent = "Suelta las imágenes para analizar en lote";
    subEl.textContent = "Hasta 50 imágenes con los parámetros activos";
  } else if (activeView === "tab-video") {
    titleEl.textContent = "Suelta el video para consolidar lecturas";
    subEl.textContent = "MP4, AVI, MOV o MKV con votación multi-frame";
  } else {
    titleEl.textContent = "Suelta la imagen para analizar";
    subEl.textContent = "Detección YOLO + OCR + perfil visual MTC";
  }
}

window.addEventListener("dragenter", (e) => {
  const hasFiles = Array.from(e.dataTransfer?.types || []).includes("Files");
  if (!hasFiles) return;
  e.preventDefault();
  state.dragDepth += 1;
  updateGlobalDropCopy();
  $("#global-drop-overlay").classList.remove("hidden");
});

window.addEventListener("dragover", (e) => {
  const hasFiles = Array.from(e.dataTransfer?.types || []).includes("Files");
  if (!hasFiles) return;
  e.preventDefault();
});

window.addEventListener("dragleave", () => {
  if (state.dragDepth > 0) state.dragDepth -= 1;
  if (state.dragDepth === 0) {
    $("#global-drop-overlay").classList.add("hidden");
  }
});

window.addEventListener("dragend", hideGlobalDropOverlay);

window.addEventListener("drop", (e) => {
  const files = Array.from(e.dataTransfer?.files || []);
  hideGlobalDropOverlay();
  if (!files.length) return;

  // Let inner dropzones handle drops that landed directly on them without double-firing
  const inLocalDropzone = e.target?.closest?.("#single-dropzone, #batch-dropzone, #video-dropzone");
  if (inLocalDropzone) return;

  e.preventDefault();

  const activeView = $(".view.active")?.id;
  if (activeView === "tab-batch") {
    const imgs = files.filter((f) => f.type.startsWith("image/"));
    if (imgs.length) analyzeBatchImages(imgs);
  } else if (activeView === "tab-video") {
    const vid = files.find((f) => f.type.startsWith("video/")) || files[0];
    if (vid) analyzeVideo(vid);
  } else {
    const img = files.find((f) => f.type.startsWith("image/")) || files[0];
    if (img) {
      if (activeView !== "tab-single") activateTab("single");
      analyzeSingleImage(img);
    }
  }
});

// Paste from clipboard (Ctrl+V)
window.addEventListener("paste", (e) => {
  const activeView = $(".view.active")?.id;
  if (activeView !== "tab-single") return;
  const items = Array.from(e.clipboardData?.items || []);
  const imgItem = items.find((item) => item.type.startsWith("image/"));
  if (imgItem) {
    const file = imgItem.getAsFile();
    if (file) {
      const named = new File([file], `captura_${Date.now()}.png`, { type: file.type });
      analyzeSingleImage(named);
    }
  }
});

// --- Canvas Sizing, Zoom & Interactive SVG Overlay ---
function updateZoomControls() {
  const zoomResetBtn = $("#btn-zoom-reset");
  const zoomOutBtn = $("#btn-zoom-out");
  const zoomInBtn = $("#btn-zoom-in");
  if (!zoomResetBtn || !zoomOutBtn || !zoomInBtn) return;

  zoomResetBtn.textContent = state.zoomLevel === 1 ? "Ajustar" : `${Math.round(state.zoomLevel * 100)}%`;
  zoomOutBtn.disabled = state.zoomLevel <= ZOOM_STEPS[0];
  zoomInBtn.disabled = state.zoomLevel >= ZOOM_STEPS[ZOOM_STEPS.length - 1];
}

function setZoomLevel(nextZoom) {
  const clamped = Math.max(ZOOM_STEPS[0], Math.min(ZOOM_STEPS[ZOOM_STEPS.length - 1], nextZoom));
  state.zoomLevel = clamped;
  updateZoomControls();
  updateCanvasLayout(false);
}

function stepZoom(direction) {
  const curIdx = ZOOM_STEPS.findIndex((z) => z >= state.zoomLevel - 0.01);
  const baseIdx = curIdx === -1 ? 0 : curIdx;
  const nextIdx = Math.max(0, Math.min(ZOOM_STEPS.length - 1, baseIdx + direction));
  setZoomLevel(ZOOM_STEPS[nextIdx]);
}

function updateCanvasLayout(rerenderSvg = false) {
  const scrollArea = $("#canvas-scroll-area");
  const frame = $("#canvas-media-frame");
  const img = $("#single-preview-img");
  if (!scrollArea || !frame || !img) return;
  if (scrollArea.clientWidth === 0 || scrollArea.clientHeight === 0) return;

  const natW = state.singleResult?.image_width || img.naturalWidth;
  const natH = state.singleResult?.image_height || img.naturalHeight;
  if (!natW || !natH) return;

  const pad = 36;
  const availW = Math.max(120, scrollArea.clientWidth - pad);
  const availH = Math.max(120, scrollArea.clientHeight - pad);

  const prevBase = state.baseCanvasScale;
  const baseScale = Math.min(availW / natW, availH / natH, 2.0);
  state.baseCanvasScale = baseScale;

  const effectiveScale = baseScale * state.zoomLevel;
  const targetW = Math.max(1, Math.round(natW * effectiveScale));
  const targetH = Math.max(1, Math.round(natH * effectiveScale));

  frame.style.width = `${targetW}px`;
  frame.style.height = `${targetH}px`;

  if (rerenderSvg || Math.abs(prevBase - baseScale) > 0.02) {
    if (state.singleResult) renderSvgOverlay(state.singleResult);
  }
}

function isCompactSvgPills(data) {
  if (!data?.plates?.length) return false;
  const pxScale = Math.max(0.22, state.baseCanvasScale || 0.75);
  return data.plates.length >= 6 && data.image_width * pxScale < 520;
}

function rectsOverlap(a, b) {
  return !(a.x2 <= b.x1 || a.x1 >= b.x2 || a.y2 <= b.y1 || a.y1 >= b.y2);
}

function renderSvgOverlay(data) {
  const svg = $("#single-svg-overlay");
  if (!svg) return;

  if (!data || !data.plates?.length || state.viewMode !== "interactive") {
    svg.innerHTML = "";
    svg.classList.add("hidden");
    return;
  }

  const imgW = data.image_width;
  const imgH = data.image_height;
  svg.setAttribute("viewBox", `0 0 ${imgW} ${imgH}`);
  svg.setAttribute("preserveAspectRatio", "xMidYMid meet");
  svg.classList.remove("hidden");

  const pxScale = Math.max(0.22, state.baseCanvasScale || 0.75);
  const dense = data.plates.length >= 6;
  const compactMobilePills = isCompactSvgPills(data);
  const fontSize = (compactMobilePills ? 9.5 : dense ? 10 : 11) / pxScale;
  const padX = (compactMobilePills ? 3.5 : dense ? 4.5 : 5.5) / pxScale;
  const pillH = (compactMobilePills ? 14 : dense ? 16 : 18) / pxScale;
  const gap = (compactMobilePills ? 2 : 3) / pxScale;
  const radius = 3.5 / pxScale;
  const charW = fontSize * 0.62;

  const plateBoxes = data.plates.map((p) => ({
    x1: p.bbox.x1,
    y1: p.bbox.y1,
    x2: p.bbox.x2,
    y2: p.bbox.y2,
  }));
  const placedPills = [];

  const groupsHtml = data.plates
    .map((plate, idx) => {
      const { x1, y1, width, height, y2 } = plate.bbox;
      const showCompactOnly = compactMobilePills && idx !== state.selectedPlateIndex;
      const label = showCompactOnly ? `#${idx + 1}` : `#${idx + 1} ${plate.plate || "—"}`;
      const pillW = Math.min(imgW - 4 / pxScale, label.length * charW + padX * 2);

      const clampX = (x) => Math.max(2 / pxScale, Math.min(imgW - pillW - 2 / pxScale, x));
      const candidates = [
        { x: clampX(x1), y: y1 - pillH - gap, penalty: 0 }, // above-left
        { x: clampX(x1), y: y2 + gap, penalty: 0.5 }, // below-left
        { x: clampX(x1 + width - pillW), y: y1 - pillH - gap, penalty: 0.5 }, // above-right
        { x: clampX(x1 + width - pillW), y: y2 + gap, penalty: 1 }, // below-right
        { x: clampX(x1 + 2 / pxScale), y: y1 + 2 / pxScale, penalty: 8 }, // inside top-left (last resort)
      ];

      let chosen = candidates[0];
      let bestScore = Infinity;

      for (const cand of candidates) {
        if (cand.y < 1 / pxScale || cand.y + pillH > imgH - 1 / pxScale) continue;
        const rect = { x1: cand.x, y1: cand.y, x2: cand.x + pillW, y2: cand.y + pillH };
        let score = cand.penalty;
        for (let j = 0; j < plateBoxes.length; j += 1) {
          if (j !== idx && rectsOverlap(rect, plateBoxes[j])) score += 4;
        }
        for (const placed of placedPills) {
          if (rectsOverlap(rect, placed)) score += 6;
        }
        if (score < bestScore) {
          bestScore = score;
          chosen = cand;
          if (score === 0) break;
        }
      }

      if (chosen.y < 1 / pxScale) chosen = { x: clampX(x1), y: Math.min(imgH - pillH - 1 / pxScale, y2 + gap) };
      placedPills.push({ x1: chosen.x, y1: chosen.y, x2: chosen.x + pillW, y2: chosen.y + pillH });

      const validCls = plate.is_valid_peru ? "is-valid" : "is-invalid";
      const textY = chosen.y + pillH * 0.73;

      return `
        <g
          class="svg-plate-box ${validCls}"
          data-index="${idx}"
          tabindex="0"
          role="button"
          aria-label="Placa ${idx + 1}: ${escapeHtml(plate.plate || "—")}"
        >
          <rect class="box-halo" x="${x1}" y="${y1}" width="${width}" height="${height}" rx="${2 / pxScale}" vector-effect="non-scaling-stroke" />
          <rect class="box-rect" x="${x1}" y="${y1}" width="${width}" height="${height}" rx="${2 / pxScale}" vector-effect="non-scaling-stroke" />
          <rect class="box-label-bg" x="${chosen.x.toFixed(1)}" y="${chosen.y.toFixed(1)}" width="${pillW.toFixed(1)}" height="${pillH.toFixed(1)}" rx="${radius.toFixed(1)}" vector-effect="non-scaling-stroke" />
          <text class="box-label-text" x="${(chosen.x + padX).toFixed(1)}" y="${textY.toFixed(1)}" font-size="${fontSize.toFixed(2)}">${escapeHtml(label)}</text>
        </g>
      `;
    })
    .join("");

  svg.innerHTML = groupsHtml;

  // Bind bidirectional hover & click on each SVG box
  svg.querySelectorAll(".svg-plate-box").forEach((g) => {
    const idx = Number(g.dataset.index);
    g.addEventListener("mouseenter", () => setHoveredPlate(idx));
    g.addEventListener("mouseleave", () => setHoveredPlate(null));
    g.addEventListener("click", (e) => {
      e.stopPropagation();
      selectPlate(idx, { scrollInspector: true, clearFilterIfHidden: true });
    });
    g.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        selectPlate(idx, { scrollInspector: true, clearFilterIfHidden: true });
      }
    });
  });

  syncSelectionUI();
  bringSelectedSvgBoxToFront();
}

function setViewMode(mode) {
  state.viewMode = mode;
  $("#btn-view-interactive").classList.toggle("active", mode === "interactive");
  $("#btn-view-annotated").classList.toggle("active", mode === "annotated");
  $("#btn-view-original").classList.toggle("active", mode === "original");

  const img = $("#single-preview-img");
  if (!state.singleResult) {
    if (state.singleOriginalUrl) img.src = state.singleOriginalUrl;
    $("#single-svg-overlay").classList.add("hidden");
    return;
  }

  if (mode === "annotated") {
    img.src = state.singleResult.annotated_image_base64 || state.singleOriginalUrl;
    $("#single-svg-overlay").classList.add("hidden");
  } else if (mode === "original") {
    img.src = state.singleOriginalUrl;
    $("#single-svg-overlay").classList.add("hidden");
  } else {
    img.src = state.singleOriginalUrl;
    renderSvgOverlay(state.singleResult);
  }
}

$("#btn-view-interactive").addEventListener("click", () => setViewMode("interactive"));
$("#btn-view-annotated").addEventListener("click", () => setViewMode("annotated"));
$("#btn-view-original").addEventListener("click", () => setViewMode("original"));

$("#btn-zoom-out").addEventListener("click", () => stepZoom(-1));
$("#btn-zoom-in").addEventListener("click", () => stepZoom(1));
$("#btn-zoom-reset").addEventListener("click", () => setZoomLevel(1));

$("#btn-download-annotated").addEventListener("click", () => {
  if (!state.singleResult) return;
  const dataUri = state.singleResult.annotated_image_base64;
  const baseName = (state.singleResult.filename || "placa").replace(/\.[^.]+$/, "");
  if (dataUri) {
    const a = document.createElement("a");
    a.href = dataUri;
    a.download = `${baseName}_anotada.jpg`;
    a.click();
    showToast("Imagen anotada descargada");
  } else if (state.singleOriginalUrl) {
    const a = document.createElement("a");
    a.href = state.singleOriginalUrl;
    a.download = state.singleResult.filename || "imagen.jpg";
    a.click();
  }
});

$("#single-preview-img").addEventListener("load", () => {
  updateCanvasLayout(true);
});

if (typeof ResizeObserver !== "undefined") {
  const stageObserver = new ResizeObserver(() => {
    if (state.singleFile) updateCanvasLayout(false);
  });
  stageObserver.observe($("#canvas-scroll-area"));
}

// --- Single Image Recognition ---
async function analyzeSingleImage(file) {
  const reqId = ++state.singleRequestSeq;
  const isSameFile = state.singleFile === file && Boolean(state.singleOriginalUrl);
  state.singleFile = file;
  $("#single-error").classList.add("hidden");

  if (!isSameFile) {
    if (state.singleOriginalUrl) URL.revokeObjectURL(state.singleOriginalUrl);
    state.singleOriginalUrl = URL.createObjectURL(file);
    state.viewMode = "interactive";
    state.zoomLevel = 1;
    state.selectedPlateIndex = 0;
    state.inspectorFilter = "all";
    state.inspectorQuery = "";
    $("#inspector-search").value = "";
    $("#btn-clear-search").classList.add("hidden");
  }

  $("#single-dropzone").classList.add("hidden");
  $("#single-stage").classList.remove("hidden");
  $("#single-svg-overlay").innerHTML = "";
  $("#single-svg-overlay").classList.add("hidden");
  $("#single-preview-img").src = state.singleOriginalUrl;
  $("#single-loading-overlay").classList.remove("hidden");
  $("#single-filename").textContent = file.name;
  $("#single-metrics").textContent = "Analizando...";
  $("#btn-change-single").classList.remove("hidden");
  $("#btn-rerun-single").classList.remove("hidden");
  updateZoomControls();

  const params = getInferenceParams();
  const formData = new FormData();
  formData.append("file", file);

  const qs = new URLSearchParams({
    min_confidence: String(params.min_confidence),
    apply_peru_correction: String(params.apply_peru_correction),
    include_annotated: "true",
    include_crops: "true",
  });

  try {
    const res = await fetch(`/api/recognize/image?${qs}`, {
      method: "POST",
      body: formData,
    });
    const data = await res.json();
    if (reqId !== state.singleRequestSeq) return;
    if (!res.ok) throw new Error(data.detail || `Error HTTP ${res.status}`);

    state.singleResult = data;
    state.hoveredPlateIndex = null;
    if (!data.plates.length || state.selectedPlateIndex >= data.plates.length) {
      state.selectedPlateIndex = 0;
    }
    renderSingleResult(data);
    checkHealth();
    loadHistory();
  } catch (err) {
    if (reqId !== state.singleRequestSeq) return;
    $("#single-error").textContent = `Error al analizar la imagen: ${err.message}`;
    $("#single-error").classList.remove("hidden");
    $("#single-metrics").textContent = "";
  } finally {
    if (reqId === state.singleRequestSeq) {
      $("#single-loading-overlay").classList.add("hidden");
    }
  }
}

// --- Master-Detail Inspector Filtering & Rendering ---
function getFilteredPlateEntries() {
  const plates = state.singleResult?.plates || [];
  const q = state.inspectorQuery.trim().toLowerCase();

  return plates
    .map((plate, index) => ({ plate, index }))
    .filter(({ plate }) => {
      if (state.inspectorFilter === "valid" && !plate.is_valid_peru) return false;
      if (state.inspectorFilter === "special" && !plate.special_prefix_detected) return false;
      if (!q) return true;
      const haystack = [
        plate.plate,
        plate.raw_ocr,
        plate.vehicle_category,
        plate.visual_color,
        plate.registry_zone,
        plate.format_code,
      ]
        .filter(Boolean)
        .join(" ")
        .toLowerCase();
      return haystack.includes(q);
    });
}

function updateFilterBar(plates) {
  const bar = $("#inspector-filter-bar");
  const searchWrap = $("#inspector-search-wrap");
  const filterSeg = $("#inspector-filter-segmented");
  const stepper = $("#plate-nav-stepper");
  const copyAllBtn = $("#btn-copy-all");

  const totalCount = plates.length;
  const validCount = plates.filter((p) => p.is_valid_peru).length;
  const specialCount = plates.filter((p) => Boolean(p.special_prefix_detected)).length;

  const showSearch = totalCount >= 4;
  const showFilters = totalCount >= 2 && (specialCount > 0 || validCount < totalCount);

  if (!showFilters && state.inspectorFilter !== "all") {
    state.inspectorFilter = "all";
  }
  if (!showSearch && state.inspectorQuery) {
    state.inspectorQuery = "";
    $("#inspector-search").value = "";
    $("#btn-clear-search").classList.add("hidden");
  }

  searchWrap.classList.toggle("hidden", !showSearch);
  filterSeg.classList.toggle("hidden", !showFilters);
  bar.classList.toggle("hidden", !showSearch && !showFilters);

  stepper.classList.toggle("hidden", totalCount < 2);
  copyAllBtn.classList.toggle("hidden", totalCount < 1);

  if (showFilters) {
    $("#filter-count-all").textContent = String(totalCount);
    $("#filter-count-valid").textContent = String(validCount);
    $("#filter-count-special").textContent = String(specialCount);

    $$(".filter-pill").forEach((pill) => {
      pill.classList.toggle("active", pill.dataset.filter === state.inspectorFilter);
    });
  }
}

function renderExpandedDetectionBody(plate, index, showIndexBadge) {
  const statusTag = plate.is_valid_peru
    ? `<span class="status-label valid">Válida · ${escapeHtml(plate.format_code)}</span>`
    : `<span class="status-label invalid">No estándar</span>`;

  const prefixTag = plate.special_prefix_detected
    ? `<span class="status-label tech">Prefijo E reducido</span>`
    : "";

  const indexBadge = showIndexBadge ? `<span class="plate-index-badge">#${index + 1}</span>` : "";

  const cropHtml = plate.crop_base64
    ? `<div class="crop-strip"><img src="${plate.crop_base64}" alt="Recorte placa ${escapeHtml(plate.plate)}" decoding="async" /></div>`
    : "";

  const correctionsHtml = plate.corrections?.length
    ? `<div class="correction-note">Corrección: ${escapeHtml(plate.corrections.join(" · "))}</div>`
    : "";

  const swatchHtml = renderPlateSwatch(plate.visual_color);
  const sharpnessVal = Number.isFinite(Number(plate.sharpness)) ? Number(plate.sharpness).toFixed(0) : "—";
  const bboxText = plate.bbox ? `${plate.bbox.width}×${plate.bbox.height}px` : "—";

  return `
    <div class="det-header">
      <div class="plate-readout">
        ${indexBadge}
        <span class="plate-number">${escapeHtml(plate.plate || "—")}</span>
        ${statusTag}
        ${prefixTag}
      </div>
      <button type="button" class="btn-link copy-plate-btn" data-plate="${escapeHtml(plate.plate || "")}">
        ${SVG_ICONS.copy}<span>Copiar</span>
      </button>
    </div>

    ${cropHtml}

    <table class="spec-table">
      <tbody>
        <tr>
          <th>Categoría</th>
          <td>${escapeHtml(plate.vehicle_category)}</td>
        </tr>
        <tr>
          <th>Color / Franja</th>
          <td>
            <span class="color-cell-inline">
              ${swatchHtml}
              <span>${escapeHtml(plate.visual_color || "—")}</span>
            </span>
          </td>
        </tr>
        <tr>
          <th>Zona SUNARP</th>
          <td>${escapeHtml(plate.registry_zone || "—")}</td>
        </tr>
        <tr>
          <th>OCR crudo</th>
          <td class="mono">${escapeHtml(plate.raw_ocr || "—")}</td>
        </tr>
        <tr>
          <th>Detección</th>
          <td class="mono">
            <span class="meter-inline">
              <span class="meter-track"><span class="meter-fill" style="width:${pct(plate.detection_confidence)}"></span></span>
              ${pct(plate.detection_confidence)}
            </span>
          </td>
        </tr>
        <tr>
          <th>Confianza OCR</th>
          <td class="mono">
            <span class="meter-inline">
              <span class="meter-track"><span class="meter-fill" style="width:${pct(plate.ocr_confidence)}"></span></span>
              ${pct(plate.ocr_confidence)}
            </span>
          </td>
        </tr>
        <tr>
          <th>Nitidez / Caja</th>
          <td class="mono">${sharpnessVal} · ${bboxText}</td>
        </tr>
      </tbody>
    </table>

    ${correctionsHtml}
  `;
}

function renderDetectionRow(plate, index = 0, options = {}) {
  const { expanded = true, selected = false, showIndexBadge = false } = options;

  if (!expanded) {
    const swatchHtml = renderPlateSwatch(plate.visual_color);
    const eTag = plate.special_prefix_detected
      ? `<span class="mini-e-tag" title="Prefijo E reducido">E</span>`
      : "";
    const shortCat = shortCategoryLabel(plate.vehicle_category);
    return `
      <article class="detection-entry is-compact${selected ? " is-selected" : ""}" data-index="${index}">
        <button type="button" class="compact-row-trigger" data-index="${index}" aria-expanded="false">
          <span class="row-index">#${index + 1}</span>
          <span class="compact-plate">${escapeHtml(plate.plate || "—")}</span>
          ${eTag}
          ${swatchHtml}
          <span class="compact-category" title="${escapeHtml(plate.vehicle_category)}">${escapeHtml(shortCat)}</span>
          <span class="compact-conf">${pct(plate.ocr_confidence)}</span>
          ${SVG_ICONS.chevronRight}
        </button>
      </article>
    `;
  }

  return `
    <article class="detection-entry is-expanded${selected ? " is-selected" : ""}" data-index="${index}">
      ${renderExpandedDetectionBody(plate, index, showIndexBadge)}
    </article>
  `;
}

function renderInspectorList(options = {}) {
  const { scrollSelected = false } = options;
  const list = $("#single-plates-list");
  const plates = state.singleResult?.plates || [];

  updateFilterBar(plates);

  if (!plates.length) {
    list.innerHTML = `<p class="empty-note">No se detectaron placas con el umbral actual (${Number($("#conf-threshold").value).toFixed(2)}). Ajusta el umbral o pulsa Reanalizar.</p>`;
    syncSelectionUI();
    return;
  }

  const entries = getFilteredPlateEntries();
  const canStep = entries.length >= 2;
  $("#btn-prev-plate").disabled = !canStep;
  $("#btn-next-plate").disabled = !canStep;

  if (!entries.length) {
    list.innerHTML = `
      <p class="empty-note">
        Sin coincidencias para el filtro actual.
        <button type="button" id="btn-reset-inspector-filter" class="btn-link">Restablecer filtro</button>
      </p>
    `;
    $("#btn-reset-inspector-filter")?.addEventListener("click", resetInspectorFilters);
    syncSelectionUI();
    return;
  }

  // Ensure selected plate is within visible entries when filtering in accordion mode
  const useAccordion = plates.length >= 3;
  let selectionAutoChanged = false;
  if (useAccordion && !entries.some((e) => e.index === state.selectedPlateIndex)) {
    state.selectedPlateIndex = entries[0].index;
    selectionAutoChanged = true;
  }

  list.innerHTML = entries
    .map(({ plate, index }) => {
      const isSelected = index === state.selectedPlateIndex;
      const isExpanded = !useAccordion || isSelected;
      return renderDetectionRow(plate, index, {
        expanded: isExpanded,
        selected: isSelected,
        showIndexBadge: plates.length > 1,
      });
    })
    .join("");

  // Wire bidirectional hover, accordion click & copy buttons
  list.querySelectorAll(".detection-entry").forEach((entry) => {
    const idx = Number(entry.dataset.index);
    entry.addEventListener("mouseenter", () => setHoveredPlate(idx));
    entry.addEventListener("mouseleave", () => setHoveredPlate(null));

    if (entry.classList.contains("is-expanded")) {
      entry.addEventListener("click", (e) => {
        if (e.target.closest("button")) return;
        if (state.selectedPlateIndex !== idx) {
          selectPlate(idx, { scrollInspector: false });
        }
      });
    }
  });

  list.querySelectorAll(".compact-row-trigger").forEach((trigger) => {
    trigger.addEventListener("click", () => {
      const idx = Number(trigger.dataset.index);
      selectPlate(idx, { scrollInspector: true, panCanvasIfZoomed: true });
    });
  });

  list.querySelectorAll(".copy-plate-btn").forEach((btn) => {
    btn.addEventListener("click", async (e) => {
      e.stopPropagation();
      const plateTxt = btn.dataset.plate || "";
      await copyTextToClipboard(plateTxt);
      flashCopiedButton(btn, "Copiado");
      showToast(`Placa ${plateTxt} copiada`);
    });
  });

  if (selectionAutoChanged && state.viewMode === "interactive" && isCompactSvgPills(state.singleResult)) {
    renderSvgOverlay(state.singleResult);
  } else {
    syncSelectionUI();
    if (selectionAutoChanged) bringSelectedSvgBoxToFront();
  }

  if (scrollSelected) {
    const selectedEl = list.querySelector(`.detection-entry[data-index="${state.selectedPlateIndex}"]`);
    scrollInspectorToSelected(list, selectedEl);
  }
}

function scrollInspectorToSelected(list, el) {
  if (!list || !el) return;
  requestAnimationFrame(() => {
    const listRect = list.getBoundingClientRect();
    const elRect = el.getBoundingClientRect();
    const elTop = elRect.top - listRect.top + list.scrollTop;
    const elBottom = elTop + elRect.height;
    const viewTop = list.scrollTop;
    const viewBottom = viewTop + list.clientHeight;
    const margin = 14;

    if (elRect.height + margin * 2 >= list.clientHeight) {
      list.scrollTo({ top: Math.max(0, elTop - 6), behavior: "smooth" });
    } else if (elTop < viewTop + margin || elBottom > viewBottom - margin) {
      const targetTop =
        elBottom > viewBottom - margin
          ? elBottom - list.clientHeight + margin
          : Math.max(0, elTop - margin);
      list.scrollTo({ top: Math.max(0, targetTop), behavior: "smooth" });
    }
  });
}

function syncSelectionUI() {
  const svg = $("#single-svg-overlay");
  const plates = state.singleResult?.plates || [];
  const visibleSet = new Set(getFilteredPlateEntries().map((e) => e.index));
  const hasMultiple = plates.length > 1;
  const hasHover = state.hoveredPlateIndex !== null;

  if (svg) {
    svg.classList.toggle("has-hover", hasHover);
    svg.querySelectorAll(".svg-plate-box").forEach((g) => {
      const idx = Number(g.dataset.index);
      const isSelected = idx === state.selectedPlateIndex;
      const isHovered = idx === state.hoveredPlateIndex;
      const isVisible = visibleSet.has(idx);

      g.classList.toggle("is-selected", isSelected);
      g.classList.toggle("is-hovered", isHovered);
      g.classList.toggle("is-filtered-out", !isVisible);
      g.classList.toggle("is-dimmed", hasMultiple && !isSelected && !isHovered && isVisible);
    });
  }

  $("#single-plates-list")
    .querySelectorAll(".detection-entry")
    .forEach((entry) => {
      const idx = Number(entry.dataset.index);
      entry.classList.toggle("is-hovered", idx === state.hoveredPlateIndex);
      entry.classList.toggle("is-selected", idx === state.selectedPlateIndex);
    });
}

function bringSelectedSvgBoxToFront() {
  const svg = $("#single-svg-overlay");
  if (!svg) return;
  const selectedGroup = svg.querySelector(`.svg-plate-box[data-index="${state.selectedPlateIndex}"]`);
  if (selectedGroup && selectedGroup !== svg.lastElementChild) {
    svg.appendChild(selectedGroup);
  }
}

function panCanvasToPlate(idx) {
  if (state.zoomLevel <= 1 || !state.singleResult?.plates?.[idx]) return;
  const scrollArea = $("#canvas-scroll-area");
  const frame = $("#canvas-media-frame");
  if (!scrollArea || !frame) return;
  const plate = state.singleResult.plates[idx];
  const scale = state.baseCanvasScale * state.zoomLevel;
  const cx = frame.offsetLeft + (plate.bbox.x1 + plate.bbox.width / 2) * scale;
  const cy = frame.offsetTop + (plate.bbox.y1 + plate.bbox.height / 2) * scale;
  scrollArea.scrollTo({
    left: Math.max(0, cx - scrollArea.clientWidth / 2),
    top: Math.max(0, cy - scrollArea.clientHeight / 2),
    behavior: "smooth",
  });
}

function setHoveredPlate(idx) {
  if (state.hoveredPlateIndex === idx) return;
  state.hoveredPlateIndex = idx;
  syncSelectionUI();
}

function selectPlate(idx, options = {}) {
  const { scrollInspector = false, clearFilterIfHidden = false, panCanvasIfZoomed = false } = options;
  const plates = state.singleResult?.plates || [];
  if (idx < 0 || idx >= plates.length) return;

  if (clearFilterIfHidden) {
    const visible = getFilteredPlateEntries();
    if (!visible.some((e) => e.index === idx)) {
      state.inspectorFilter = "all";
      state.inspectorQuery = "";
      $("#inspector-search").value = "";
      $("#btn-clear-search").classList.add("hidden");
    }
  }

  state.selectedPlateIndex = idx;
  renderInspectorList({ scrollSelected: scrollInspector });
  if (state.viewMode === "interactive" && isCompactSvgPills(state.singleResult)) {
    renderSvgOverlay(state.singleResult);
  } else {
    bringSelectedSvgBoxToFront();
  }
  if (panCanvasIfZoomed) panCanvasToPlate(idx);
}

function resetInspectorFilters() {
  state.inspectorFilter = "all";
  state.inspectorQuery = "";
  $("#inspector-search").value = "";
  $("#btn-clear-search").classList.add("hidden");
  renderInspectorList({ scrollSelected: true });
}

function renderSingleResult(data) {
  $("#single-filename").textContent = data.filename;
  $("#single-metrics").textContent = `${data.image_width}×${data.image_height}px · ${data.processing_ms.toFixed(0)} ms`;
  $("#single-plate-count").textContent = String(data.total_detected);

  $("#view-toggle").classList.remove("hidden");
  $("#zoom-controls").classList.remove("hidden");
  $("#btn-download-annotated").classList.remove("hidden");
  $("#btn-copy-json").classList.remove("hidden");

  updateZoomControls();
  updateCanvasLayout(false);
  setViewMode(state.viewMode);
  bringSelectedSvgBoxToFront();

  const list = $("#single-plates-list");
  list.scrollTop = 0;
  renderInspectorList({ scrollSelected: false });
}

// Inspector Search & Filter Controls
$("#inspector-search").addEventListener("input", (e) => {
  state.inspectorQuery = e.target.value;
  $("#btn-clear-search").classList.toggle("hidden", !state.inspectorQuery);
  renderInspectorList({ scrollSelected: false });
});

$("#btn-clear-search").addEventListener("click", () => {
  state.inspectorQuery = "";
  $("#inspector-search").value = "";
  $("#btn-clear-search").classList.add("hidden");
  renderInspectorList({ scrollSelected: false });
  $("#inspector-search").focus();
});

$$(".filter-pill").forEach((pill) => {
  pill.addEventListener("click", () => {
    state.inspectorFilter = pill.dataset.filter || "all";
    renderInspectorList({ scrollSelected: true });
  });
});

function stepSelectedPlate(delta) {
  const entries = getFilteredPlateEntries();
  if (entries.length <= 1) return;
  const curPos = entries.findIndex((item) => item.index === state.selectedPlateIndex);
  const nextPos = curPos === -1 ? 0 : (curPos + delta + entries.length) % entries.length;
  selectPlate(entries[nextPos].index, { scrollInspector: true, panCanvasIfZoomed: true });
}

$("#btn-prev-plate").addEventListener("click", () => stepSelectedPlate(-1));
$("#btn-next-plate").addEventListener("click", () => stepSelectedPlate(1));

$("#btn-copy-all").addEventListener("click", async () => {
  const entries = getFilteredPlateEntries();
  if (!entries.length) return;
  const text = entries.map((e) => e.plate.plate).filter(Boolean).join("\n");
  await copyTextToClipboard(text);
  flashCopiedButton($("#btn-copy-all"), "Copiado");
  showToast(entries.length === 1 ? `Placa ${text} copiada` : `${entries.length} placas copiadas`);
});

$("#btn-copy-json").addEventListener("click", async () => {
  if (!state.singleResult) return;
  const clean = {
    ...state.singleResult,
    annotated_image_base64: state.singleResult.annotated_image_base64 ? "[omitido]" : null,
    plates: state.singleResult.plates.map((p) => ({
      ...p,
      crop_base64: p.crop_base64 ? "[omitido]" : null,
    })),
  };
  await copyTextToClipboard(JSON.stringify(clean, null, 2));
  flashCopiedButton($("#btn-copy-json"), "Copiado");
  showToast("JSON copiado");
});

// Keyboard Shortcuts (ArrowUp / ArrowDown plate navigation, Escape closes modal)
window.addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    if (!$("#batch-preview-modal").classList.contains("hidden")) {
      closeBatchModal();
      return;
    }
    hideGlobalDropOverlay();
    return;
  }

  if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
  const activeView = $(".view.active")?.id;
  if (activeView !== "tab-single") return;
  if (!$("#batch-preview-modal").classList.contains("hidden")) return;

  const tag = document.activeElement?.tagName;
  if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;

  const entries = getFilteredPlateEntries();
  if (entries.length <= 1) return;

  e.preventDefault();
  stepSelectedPlate(e.key === "ArrowDown" ? 1 : -1);
});

// --- Batch Image Recognition ---
async function analyzeBatchImages(files) {
  $("#batch-error").classList.add("hidden");
  $("#batch-results").classList.add("hidden");
  $("#batch-loading").classList.remove("hidden");
  $("#batch-progress-text").textContent = `Analizando ${files.length} imagen(es)...`;

  const params = getInferenceParams();
  const formData = new FormData();
  files.forEach((f) => formData.append("files", f));

  const qs = new URLSearchParams({
    min_confidence: String(params.min_confidence),
    apply_peru_correction: String(params.apply_peru_correction),
  });

  try {
    const res = await fetch(`/api/recognize/batch?${qs}`, {
      method: "POST",
      body: formData,
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || `Error HTTP ${res.status}`);
    state.batchResult = data;
    renderBatchResults(data);
    checkHealth();
    loadHistory();
  } catch (err) {
    $("#batch-error").textContent = `Error procesando lote: ${err.message}`;
    $("#batch-error").classList.remove("hidden");
  } finally {
    $("#batch-loading").classList.add("hidden");
  }
}

function openBatchModal(item) {
  if (!item) return;
  $("#batch-modal-title").textContent = item.filename;
  $("#batch-modal-meta").textContent = `${item.image_width}×${item.image_height}px · ${item.processing_ms.toFixed(0)} ms`;
  $("#batch-modal-img").src = item.annotated_image_base64 || "";

  const platesEl = $("#batch-modal-plates");
  if (!item.plates.length) {
    platesEl.innerHTML = `<p class="empty-note">No se detectaron placas en esta imagen.</p>`;
  } else {
    platesEl.innerHTML = item.plates
      .map(
        (p, idx) => `
          <div class="modal-plate-block">
            ${renderExpandedDetectionBody(p, idx, item.plates.length > 1)}
          </div>
        `
      )
      .join("");
    platesEl.querySelectorAll(".copy-plate-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const plateTxt = btn.dataset.plate || "";
        await copyTextToClipboard(plateTxt);
        flashCopiedButton(btn, "Copiado");
        showToast(`Placa ${plateTxt} copiada`);
      });
    });
  }

  $("#batch-preview-modal").classList.remove("hidden");
}

function closeBatchModal() {
  $("#batch-preview-modal").classList.add("hidden");
}

$("#btn-close-batch-modal").addEventListener("click", closeBatchModal);
$("#batch-preview-modal").addEventListener("click", (e) => {
  if (e.target === $("#batch-preview-modal")) closeBatchModal();
});

function renderBatchResults(data) {
  const validTotal = data.results.reduce(
    (acc, item) => acc + item.plates.filter((p) => p.is_valid_peru).length,
    0
  );
  $("#kpi-images").textContent = String(data.total_images);
  $("#kpi-plates").textContent = String(data.total_plates);
  $("#kpi-valid").textContent = String(validTotal);
  $("#kpi-time").textContent = `${data.total_processing_ms.toFixed(0)} ms`;
  $("#btn-export-csv").classList.remove("hidden");
  $("#btn-export-batch-json").classList.remove("hidden");

  const grid = $("#batch-grid");
  grid.innerHTML = data.results
    .map((item, idx) => {
      const chips = item.plates.length
        ? item.plates
            .map(
              (p) =>
                `<span class="plate-tag ${p.is_valid_peru ? "" : "invalid"}">${renderPlateSwatch(p.visual_color)}${escapeHtml(p.plate)} · ${pct(p.ocr_confidence)}</span>`
            )
            .join("")
        : `<span class="sheet-sub">Sin detecciones</span>`;

      return `
        <article class="sheet-item" tabindex="0" role="button" data-batch-idx="${idx}" aria-label="Inspeccionar ${escapeHtml(item.filename)}">
          <div class="sheet-thumb">
            ${item.annotated_image_base64 ? `<img src="${item.annotated_image_base64}" alt="${escapeHtml(item.filename)}" loading="lazy" />` : ""}
          </div>
          <div class="sheet-meta">
            <span class="sheet-name" title="${escapeHtml(item.filename)}">${escapeHtml(item.filename)}</span>
            <div class="sheet-plates">${chips}</div>
            <span class="sheet-sub">${item.image_width}×${item.image_height}px · ${item.processing_ms.toFixed(0)} ms</span>
          </div>
        </article>
      `;
    })
    .join("");

  grid.querySelectorAll(".sheet-item").forEach((card) => {
    const idx = Number(card.dataset.batchIdx);
    const open = () => openBatchModal(data.results[idx]);
    card.addEventListener("click", open);
    card.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        open();
      }
    });
  });

  $("#batch-results").classList.remove("hidden");
}

function downloadBlob(content, filename, mime) {
  const blob = new Blob([content], { type: mime });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

$("#btn-export-csv").addEventListener("click", () => {
  if (!state.batchResult) return;
  const rows = [[
    "archivo",
    "placa",
    "ocr_crudo",
    "valida_peru",
    "categoria",
    "color_visual",
    "prefijo_e_reducido",
    "zona_sunarp",
    "conf_det",
    "conf_ocr",
    "tiempo_ms",
  ]];
  state.batchResult.results.forEach((item) => {
    if (!item.plates.length) {
      rows.push([item.filename, "", "", "false", "", "", "false", "", "", "", item.processing_ms.toFixed(1)]);
    } else {
      item.plates.forEach((p) => {
        rows.push([
          item.filename,
          p.plate,
          p.raw_ocr,
          String(p.is_valid_peru),
          p.vehicle_category,
          p.visual_color || "",
          String(Boolean(p.special_prefix_detected)),
          p.registry_zone || "",
          p.detection_confidence.toFixed(3),
          p.ocr_confidence.toFixed(3),
          item.processing_ms.toFixed(1),
        ]);
      });
    }
  });
  const csv = rows.map((r) => r.map((v) => `"${String(v).replaceAll('"', '""')}"`).join(",")).join("\n");
  downloadBlob(csv, "lote_alpr_peru.csv", "text/csv;charset=utf-8;");
});

$("#btn-export-batch-json").addEventListener("click", () => {
  if (!state.batchResult) return;
  const stripped = {
    ...state.batchResult,
    results: state.batchResult.results.map((r) => ({
      ...r,
      annotated_image_base64: undefined,
      plates: r.plates.map((p) => ({ ...p, crop_base64: undefined })),
    })),
  };
  downloadBlob(JSON.stringify(stripped, null, 2), "lote_alpr_peru.json", "application/json");
});

// --- Video Multi-Frame Recognition ---
async function analyzeVideo(file) {
  $("#video-error").classList.add("hidden");
  $("#video-results").classList.add("hidden");
  $("#video-loading").classList.remove("hidden");

  const params = getInferenceParams();
  const sampleFps = $("#video-sample-fps").value;
  const formData = new FormData();
  formData.append("file", file);

  const qs = new URLSearchParams({
    sample_fps: String(sampleFps),
    min_confidence: String(params.min_confidence),
    apply_peru_correction: String(params.apply_peru_correction),
  });

  try {
    const res = await fetch(`/api/recognize/video?${qs}`, {
      method: "POST",
      body: formData,
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || `Error HTTP ${res.status}`);
    state.videoResult = data;
    renderVideoResults(data);
    checkHealth();
    loadHistory();
  } catch (err) {
    $("#video-error").textContent = `Error procesando video: ${err.message}`;
    $("#video-error").classList.remove("hidden");
  } finally {
    $("#video-loading").classList.add("hidden");
  }
}

function renderVideoResults(data) {
  $("#vid-duration").textContent = `${data.duration_sec.toFixed(1)} s`;
  $("#vid-frames").textContent = String(data.frames_analyzed);
  $("#vid-unique").textContent = String(data.unique_plates.length);
  $("#vid-time").textContent = `${(data.processing_ms / 1000).toFixed(2)} s`;

  const container = $("#video-plates-list");
  if (!data.unique_plates.length) {
    container.innerHTML = `<p class="empty-note">No se detectaron placas en los fotogramas analizados.</p>`;
  } else {
    container.innerHTML = data.unique_plates
      .map((item) => {
        const votesHtml = Object.entries(item.raw_votes)
          .map(([txt, count]) => `<span class="vote-chip">${escapeHtml(txt)} (${count})</span>`)
          .join("");
        const statusTag = item.is_valid_peru
          ? `<span class="status-label valid">Válida · ${escapeHtml(item.format_code)}</span>`
          : `<span class="status-label invalid">No estándar</span>`;

        return `
          <article class="video-row">
            <div class="video-frame-box">
              ${item.best_frame_base64 ? `<img src="${item.best_frame_base64}" alt="Cuadro ${escapeHtml(item.plate)}" />` : ""}
            </div>
            <div>
              <div class="det-header">
                <div class="plate-readout">
                  <span class="plate-number">${escapeHtml(item.plate)}</span>
                  ${statusTag}
                </div>
                ${item.best_crop_base64 ? `<img src="${item.best_crop_base64}" alt="Recorte ${escapeHtml(item.plate)}" style="height:34px; border:1px solid var(--border); border-radius:4px;" />` : ""}
              </div>

              <table class="spec-table">
                <tbody>
                  <tr><th>Categoría</th><td>${escapeHtml(item.vehicle_category)}</td></tr>
                  <tr><th>Zona SUNARP</th><td>${escapeHtml(item.registry_zone || "—")}</td></tr>
                  <tr><th>Apariciones / Consenso</th><td class="mono">${item.appearances} frames · ${pct(item.weighted_confidence)}</td></tr>
                  <tr><th>Ventana temporal</th><td class="mono">${item.first_seen_sec.toFixed(1)}s – ${item.last_seen_sec.toFixed(1)}s</td></tr>
                </tbody>
              </table>

              <div class="votes-inline">${votesHtml}</div>
            </div>
          </article>
        `;
      })
      .join("");
  }

  $("#video-results").classList.remove("hidden");
}

// --- History ---
function renderHistoryTable() {
  const tbody = $("#history-tbody");
  const rows = state.historyRows || [];
  const q = state.historyQuery.trim().toLowerCase();

  if (!rows.length) {
    tbody.innerHTML = `<tr><td colspan="6" class="table-empty">Sin lecturas registradas todavía.</td></tr>`;
    return;
  }

  const filtered = q
    ? rows.filter((r) => {
        const hay = [r.source_type, r.filename, ...(r.plates || [])].join(" ").toLowerCase();
        return hay.includes(q);
      })
    : rows;

  if (!filtered.length) {
    tbody.innerHTML = `<tr><td colspan="6" class="table-empty">Sin registros que coincidan con "${escapeHtml(state.historyQuery)}".</td></tr>`;
    return;
  }

  tbody.innerHTML = filtered
    .map((r) => {
      const dt = new Date(r.timestamp);
      const timeStr = isNaN(dt) ? r.timestamp : dt.toLocaleTimeString();
      const platesHtml = r.plates.length
        ? r.plates.map((p) => `<span class="plate-tag">${escapeHtml(p)}</span>`).join(" ")
        : `<span class="sheet-sub">—</span>`;
      return `
        <tr>
          <td style="font-family:var(--font-mono); font-size:12px;">${escapeHtml(timeStr)}</td>
          <td>${escapeHtml(r.source_type)}</td>
          <td style="font-family:var(--font-mono); font-size:12px;">${escapeHtml(r.filename)}</td>
          <td>${platesHtml}</td>
          <td class="num">${r.valid_count}</td>
          <td class="num">${r.processing_ms.toFixed(0)} ms</td>
        </tr>
      `;
    })
    .join("");
}

async function loadHistory() {
  try {
    const res = await fetch("/api/history");
    if (!res.ok) return;
    const rows = await res.json();
    state.historyRows = rows;
    $("#history-count").textContent = String(rows.length);
    renderHistoryTable();
  } catch (_) {}
}

$("#history-search").addEventListener("input", (e) => {
  state.historyQuery = e.target.value;
  renderHistoryTable();
});

$("#btn-refresh-history").addEventListener("click", loadHistory);
$("#btn-clear-history").addEventListener("click", async () => {
  await fetch("/api/history", { method: "DELETE" });
  state.historyQuery = "";
  $("#history-search").value = "";
  loadHistory();
  showToast("Historial limpiado");
});

// --- Wire Dropzones ---
setupDropzone(
  $("#single-dropzone"),
  $("#single-file-input"),
  [$("#btn-select-single"), $("#btn-change-single")],
  (files) => analyzeSingleImage(files[0])
);

setupDropzone(
  $("#batch-dropzone"),
  $("#batch-file-input"),
  [$("#btn-select-batch")],
  (files) => analyzeBatchImages(files)
);

setupDropzone(
  $("#video-dropzone"),
  $("#video-file-input"),
  [$("#btn-select-video")],
  (files) => analyzeVideo(files[0])
);

// Init
syncSliderVisual();
checkHealth();
loadHistory();
