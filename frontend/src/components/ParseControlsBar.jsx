import React, { useEffect, useState } from "react";
import {
  Eye,
  EyeOff,
  SlidersHorizontal,
  Layers,
  RefreshCw,
  Check,
  Terminal,
} from "lucide-react";

function formatDelimiterLabel(delim) {
  if (delim === ",") return ", (coma)";
  if (delim === ";") return "; (punto y coma)";
  if (delim === "\t") return "\\t (tab)";
  if (delim === "|") return "| (pipe)";
  return delim || "N/A";
}

export default function ParseControlsBar({
  fileType,
  encoding,
  delimiter,
  sheetNames,
  sheetName,
  headerRow,
  rawPreview,
  isReparsing,
  onReparse,
}) {
  const [localHeaderRow, setLocalHeaderRow] = useState(headerRow ?? 0);
  const [localSheetName, setLocalSheetName] = useState(sheetName ?? "");
  const [showRaw, setShowRaw] = useState(false);

  useEffect(() => {
    setLocalHeaderRow(headerRow ?? 0);
  }, [headerRow]);

  useEffect(() => {
    setLocalSheetName(sheetName ?? "");
  }, [sheetName]);

  const handleApply = (e) => {
    e?.preventDefault();
    const parsedRow = Math.max(0, Number.parseInt(localHeaderRow, 10) || 0);
    setLocalHeaderRow(parsedRow);
    onReparse({
      sheetName: fileType === "xlsx" ? localSheetName || null : null,
      headerRow: parsedRow,
    });
  };

  const handleSheetChange = (nextSheet) => {
    setLocalSheetName(nextSheet);
    const parsedRow = Math.max(0, Number.parseInt(localHeaderRow, 10) || 0);
    onReparse({
      sheetName: nextSheet,
      headerRow: parsedRow,
    });
  };

  const handleQuickSelectRow = (rowIndex) => {
    setLocalHeaderRow(rowIndex);
    onReparse({
      sheetName: fileType === "xlsx" ? localSheetName || null : null,
      headerRow: rowIndex,
    });
  };

  const maxRawCols = rawPreview.reduce(
    (max, row) => Math.max(max, row.length),
    0
  );

  return (
    <div className="bg-[var(--bg-toolbar)] border-b border-[var(--border-subtle)] shrink-0">
      <div className="px-4 py-2.5 flex flex-wrap items-center justify-between gap-3">
        {/* Left: Auto-detected technical badges & Sheet selector */}
        <div className="flex flex-wrap items-center gap-2.5">
          <div className="flex items-center gap-1.5 text-[11px] font-mono uppercase tracking-wider text-[var(--text-muted)] mr-1">
            <SlidersHorizontal className="w-3.5 h-3.5 text-[var(--accent-primary)]" />
            <span>Ingesta</span>
          </div>

          {fileType === "csv" && (
            <>
              <div className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded bg-[var(--bg-input)] border border-[var(--border-subtle)] font-mono text-xs">
                <span className="text-[var(--text-muted)] text-[10px] uppercase">
                  Encoding
                </span>
                <span className="text-[var(--accent-primary)] font-semibold">
                  {encoding || "desconocido"}
                </span>
              </div>

              <div className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded bg-[var(--bg-input)] border border-[var(--border-subtle)] font-mono text-xs">
                <span className="text-[var(--text-muted)] text-[10px] uppercase">
                  Delimitador
                </span>
                <span className="text-[var(--text-primary)] font-semibold">
                  {formatDelimiterLabel(delimiter)}
                </span>
              </div>
            </>
          )}

          {fileType === "xlsx" && (
            <>
              <div className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded bg-[var(--bg-input)] border border-[var(--border-subtle)] font-mono text-xs">
                <span className="text-[var(--text-muted)] text-[10px] uppercase">
                  Motor
                </span>
                <span className="text-[var(--accent-primary)] font-semibold">
                  XLSX Read-Only
                </span>
              </div>

              <div className="inline-flex items-center gap-2 px-2.5 py-1 rounded bg-[var(--bg-input)] border border-[var(--border-subtle)]">
                <Layers className="w-3.5 h-3.5 text-[var(--text-secondary)]" />
                <label
                  htmlFor="sheet-selector"
                  className="text-[10px] font-mono uppercase text-[var(--text-muted)]"
                >
                  Hoja
                </label>
                <select
                  id="sheet-selector"
                  value={localSheetName}
                  onChange={(e) => handleSheetChange(e.target.value)}
                  disabled={isReparsing}
                  className="bg-transparent text-xs font-mono text-[var(--text-primary)] focus:outline-none cursor-pointer pr-1"
                >
                  {(sheetNames || []).map((name) => (
                    <option
                      key={name}
                      value={name}
                      className="bg-[var(--bg-surface)] text-[var(--text-primary)]"
                    >
                      {name}
                    </option>
                  ))}
                </select>
              </div>
            </>
          )}

          {/* Header row selector form */}
          <form
            onSubmit={handleApply}
            className="inline-flex items-center gap-2 px-2.5 py-1 rounded bg-[var(--bg-input)] border border-[var(--border-subtle)]"
          >
            <label
              htmlFor="header-row-input"
              className="text-[10px] font-mono uppercase text-[var(--text-secondary)] whitespace-nowrap"
            >
              Fila de Encabezado (0-indexed)
            </label>
            <input
              id="header-row-input"
              type="number"
              min={0}
              max={1000}
              value={localHeaderRow}
              onChange={(e) => setLocalHeaderRow(e.target.value)}
              disabled={isReparsing}
              className="w-16 px-2 py-0.5 rounded bg-[var(--bg-surface-alt)] border border-[var(--border-subtle)] text-center font-mono text-xs text-[var(--text-primary)] focus:outline-none focus:border-[var(--accent-primary)]"
            />
            <button
              type="submit"
              disabled={isReparsing}
              className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded bg-[var(--accent-soft)] hover:bg-[var(--accent-soft-hover)] border border-[var(--accent-border)] text-[var(--accent-primary)] font-mono text-xs font-semibold transition-colors disabled:opacity-50"
            >
              {isReparsing ? (
                <RefreshCw className="w-3 h-3 animate-spin" />
              ) : (
                <Check className="w-3 h-3" />
              )}
              Aplicar
            </button>
          </form>
        </div>

        {/* Right: Raw Preview Toggle */}
        <button
          type="button"
          onClick={() => setShowRaw((prev) => !prev)}
          className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded font-mono text-xs border transition-colors ${
            showRaw
              ? "bg-[var(--state-warn-bg)] border-[var(--state-warn-border)] text-[var(--state-warn-text)] font-semibold"
              : "bg-[var(--bg-input)] border-[var(--border-subtle)] text-[var(--text-secondary)] hover:border-[var(--border-strong)] hover:text-[var(--text-primary)]"
          }`}
        >
          {showRaw ? (
            <EyeOff className="w-3.5 h-3.5" />
          ) : (
            <Eye className="w-3.5 h-3.5" />
          )}
          Ver Crudo (Primeras 15 filas)
        </button>
      </div>

      {/* Collapsible Raw Preview Table (Indices 0..14) */}
      {showRaw && (
        <div className="border-t border-[var(--border-subtle)] bg-[var(--bg-surface-alt)] px-4 py-3">
          <div className="flex items-center justify-between mb-2">
            <div className="flex items-center gap-2 text-[11px] font-mono text-[var(--text-secondary)]">
              <Terminal className="w-3.5 h-3.5 text-[var(--state-warn-accent)]" />
              <span>
                VISTA CRUDA SIN INTERPRETAR (Índices 0..{Math.max(0, rawPreview.length - 1)}) — Haz clic en cualquier fila para definirla como encabezado.
              </span>
            </div>
            <span className="font-mono text-[10px] font-semibold text-[var(--accent-primary)]">
              Fila activa: #{headerRow}
            </span>
          </div>

          <div className="max-h-56 overflow-auto rounded border border-[var(--border-grid)] bg-[var(--bg-grid-row-even)]">
            {rawPreview.length === 0 ? (
              <div className="p-4 text-center font-mono text-xs text-[var(--text-muted)]">
                Sin filas disponibles para vista cruda.
              </div>
            ) : (
              <table className="w-full border-collapse text-left font-mono text-[11px]">
                <thead className="sticky top-0 bg-[var(--bg-grid-header)] z-10 border-b border-[var(--border-grid)]">
                  <tr>
                    <th className="px-2.5 py-1.5 text-[var(--text-secondary)] font-medium border-r border-[var(--border-grid)] w-16 text-center">
                      IDX
                    </th>
                    {Array.from({ length: Math.max(1, maxRawCols) }).map(
                      (_, colIdx) => (
                        <th
                          key={colIdx}
                          className="px-2.5 py-1.5 text-[var(--text-secondary)] font-medium border-r border-[var(--border-grid)] whitespace-nowrap"
                        >
                          C{colIdx + 1}
                        </th>
                      )
                    )}
                  </tr>
                </thead>
                <tbody>
                  {rawPreview.map((row, rowIdx) => {
                    const isSelectedHeader = rowIdx === headerRow;
                    return (
                      <tr
                        key={rowIdx}
                        onClick={() => !isReparsing && handleQuickSelectRow(rowIdx)}
                        title={`Clic para establecer fila ${rowIdx} como encabezado`}
                        className={`border-b border-[var(--border-grid)] cursor-pointer transition-colors ${
                          isSelectedHeader
                            ? "bg-[var(--accent-soft)] text-[var(--accent-primary)] font-semibold"
                            : "hover:bg-[var(--bg-grid-row-hover)] text-[var(--text-primary)]"
                        }`}
                      >
                        <td
                          className={`px-2.5 py-1 border-r border-[var(--border-grid)] text-center font-semibold ${
                            isSelectedHeader
                              ? "text-[var(--accent-primary)] bg-[var(--accent-soft)]"
                              : "text-[var(--text-muted)] bg-[var(--bg-grid-index)]"
                          }`}
                        >
                          {rowIdx}
                        </td>
                        {Array.from({ length: Math.max(1, maxRawCols) }).map(
                          (_, colIdx) => {
                            const val = row[colIdx] ?? "";
                            const isEmpty = val === "";
                            return (
                              <td
                                key={colIdx}
                                className="px-2.5 py-1 border-r border-[var(--border-grid)] max-w-[240px] truncate"
                              >
                                {isEmpty ? (
                                  <span className="text-[var(--text-muted)] italic">
                                    ∅
                                  </span>
                                ) : (
                                  val
                                )}
                              </td>
                            );
                          }
                        )}
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
