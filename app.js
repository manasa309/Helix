const API = "/api";
const UPLOAD_CHUNK_SIZE = 4 * 1024 * 1024;
const VALID_IUPAC = /^[ACGTRYSWKMBDHVN]+$/;
const ALLOWED_EXTENSIONS = /\.(txt|fasta|fa|fna)$/i;

const elements = {
  form: document.getElementById("search-form"),
  fileInput: document.getElementById("file-input"),
  dropZone: document.getElementById("drop-zone"),
  fileName: document.getElementById("file-name"),
  fileMeta: document.getElementById("file-meta"),
  sequence: document.getElementById("sequence-input"),
  reverse: document.getElementById("reverse-toggle"),
  fuzzy: document.getElementById("fuzzy-toggle"),
  mismatches: document.getElementById("mismatch-count"),
  error: document.getElementById("error-message"),
  progress: document.getElementById("progress-section"),
  progressLabel: document.getElementById("progress-label"),
  progressValue: document.getElementById("progress-value"),
  progressBar: document.getElementById("progress-bar"),
  searchButton: document.getElementById("search-button"),
  buttonLabel: document.getElementById("button-label"),
  results: document.getElementById("results-section"),
  matches: document.getElementById("matches-body"),
  empty: document.getElementById("empty-results"),
  previous: document.getElementById("previous-page"),
  next: document.getElementById("next-page"),
};

let selectedFile = null;
let uploadId = null;
let searchSummary = null;
let currentPage = 1;
const pageSize = 25;

function showError(message) {
  elements.error.textContent = message;
  elements.error.hidden = false;
}

function clearError() {
  elements.error.textContent = "";
  elements.error.hidden = true;
}

function setBusy(busy) {
  elements.searchButton.disabled = busy;
  elements.buttonLabel.textContent = busy ? "Analyzing sequence…" : "Search sequence";
  elements.progress.hidden = !busy;
}

function setProgress(percent, label, indeterminate = false) {
  elements.progressLabel.textContent = label;
  elements.progressValue.textContent = indeterminate ? "" : `${Math.round(percent)}%`;
  elements.progressBar.classList.toggle("indeterminate", indeterminate);
  if (!indeterminate) elements.progressBar.style.width = `${percent}%`;
}

function formatNumber(value) {
  return new Intl.NumberFormat().format(value);
}

function chooseFile(file) {
  if (!file) return;
  if (!ALLOWED_EXTENSIONS.test(file.name)) {
    showError("Choose a .txt, .fasta, .fa, or .fna sequence file.");
    return;
  }
  if (!file.size) {
    showError("The selected file is empty.");
    return;
  }
  selectedFile = file;
  uploadId = null;
  searchSummary = null;
  elements.results.hidden = true;
  elements.fileName.textContent = file.name;
  elements.fileMeta.textContent = `${formatBytes(file.size)} · ready for chunked upload`;
  elements.fileInput.value = "";
  clearError();
}

function formatBytes(bytes) {
  const units = ["B", "KB", "MB", "GB", "TB"];
  let value = bytes;
  let unitIndex = 0;
  while (value >= 1024 && unitIndex < units.length - 1) {
    value /= 1024;
    unitIndex += 1;
  }
  return `${value.toFixed(unitIndex ? 1 : 0)} ${units[unitIndex]}`;
}

async function readJson(response) {
  let body;
  try {
    body = await response.json();
  } catch {
    throw new Error(`Server returned an unexpected response (${response.status}).`);
  }
  if (!response.ok) {
    throw new Error(body.detail || `Request failed (${response.status}).`);
  }
  return body;
}

async function beginUpload(file) {
  const response = await fetch(`${API}/uploads`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ filename: file.name, size: file.size }),
  });
  const session = await readJson(response);
  uploadId = session.upload_id;

  for (let offset = 0; offset < file.size; offset += UPLOAD_CHUNK_SIZE) {
    const chunk = file.slice(offset, Math.min(offset + UPLOAD_CHUNK_SIZE, file.size));
    await uploadChunk(chunk, offset, file.size);
  }
}

function uploadChunk(chunk, offset, totalSize) {
  return new Promise((resolve, reject) => {
    const request = new XMLHttpRequest();
    request.open("PUT", `${API}/uploads/${uploadId}/chunk?offset=${offset}`);
    request.setRequestHeader("Content-Type", "application/octet-stream");
    request.upload.onprogress = (event) => {
      if (!event.lengthComputable) return;
      const percent = ((offset + event.loaded) / totalSize) * 100;
      setProgress(percent, `Uploading file · ${formatBytes(offset + event.loaded)} of ${formatBytes(totalSize)}`);
    };
    request.onload = () => {
      let body = {};
      try {
        body = JSON.parse(request.responseText);
      } catch {
        reject(new Error(`Server returned an unexpected response (${request.status}).`));
        return;
      }
      if (request.status < 200 || request.status >= 300) {
        reject(new Error(body.detail || `Upload failed (${request.status}).`));
        return;
      }
      setProgress((body.received / totalSize) * 100, `Uploading file · ${formatBytes(body.received)} of ${formatBytes(totalSize)}`);
      resolve();
    };
    request.onerror = () => reject(new Error("Upload interrupted. Check your connection and try again."));
    request.onabort = () => reject(new Error("Upload was interrupted."));
    request.send(chunk);
  });
}

function renderSnippet(match) {
  const snippet = document.createElement("span");
  snippet.className = "sequence-snippet";
  snippet.append(document.createTextNode(match.context_before));
  const highlighted = document.createElement("mark");
  highlighted.textContent = match.matched_sequence;
  snippet.append(highlighted, document.createTextNode(match.context_after));
  if (match.mismatches > 0) {
    const mismatchNote = document.createElement("span");
    mismatchNote.className = "mismatch-note";
    mismatchNote.textContent = `  · ${match.mismatches} mismatch${match.mismatches === 1 ? "" : "es"}`;
    snippet.append(mismatchNote);
  }
  return snippet;
}

function renderMatches(matches, page, totalPages, totalMatches) {
  elements.matches.replaceChildren();
  for (const match of matches) {
    const row = document.createElement("tr");
    const numberCell = document.createElement("td");
    numberCell.textContent = `#${formatNumber(match.number)}`;
    const strandCell = document.createElement("td");
    const strand = document.createElement("span");
    strand.className = `strand-badge${match.strand === "-" ? " reverse" : ""}`;
    strand.textContent = match.strand;
    strandCell.append(strand);
    const coordinateCell = document.createElement("td");
    coordinateCell.className = "coordinates";
    coordinateCell.textContent = `${formatNumber(match.start)} – ${formatNumber(match.end)}`;
    const sequenceCell = document.createElement("td");
    sequenceCell.append(renderSnippet(match));
    row.append(numberCell, strandCell, coordinateCell, sequenceCell);
    elements.matches.append(row);
  }

  elements.empty.hidden = totalMatches !== 0;
  elements.matches.parentElement.hidden = totalMatches === 0;
  document.getElementById("page-status").textContent = `Page ${page} of ${totalPages}`;
  elements.previous.disabled = page <= 1;
  elements.next.disabled = page >= totalPages;
  document.getElementById("table-count").textContent = formatNumber(totalMatches);
}

function renderSummary(summary) {
  searchSummary = summary;
  currentPage = 1;
  document.getElementById("metric-matches").textContent = formatNumber(summary.total_matches);
  document.getElementById("metric-file").textContent = summary.filename;
  document.getElementById("metric-length").innerHTML = `${formatNumber(summary.genome_length)} <em>bp</em>`;
  document.getElementById("metric-time").innerHTML = `${summary.execution_time_ms.toLocaleString()} <em>ms</em>`;
  document.getElementById("metric-gc").innerHTML = `${summary.gc_content}<em>%</em>`;
  document.getElementById("metric-translation").textContent =
    `Translation · ${summary.translation || "—"}`;
  document.getElementById("map-caption").textContent =
    `${formatNumber(summary.total_matches)} match${summary.total_matches === 1 ? "" : "es"}`;
  document.getElementById("map-end").textContent = `${formatNumber(summary.genome_length)} bp`;
  document.getElementById("map-note").hidden = !summary.map_sampled;
  document.getElementById("map-note").textContent = summary.map_sampled
    ? "Markers are evenly sampled for readability; the count and table include every match."
    : "";

  const markerContainer = document.getElementById("map-markers");
  markerContainer.replaceChildren();
  for (const marker of summary.map_markers) {
    const element = document.createElement("span");
    element.className = `map-marker${marker.strand === "-" ? " reverse" : ""}`;
    element.style.left = `${Math.max(0, Math.min(100, ((marker.position - 1) / Math.max(1, summary.genome_length)) * 100))}%`;
    element.title = `${marker.strand} strand · ${formatNumber(marker.position)} bp`;
    markerContainer.append(element);
  }

  renderMatches(summary.matches, 1, Math.max(1, Math.ceil(summary.total_matches / pageSize)), summary.total_matches);
  elements.results.hidden = false;
}

async function loadPage(page) {
  if (!uploadId || !searchSummary) return;
  const response = await fetch(`${API}/uploads/${uploadId}/matches?page=${page}&page_size=${pageSize}`);
  const data = await readJson(response);
  currentPage = data.page;
  renderMatches(data.matches, data.page, data.total_pages, data.total_matches);
}

elements.fileInput.addEventListener("change", (event) => chooseFile(event.target.files[0]));
elements.dropZone.addEventListener("click", (event) => {
  if (event.target !== elements.fileInput) elements.fileInput.click();
});
elements.dropZone.addEventListener("keydown", (event) => {
  if (event.key === "Enter" || event.key === " ") {
    event.preventDefault();
    elements.fileInput.click();
  }
});
for (const eventName of ["dragenter", "dragover"]) {
  elements.dropZone.addEventListener(eventName, (event) => {
    event.preventDefault();
    elements.dropZone.classList.add("dragover");
  });
}
for (const eventName of ["dragleave", "drop"]) {
  elements.dropZone.addEventListener(eventName, (event) => {
    event.preventDefault();
    elements.dropZone.classList.remove("dragover");
  });
}
elements.dropZone.addEventListener("drop", (event) => chooseFile(event.dataTransfer.files[0]));
elements.fuzzy.addEventListener("change", () => {
  elements.mismatches.disabled = !elements.fuzzy.checked;
});

elements.form.addEventListener("submit", async (event) => {
  event.preventDefault();
  clearError();

  if (!selectedFile) {
    showError("Select a sequence file before starting the search.");
    return;
  }
  const sequence = elements.sequence.value.replace(/\s+/g, "").toUpperCase();
  if (!sequence || !VALID_IUPAC.test(sequence)) {
    showError("Enter a non-empty sequence using only valid IUPAC nucleotide characters.");
    return;
  }
  if (elements.fuzzy.checked && Number(elements.mismatches.value) >= sequence.length) {
    showError("The mismatch allowance must be smaller than the target sequence length.");
    return;
  }

  setBusy(true);
  elements.results.hidden = true;
  try {
    setProgress(0, "Preparing chunked upload");
    await beginUpload(selectedFile);
    setProgress(100, "Upload complete · scanning sequence");
    elements.progressBar.classList.add("indeterminate");
    elements.progressValue.textContent = "";

    const response = await fetch(`${API}/uploads/${uploadId}/search`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        sequence,
        reverse_complement: elements.reverse.checked,
        fuzzy: elements.fuzzy.checked,
        mismatches: Number(elements.mismatches.value),
      }),
    });
    const summary = await readJson(response);
    renderSummary(summary);
  } catch (error) {
    showError(error.message || "An error occurred while processing the sequence file.");
  } finally {
    setBusy(false);
    elements.progressBar.classList.remove("indeterminate");
  }
});

elements.previous.addEventListener("click", async () => {
  if (currentPage > 1) {
    try { await loadPage(currentPage - 1); } catch (error) { showError(error.message); }
  }
});
elements.next.addEventListener("click", async () => {
  try { await loadPage(currentPage + 1); } catch (error) { showError(error.message); }
});
document.getElementById("export-button").addEventListener("click", () => {
  if (uploadId) window.location.assign(`${API}/uploads/${uploadId}/export`);
});
