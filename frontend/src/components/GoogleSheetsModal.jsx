import React, { useRef, useState } from "react";
import {
  FileSpreadsheet,
  X,
  Lock,
  Upload,
  RefreshCw,
  CheckCircle2,
  AlertTriangle,
  CloudDownload,
  CloudUpload,
} from "lucide-react";

export default function GoogleSheetsModal({
  isOpen,
  mode = "import", // "import" | "export"
  onImportSheet,
  onExportSheet,
  onClose,
}) {
  const credsFileRef = useRef(null);
  const [url, setUrl] = useState("");
  const [worksheetName, setWorksheetName] = useState("Datos_Limpios");
  const [useServiceAccount, setUseServiceAccount] = useState(false);
  const [credentialsText, setCredentialsText] = useState("");
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error, setError] = useState(null);
  const [exportResult, setExportResult] = useState(null);

  if (!isOpen) return null;

  const isExport = mode === "export";
  const needsCredentials = isExport || useServiceAccount;

  const handleLoadCredsFile = async (e) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    try {
      const content = await file.text();
      JSON.parse(content);
      setCredentialsText(content);
      setError(null);
    } catch {
      setError("El archivo de credenciales no contiene JSON válido.");
    }
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError(null);
    setExportResult(null);

    if (!url.trim()) {
      setError("Ingresa la URL o ID del documento de Google Sheets.");
      return;
    }

    let parsedCreds = null;
    if (needsCredentials) {
      if (!credentialsText.trim()) {
        setError(
          isExport
            ? "Para exportar a Google Sheets debes pegar o cargar el JSON de tu Service Account."
            : "Pega o carga el JSON de Service Account o desactiva la opción de hoja privada."
        );
        return;
      }
      try {
        parsedCreds = JSON.parse(credentialsText);
      } catch {
        setError("El JSON de Service Account tiene errores de sintaxis.");
        return;
      }
    }

    setIsSubmitting(true);
    try {
      if (isExport) {
        const result = await onExportSheet({
          url: url.trim(),
          worksheetName: worksheetName.trim() || "Datos_Limpios",
          credentialsJson: parsedCreds,
        });
        setExportResult(result);
      } else {
        await onImportSheet({
          url: url.trim(),
          credentialsJson: parsedCreds,
        });
        onClose();
      }
    } catch (err) {
      setError(
        err.message ||
          (isExport
            ? "Error al exportar hacia Google Sheets."
            : "Error al importar desde Google Sheets.")
      );
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-[var(--bg-backdrop)] backdrop-blur-sm p-4">
      <div className="w-full max-w-2xl max-h-[88vh] flex flex-col rounded-xl bg-[var(--bg-modal)] border border-[var(--border-subtle)] shadow-2xl overflow-hidden">
        {/* Header */}
        <div className="px-5 py-3.5 bg-[var(--bg-modal-header)] border-b border-[var(--border-subtle)] flex items-center justify-between shrink-0">
          <div className="flex items-center gap-2.5">
            <div className="w-8 h-8 rounded-lg bg-[var(--accent-soft)] border border-[var(--accent-border)] flex items-center justify-center">
              <FileSpreadsheet className="w-4 h-4 text-[var(--accent-primary)]" />
            </div>
            <div>
              <div className="font-mono text-[10px] uppercase tracking-widest font-semibold text-[var(--accent-primary)]">
                Conector Google Sheets
              </div>
              <h3 className="text-sm font-semibold text-[var(--text-primary)]">
                {isExport
                  ? "Exportar Dataset Limpio a Google Sheets"
                  : "Importar Hoja desde Google Sheets"}
              </h3>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            disabled={isSubmitting}
            className="p-1.5 rounded-lg hover:bg-[var(--bg-surface-hover)] text-[var(--text-secondary)] hover:text-[var(--text-primary)] transition-colors"
            aria-label="Cerrar modal de Google Sheets"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Form Body */}
        <form
          onSubmit={handleSubmit}
          className="flex-1 overflow-y-auto p-5 bg-[var(--bg-modal-body)] space-y-4"
        >
          <div>
            <label
              htmlFor="gsheet-url"
              className="block font-mono text-[11px] uppercase tracking-wider font-semibold text-[var(--text-secondary)] mb-1.5"
            >
              URL o ID del Google Sheet
            </label>
            <input
              id="gsheet-url"
              type="text"
              value={url}
              onChange={(e) => setUrl(e.target.value)}
              disabled={isSubmitting}
              placeholder="https://docs.google.com/spreadsheets/d/1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs74OgvE2upms/edit"
              className="w-full px-3 py-2 rounded-lg bg-[var(--bg-input)] border border-[var(--border-subtle)] font-mono text-xs text-[var(--text-primary)] focus:outline-none focus:border-[var(--accent-primary)]"
            />
          </div>

          {isExport && (
            <div>
              <label
                htmlFor="gsheet-worksheet"
                className="block font-mono text-[11px] uppercase tracking-wider font-semibold text-[var(--text-secondary)] mb-1.5"
              >
                Nombre de Pestaña Destino
              </label>
              <input
                id="gsheet-worksheet"
                type="text"
                value={worksheetName}
                onChange={(e) => setWorksheetName(e.target.value)}
                disabled={isSubmitting}
                placeholder="Datos_Limpios"
                className="w-full px-3 py-2 rounded-lg bg-[var(--bg-input)] border border-[var(--border-subtle)] font-mono text-xs text-[var(--text-primary)] focus:outline-none focus:border-[var(--accent-primary)]"
              />
              <p className="mt-1 text-[11px] text-[var(--text-secondary)]">
                Si la pestaña no existe se crea automáticamente; si existe se sobrescribe su contenido.
              </p>
            </div>
          )}

          {!isExport && (
            <div className="rounded-lg bg-[var(--bg-modal-card)] border border-[var(--border-subtle)] p-3">
              <label className="flex items-center justify-between gap-3 cursor-pointer">
                <div className="flex items-center gap-2">
                  <Lock className="w-3.5 h-3.5 text-[var(--state-warn-accent)]" />
                  <div>
                    <div className="text-xs font-medium text-[var(--text-primary)]">
                      Hoja privada (usar Service Account JSON)
                    </div>
                    <div className="text-[10px] font-mono text-[var(--text-secondary)]">
                      Desactivado = descarga directa si la hoja está compartida por enlace.
                    </div>
                  </div>
                </div>
                <input
                  type="checkbox"
                  checked={useServiceAccount}
                  onChange={(e) => setUseServiceAccount(e.target.checked)}
                  className="accent-[var(--accent-primary)] w-4 h-4 cursor-pointer"
                />
              </label>
            </div>
          )}

          {needsCredentials && (
            <div className="space-y-2">
              <div className="flex items-center justify-between">
                <label
                  htmlFor="gsheet-creds"
                  className="font-mono text-[11px] uppercase tracking-wider font-semibold text-[var(--text-secondary)]"
                >
                  Credenciales Service Account (JSON en memoria)
                </label>
                <input
                  ref={credsFileRef}
                  type="file"
                  accept=".json,application/json"
                  onChange={handleLoadCredsFile}
                  className="hidden"
                />
                <button
                  type="button"
                  onClick={() => credsFileRef.current?.click()}
                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded bg-[var(--bg-surface)] hover:bg-[var(--bg-surface-hover)] border border-[var(--border-subtle)] font-mono text-[10px] text-[var(--text-primary)]"
                >
                  <Upload className="w-3 h-3 text-[var(--accent-primary)]" />
                  Cargar .json
                </button>
              </div>
              <textarea
                id="gsheet-creds"
                rows={5}
                value={credentialsText}
                onChange={(e) => setCredentialsText(e.target.value)}
                disabled={isSubmitting}
                placeholder='{"type": "service_account", "project_id": "...", "client_email": "...", "private_key": "..."}'
                className="w-full px-3 py-2 rounded-lg bg-[var(--bg-input)] border border-[var(--border-subtle)] font-mono text-[11px] text-[var(--text-primary)] focus:outline-none focus:border-[var(--accent-primary)]"
              />
              <p className="text-[10px] font-mono text-[var(--text-muted)]">
                Las credenciales se usan exclusivamente en memoria durante la petición y nunca se guardan en disco.
              </p>
            </div>
          )}

          {error && (
            <div className="p-3 rounded-lg bg-[var(--state-error-bg)] border border-[var(--state-error-border)] text-[var(--state-error-text)] font-mono text-xs flex items-start gap-2">
              <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" />
              <span>{error}</span>
            </div>
          )}

          {exportResult && (
            <div className="p-3.5 rounded-lg bg-[var(--state-sanitized-bg)] border border-[var(--state-sanitized-border)] text-[var(--state-sanitized-text)] font-mono text-xs flex items-start gap-2.5">
              <CheckCircle2 className="w-4 h-4 shrink-0 mt-0.5" />
              <div>
                <div className="font-bold">Exportación completada</div>
                <div className="mt-0.5 text-[11px] opacity-95">
                  Libro: <strong>{exportResult.spreadsheet_title}</strong> • Pestaña:{" "}
                  <strong>{exportResult.worksheet_name}</strong> • Filas escritas:{" "}
                  <strong>{exportResult.rows_written}</strong>
                </div>
              </div>
            </div>
          )}

          {/* Footer */}
          <div className="pt-2 border-t border-[var(--border-subtle)] flex items-center justify-end gap-2.5">
            <button
              type="button"
              onClick={onClose}
              disabled={isSubmitting}
              className="px-3.5 py-2 rounded-lg bg-[var(--bg-surface)] hover:bg-[var(--bg-surface-hover)] border border-[var(--border-subtle)] font-mono text-xs text-[var(--text-primary)] transition-colors"
            >
              Cerrar
            </button>
            <button
              type="submit"
              disabled={isSubmitting}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-[var(--accent-primary)] hover:bg-[var(--accent-primary-hover)] text-[var(--accent-on-primary)] font-mono text-xs font-bold transition-colors disabled:opacity-50"
            >
              {isSubmitting ? (
                <RefreshCw className="w-3.5 h-3.5 animate-spin" />
              ) : isExport ? (
                <CloudUpload className="w-3.5 h-3.5" />
              ) : (
                <CloudDownload className="w-3.5 h-3.5" />
              )}
              {isExport ? "Exportar a Google Sheets" : "Importar Hoja"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
