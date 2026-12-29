const API_BASE_URL =
  import.meta.env.VITE_API_URL ||
  import.meta.env.VITE_API_BASE_URL ||
  "http://127.0.0.1:8010";

export async function checkApiHealth() {
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), 4000);
  try {
    const response = await fetch(`${API_BASE_URL}/api/health`, {
      method: "GET",
      signal: controller.signal,
    });
    if (!response.ok) return false;
    const data = await response.json().catch(() => null);
    return data?.status === "ok";
  } catch {
    return false;
  } finally {
    clearTimeout(timeoutId);
  }
}

async function parseErrorResponse(response) {
  try {
    const data = await response.json();
    if (data && data.detail) {
      return typeof data.detail === "string"
        ? data.detail
        : JSON.stringify(data.detail);
    }
  } catch {
    // Fallback to HTTP status text
  }
  return `Error del servidor (HTTP ${response.status})`;
}

export async function fetchSession(sessionId) {
  const response = await fetch(
    `${API_BASE_URL}/api/session/${encodeURIComponent(sessionId)}`,
    {
      method: "GET",
    }
  );

  if (!response.ok) {
    const err = new Error(await parseErrorResponse(response));
    err.status = response.status;
    throw err;
  }

  return response.json();
}

export async function deleteSession(sessionId) {
  const response = await fetch(
    `${API_BASE_URL}/api/session/${encodeURIComponent(sessionId)}`,
    {
      method: "DELETE",
    }
  );

  if (!response.ok) {
    throw new Error(await parseErrorResponse(response));
  }

  return response.json();
}

export async function uploadFile(file) {
  const formData = new FormData();
  formData.append("file", file);

  const response = await fetch(`${API_BASE_URL}/api/upload`, {
    method: "POST",
    body: formData,
  });

  if (!response.ok) {
    throw new Error(await parseErrorResponse(response));
  }

  return response.json();
}

export async function reparseSession({ sessionId, sheetName, headerRow }) {
  const response = await fetch(`${API_BASE_URL}/api/reparse`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify({
      session_id: sessionId,
      sheet_name: sheetName ?? null,
      header_row: Number(headerRow) || 0,
    }),
  });

  if (!response.ok) {
    throw new Error(await parseErrorResponse(response));
  }

  return response.json();
}

export async function transformColumn({
  sessionId,
  column = null,
  operation,
  params = {},
}) {
  const response = await fetch(`${API_BASE_URL}/api/transform`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify({
      session_id: sessionId,
      column,
      operation,
      params,
    }),
  });

  if (!response.ok) {
    throw new Error(await parseErrorResponse(response));
  }

  return response.json();
}

export async function previewDiff({
  sessionId,
  column = null,
  operation,
  params = {},
}) {
  const response = await fetch(`${API_BASE_URL}/api/preview-diff`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify({
      session_id: sessionId,
      column,
      operation,
      params,
    }),
  });

  if (!response.ok) {
    throw new Error(await parseErrorResponse(response));
  }

  return response.json();
}

export async function inspectDuplicates({ sessionId, subset = null }) {
  const response = await fetch(`${API_BASE_URL}/api/duplicates/inspect`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify({
      session_id: sessionId,
      subset,
    }),
  });

  if (!response.ok) {
    throw new Error(await parseErrorResponse(response));
  }

  return response.json();
}

export async function patchCell({
  sessionId,
  rowId,
  rowIndex,
  column,
  value,
}) {
  const resolvedRowId =
    rowId !== undefined && rowId !== null ? Number(rowId) : Number(rowIndex);
  const response = await fetch(`${API_BASE_URL}/api/cell`, {
    method: "PATCH",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify({
      session_id: sessionId,
      row_id: resolvedRowId,
      row_index: resolvedRowId,
      column,
      value,
    }),
  });

  if (!response.ok) {
    throw new Error(await parseErrorResponse(response));
  }

  return response.json();
}

export async function fetchFuzzyGroups({
  sessionId,
  column,
  threshold = 82,
}) {
  const response = await fetch(`${API_BASE_URL}/api/fuzzy-groups`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify({
      session_id: sessionId,
      column,
      threshold: Number(threshold) || 82,
    }),
  });

  if (!response.ok) {
    throw new Error(await parseErrorResponse(response));
  }

  return response.json();
}

export async function undoSession(sessionId) {
  const response = await fetch(
    `${API_BASE_URL}/api/undo/${encodeURIComponent(sessionId)}`,
    { method: "POST" }
  );

  if (!response.ok) {
    throw new Error(await parseErrorResponse(response));
  }

  return response.json();
}

export async function redoSession(sessionId) {
  const response = await fetch(
    `${API_BASE_URL}/api/redo/${encodeURIComponent(sessionId)}`,
    { method: "POST" }
  );

  if (!response.ok) {
    throw new Error(await parseErrorResponse(response));
  }

  return response.json();
}

export async function resetSession(sessionId) {
  const response = await fetch(
    `${API_BASE_URL}/api/reset/${encodeURIComponent(sessionId)}`,
    {
      method: "POST",
    }
  );

  if (!response.ok) {
    throw new Error(await parseErrorResponse(response));
  }

  return response.json();
}

function triggerDirectDownload(url) {
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.setAttribute("download", "");
  anchor.rel = "noopener";
  anchor.style.display = "none";
  document.body.appendChild(anchor);
  anchor.click();
  document.body.removeChild(anchor);
}

export function exportRecipeJson(sessionId) {
  const url = `${API_BASE_URL}/api/recipe/export-json/${encodeURIComponent(sessionId)}`;
  triggerDirectDownload(url);
}

export function exportRecipePy(sessionId) {
  const url = `${API_BASE_URL}/api/recipe/export-py/${encodeURIComponent(sessionId)}`;
  triggerDirectDownload(url);
}

export async function applyRecipeJson({ sessionId, recipe }) {
  const response = await fetch(`${API_BASE_URL}/api/recipe/apply`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify({
      session_id: sessionId,
      recipe,
    }),
  });

  if (!response.ok) {
    throw new Error(await parseErrorResponse(response));
  }

  return response.json();
}

export function downloadAuditReport(sessionId) {
  const url = `${API_BASE_URL}/api/audit/${encodeURIComponent(sessionId)}`;
  triggerDirectDownload(url);
}

export async function importGoogleSheet({ url, credentialsJson = null }) {
  const response = await fetch(`${API_BASE_URL}/api/gsheets/import`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify({
      url,
      credentials_json: credentialsJson ?? null,
    }),
  });

  if (!response.ok) {
    throw new Error(await parseErrorResponse(response));
  }

  return response.json();
}

export async function exportGoogleSheet({
  sessionId,
  url,
  worksheetName = "Datos_Limpios",
  credentialsJson,
}) {
  const response = await fetch(`${API_BASE_URL}/api/gsheets/export`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify({
      session_id: sessionId,
      url,
      worksheet_name: worksheetName,
      credentials_json: credentialsJson,
    }),
  });

  if (!response.ok) {
    throw new Error(await parseErrorResponse(response));
  }

  return response.json();
}

export async function fetchRecommendations(sessionId) {
  const response = await fetch(
    `${API_BASE_URL}/api/recommendations/${encodeURIComponent(sessionId)}`,
    {
      method: "GET",
    }
  );

  if (!response.ok) {
    throw new Error(await parseErrorResponse(response));
  }

  return response.json();
}

export function getExportUrl(sessionId, format, { onlyClean = false } = {}) {
  const params = new URLSearchParams({ format });
  if (onlyClean) {
    params.set("only_clean", "true");
  }
  return `${API_BASE_URL}/api/export/${encodeURIComponent(sessionId)}?${params.toString()}`;
}

export function exportFile(sessionId, format, { onlyClean = false } = {}) {
  const url = getExportUrl(sessionId, format, { onlyClean });
  triggerDirectDownload(url);
}
