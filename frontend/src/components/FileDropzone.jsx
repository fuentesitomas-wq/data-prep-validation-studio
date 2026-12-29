import React, { useRef, useState } from "react";
import {
  FileSpreadsheet,
  UploadCloud,
  AlertTriangle,
  ScanLine,
  Cpu,
  ShieldCheck,
  CloudDownload,
} from "lucide-react";

const ACCEPTED_EXTENSIONS = [".csv", ".xlsx"];

export default function FileDropzone({
  theme = "dark",
  onFileSelected,
  onOpenGoogleSheets,
  isLoading,
  error,
}) {
  const inputRef = useRef(null);
  const [isDragging, setIsDragging] = useState(false);
  const [localError, setLocalError] = useState(null);
  const isExcel = theme === "excel";

  const validateAndEmit = (file) => {
    if (!file) return;
    const lowerName = file.name.toLowerCase();
    const isValid = ACCEPTED_EXTENSIONS.some((ext) => lowerName.endsWith(ext));
    if (!isValid) {
      setLocalError(
        `Formato no soportado ("${file.name}"). Solo se admiten archivos .csv y .xlsx.`
      );
      return;
    }
    setLocalError(null);
    onFileSelected(file);
  };

  const handleDragOver = (e) => {
    e.preventDefault();
    e.stopPropagation();
    if (!isLoading) setIsDragging(true);
  };

  const handleDragLeave = (e) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDragging(false);
  };

  const handleDrop = (e) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDragging(false);
    if (isLoading) return;
    const file = e.dataTransfer?.files?.[0];
    validateAndEmit(file);
  };

  const handleInputChange = (e) => {
    const file = e.target.files?.[0];
    validateAndEmit(file);
    e.target.value = "";
  };

  const displayError = localError || error;

  return (
    <div className="flex-1 flex items-center justify-center p-6 noir-grid-bg overflow-auto">
      <div className="w-full max-w-2xl">
        <div className="mb-6 text-center">
          <div
            className={`inline-flex items-center gap-2 px-3 py-1 rounded-full border text-[11px] font-mono uppercase tracking-widest mb-3 ${
              isExcel
                ? "bg-[#E6F2EB] border-[#107C41]/30 text-[#107C41] font-semibold"
                : "bg-[#1E1E1E] border-[#2E2E2E] text-[#00FF94]"
            }`}
          >
            <ScanLine className="w-3.5 h-3.5" />
            Motor de Ingesta, Rayos X &amp; Recetas — Suite Completa
          </div>
          <h1 className="text-2xl font-semibold tracking-tight text-[var(--text-primary)]">
            Inspección Forense de Datos Tabulares
          </h1>
          <p className="mt-1.5 text-sm text-[var(--text-secondary)]">
            Arrastra reportes ERP sucios, CSV con codificación Latin-1/Windows-1252, libros Excel o conecta Google Sheets.
          </p>
        </div>

        <div
          role="button"
          tabIndex={0}
          onClick={() => !isLoading && inputRef.current?.click()}
          onKeyDown={(e) => {
            if (!isLoading && (e.key === "Enter" || e.key === " ")) {
              e.preventDefault();
              inputRef.current?.click();
            }
          }}
          onDragOver={handleDragOver}
          onDragLeave={handleDragLeave}
          onDrop={handleDrop}
          className={`relative rounded-xl border-2 border-dashed transition-all duration-200 p-10 text-center cursor-pointer select-none ${
            isExcel
              ? isLoading
                ? "border-[#107C41] bg-white cursor-wait shadow-sm"
                : isDragging
                ? "border-[#107C41] bg-[#E6F2EB] shadow-sm"
                : "border-[#C8C6C4] bg-white hover:border-[#107C41] hover:bg-[#FAF9F8] shadow-sm"
              : isLoading
              ? "border-[#00FF94]/50 bg-[#1E1E1E]/90 cursor-wait"
              : isDragging
              ? "border-[#00FF94] bg-[#00FF94]/[0.06] shadow-[0_0_32px_rgba(0,255,148,0.12)]"
              : "border-[#2E2E2E] bg-[#1E1E1E] hover:border-[#00FF94]/60 hover:bg-[#222222]"
          }`}
        >
          <input
            ref={inputRef}
            type="file"
            accept=".csv,.xlsx"
            onChange={handleInputChange}
            className="hidden"
            disabled={isLoading}
          />

          {isLoading ? (
            <div className="flex flex-col items-center py-4">
              <div className="relative w-14 h-14 mb-4 flex items-center justify-center">
                <div className="absolute inset-0 rounded-full border-2 border-[var(--border-subtle)]" />
                <div className="absolute inset-0 rounded-full border-2 border-t-[var(--accent-primary)] animate-spin" />
                <ScanLine className="w-6 h-6 text-[var(--accent-primary)]" />
              </div>
              <p className="font-mono text-sm font-semibold text-[var(--accent-primary)] tracking-wide">
                ESCANEANDO ARCHIVO...
              </p>
              <p className="mt-1.5 text-xs text-[var(--text-secondary)] font-mono">
                Detectando encoding, delimitador, tipos semánticos y salud por columna
              </p>
            </div>
          ) : (
            <div className="flex flex-col items-center">
              <div
                className={`w-14 h-14 rounded-xl flex items-center justify-center mb-4 border transition-colors ${
                  isDragging
                    ? "bg-[var(--accent-soft)] border-[var(--accent-border)] text-[var(--accent-primary)]"
                    : isExcel
                    ? "bg-[#F3F2F1] border-[#E1DFDD] text-[#107C41]"
                    : "bg-[#121212] border-[#2E2E2E] text-zinc-300"
                }`}
              >
                <UploadCloud className="w-7 h-7" />
              </div>

              <p className="text-base font-medium text-[var(--text-primary)]">
                {isDragging
                  ? "Suelta el archivo para iniciar el diagnóstico"
                  : "Arrastra y suelta tu archivo aquí"}
              </p>
              <p className="mt-1 text-xs text-[var(--text-secondary)]">
                o haz clic para seleccionar desde tu equipo
              </p>

              <div className="mt-5 flex items-center gap-2">
                <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded bg-[var(--bg-app)] border border-[var(--border-subtle)] font-mono text-xs text-[var(--text-primary)]">
                  <FileSpreadsheet className="w-3.5 h-3.5 text-[var(--state-sanitized-accent)]" />
                  .CSV
                </span>
                <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded bg-[var(--bg-app)] border border-[var(--border-subtle)] font-mono text-xs text-[var(--text-primary)]">
                  <FileSpreadsheet className="w-3.5 h-3.5 text-[var(--accent-primary)]" />
                  .XLSX
                </span>
              </div>
            </div>
          )}
        </div>

        {/* Google Sheets Connect CTA */}
        {onOpenGoogleSheets && (
          <div className="mt-4 flex items-center justify-center">
            <button
              type="button"
              disabled={isLoading}
              onClick={onOpenGoogleSheets}
              className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-[var(--bg-surface)] hover:bg-[var(--bg-surface-hover)] border border-[var(--border-subtle)] hover:border-[var(--accent-primary)] font-mono text-xs font-semibold text-[var(--text-primary)] transition-colors disabled:opacity-50"
            >
              <CloudDownload className="w-4 h-4 text-[var(--accent-primary)]" />
              Conectar Google Sheets
            </button>
          </div>
        )}

        {displayError && (
          <div className="mt-4 flex items-start gap-2.5 rounded-lg border border-[var(--state-error-border)] bg-[var(--state-error-bg)] px-4 py-3 text-sm text-[var(--state-error-text)]">
            <AlertTriangle className="w-4 h-4 mt-0.5 shrink-0" />
            <span className="font-mono text-xs leading-relaxed">
              {displayError}
            </span>
          </div>
        )}

        <div className="mt-6 grid grid-cols-1 sm:grid-cols-3 gap-3">
          <div className="rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] p-3">
            <div className="flex items-center gap-2 text-xs font-mono font-semibold text-[var(--accent-primary)] mb-1">
              <Cpu className="w-3.5 h-3.5" />
              AUTO-DETECCIÓN
            </div>
            <p className="text-xs text-[var(--text-secondary)] leading-relaxed">
              UTF-8, CP1252 y Latin-1 más sonda de delimitador inmune a títulos ERP.
            </p>
          </div>
          <div className="rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] p-3">
            <div className="flex items-center gap-2 text-xs font-mono font-semibold text-[var(--state-warn-text)] mb-1">
              <ScanLine className="w-3.5 h-3.5" />
              RAYOS X &amp; RECETAS
            </div>
            <p className="text-xs text-[var(--text-secondary)] leading-relaxed">
              Diagnóstico en vivo, deshacer/rehacer y generación de scripts Python independientes.
            </p>
          </div>
          <div className="rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] p-3">
            <div className="flex items-center gap-2 text-xs font-mono font-semibold text-[var(--state-sanitized-text)] mb-1">
              <ShieldCheck className="w-3.5 h-3.5" />
              EXPORTACIÓN PRO
            </div>
            <p className="text-xs text-[var(--text-secondary)] leading-relaxed">
              CSV UTF-8 BOM, Excel, Parquet, Google Sheets y reporte de auditoría Markdown.
            </p>
          </div>
        </div>
      </div>
    </div>
  );
}
