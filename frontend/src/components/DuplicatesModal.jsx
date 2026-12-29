import React, { useEffect, useState } from "react";
import {
  CopyMinus,
  X,
  GitCompare,
  Trash2,
  RefreshCw,
  CheckCircle2,
  AlertTriangle,
} from "lucide-react";

const KEEP_STRATEGIES = [
  {
    value: "first",
    label: "Conservar primer registro",
    desc: "Mantiene la primera aparición según el orden del archivo.",
  },
  {
    value: "last",
    label: "Conservar último registro",
    desc: "Mantiene la aparición más reciente hacia el final del archivo.",
  },
  {
    value: "most_complete",
    label: "Conservar registro más completo",
    desc: "Elige la fila con mayor cantidad de columnas no nulas.",
  },
];

export default function DuplicatesModal({
  isOpen,
  columns,
  onInspect,
  onPreviewDiff,
  onApplyDrop,
  isApplying,
  onClose,
}) {
  const [mode, setMode] = useState("exact"); // "exact" | "composite"
  const [selectedCols, setSelectedCols] = useState([]);
  const [keepStrategy, setKeepStrategy] = useState("first");
  const [inspection, setInspection] = useState(null);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState(null);

  // Initialize default composite selection when columns change
  useEffect(() => {
    if (columns && columns.length > 0) {
      setSelectedCols((prev) => {
        const valid = prev.filter((c) => columns.includes(c));
        return valid.length > 0 ? valid : [columns[0]];
      });
    } else {
      setSelectedCols([]);
    }
  }, [columns]);

  const effectiveSubset =
    mode === "exact" ? null : selectedCols.length > 0 ? selectedCols : null;

  useEffect(() => {
    if (!isOpen) return;
    if (mode === "composite" && selectedCols.length === 0) {
      setInspection({
        total_rows: 0,
        duplicate_rows: 0,
        unique_groups_with_dups: 0,
        sample_duplicates: [],
      });
      return;
    }

    let cancelled = false;
    const run = async () => {
      setIsLoading(true);
      setError(null);
      try {
        const res = await onInspect(effectiveSubset);
        if (!cancelled) {
          setInspection(res);
        }
      } catch (err) {
        if (!cancelled) {
          setError(err.message || "Error al inspeccionar duplicados.");
        }
      } finally {
        if (!cancelled) {
          setIsLoading(false);
        }
      }
    };
    run();
    return () => {
      cancelled = true;
    };
  }, [isOpen, mode, selectedCols]);

  if (!isOpen) return null;

  const toggleCol = (colName) => {
    setSelectedCols((prev) =>
      prev.includes(colName)
        ? prev.filter((c) => c !== colName)
        : [...prev, colName]
    );
  };

  const duplicateRows = inspection?.duplicate_rows ?? 0;
  const groupsWithDups = inspection?.unique_groups_with_dups ?? 0;
  const samples = inspection?.sample_duplicates || [];
  const canSubmit =
    !isLoading &&
    !isApplying &&
    duplicateRows > 0 &&
    (mode === "exact" || selectedCols.length > 0);

  return (
    <div className="fixed inset-0 z-40 flex items-center justify-center bg-[var(--bg-backdrop)] backdrop-blur-sm p-4">
      <div className="w-full max-w-4xl max-h-[88vh] flex flex-col rounded-xl bg-[var(--bg-modal)] border border-[var(--border-subtle)] shadow-2xl overflow-hidden">
        {/* Header */}
        <div className="px-5 py-3.5 bg-[var(--bg-modal-header)] border-b border-[var(--border-subtle)] flex items-center justify-between shrink-0">
          <div className="flex items-center gap-2.5">
            <div className="w-8 h-8 rounded-lg bg-[var(--state-warn-bg)] border border-[var(--state-warn-border)] flex items-center justify-center">
              <CopyMinus className="w-4 h-4 text-[var(--state-warn-text)]" />
            </div>
            <div>
              <div className="font-mono text-[10px] uppercase tracking-widest font-semibold text-[var(--state-warn-text)]">
                Módulo 4 — Integridad Estructural
              </div>
              <h3 className="text-sm font-semibold text-[var(--text-primary)]">
                Detector y Eliminador de Duplicados
              </h3>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            disabled={isApplying}
            className="p-1.5 rounded-lg hover:bg-[var(--bg-surface-hover)] text-[var(--text-secondary)] hover:text-[var(--text-primary)] transition-colors"
            aria-label="Cerrar modal de duplicados"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Body */}
        <div className="flex-1 overflow-auto p-5 bg-[var(--bg-modal-body)] space-y-4">
          {/* Mode + Strategy */}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {/* Mode Selector */}
            <div className="rounded-lg bg-[var(--bg-modal-card)] border border-[var(--border-subtle)] p-3.5 space-y-2.5">
              <div className="font-mono text-[10px] uppercase tracking-wider font-semibold text-[var(--text-secondary)]">
                1. Criterio de Detección
              </div>
              <div className="grid grid-cols-2 gap-1.5 p-1 rounded bg-[var(--bg-input)] border border-[var(--border-subtle)]">
                <button
                  type="button"
                  onClick={() => setMode("exact")}
                  className={`py-1.5 px-2 rounded font-mono text-[11px] font-semibold transition-colors ${
                    mode === "exact"
                      ? "bg-[var(--accent-soft)] text-[var(--accent-primary)] border border-[var(--accent-border)]"
                      : "text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                  }`}
                >
                  Exactos (Todas)
                </button>
                <button
                  type="button"
                  onClick={() => setMode("composite")}
                  className={`py-1.5 px-2 rounded font-mono text-[11px] font-semibold transition-colors ${
                    mode === "composite"
                      ? "bg-[var(--accent-soft)] text-[var(--accent-primary)] border border-[var(--accent-border)]"
                      : "text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                  }`}
                >
                  Clave Compuesta
                </button>
              </div>

              {mode === "composite" && (
                <div className="max-h-36 overflow-y-auto rounded bg-[var(--bg-input)] border border-[var(--border-subtle)] p-2 space-y-1">
                  {columns.map((col) => {
                    const checked = selectedCols.includes(col);
                    return (
                      <label
                        key={col}
                        className="flex items-center gap-2 px-2 py-1 rounded hover:bg-[var(--bg-surface-hover)] cursor-pointer text-xs font-mono text-[var(--text-primary)]"
                      >
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={() => toggleCol(col)}
                          className="accent-[var(--accent-primary)] rounded cursor-pointer"
                        />
                        <span className="truncate">{col}</span>
                      </label>
                    );
                  })}
                </div>
              )}
            </div>

            {/* Strategy Selector */}
            <div className="rounded-lg bg-[var(--bg-modal-card)] border border-[var(--border-subtle)] p-3.5 space-y-2">
              <div className="font-mono text-[10px] uppercase tracking-wider font-semibold text-[var(--text-secondary)]">
                2. Estrategia de Retención
              </div>
              <div className="space-y-1.5">
                {KEEP_STRATEGIES.map((s) => (
                  <label
                    key={s.value}
                    className={`flex items-start gap-2.5 p-2 rounded border cursor-pointer transition-colors ${
                      keepStrategy === s.value
                        ? "bg-[var(--accent-soft)] border-[var(--accent-border)]"
                        : "bg-[var(--bg-input)] border-[var(--border-subtle)] hover:border-[var(--border-strong)]"
                    }`}
                  >
                    <input
                      type="radio"
                      name="keep-strategy"
                      value={s.value}
                      checked={keepStrategy === s.value}
                      onChange={() => setKeepStrategy(s.value)}
                      className="mt-0.5 accent-[var(--accent-primary)]"
                    />
                    <div className="min-w-0">
                      <div className="text-xs font-medium text-[var(--text-primary)]">
                        {s.label}
                      </div>
                      <div className="text-[10px] font-mono text-[var(--text-secondary)]">
                        {s.desc}
                      </div>
                    </div>
                  </label>
                ))}
              </div>
            </div>
          </div>

          {/* Telemetry */}
          {error ? (
            <div className="p-3 rounded-lg bg-[var(--state-error-bg)] border border-[var(--state-error-border)] text-[var(--state-error-text)] font-mono text-xs flex items-center gap-2">
              <AlertTriangle className="w-4 h-4 shrink-0" />
              <span>{error}</span>
            </div>
          ) : (
            <div className="rounded-lg bg-[var(--bg-modal-card)] border border-[var(--border-subtle)] p-3.5">
              <div className="flex flex-wrap items-center justify-between gap-3 mb-3">
                <div className="flex items-center gap-3 font-mono text-xs">
                  {isLoading ? (
                    <span className="inline-flex items-center gap-1.5 text-[var(--text-secondary)]">
                      <RefreshCw className="w-3.5 h-3.5 animate-spin text-[var(--accent-primary)]" />
                      Analizando duplicados...
                    </span>
                  ) : duplicateRows === 0 ? (
                    <span className="inline-flex items-center gap-1.5 text-[var(--state-sanitized-text)] font-semibold">
                      <CheckCircle2 className="w-4 h-4" />
                      No se detectaron filas duplicadas bajo este criterio.
                    </span>
                  ) : (
                    <>
                      <span className="px-2.5 py-1 rounded bg-[var(--state-error-bg)] border border-[var(--state-error-border)] text-[var(--state-error-text)] font-bold">
                        {duplicateRows} fila(s) duplicada(s) a eliminar
                      </span>
                      <span className="text-[var(--text-secondary)]">
                        en{" "}
                        <strong className="text-[var(--text-primary)]">
                          {groupsWithDups}
                        </strong>{" "}
                        grupo(s)
                      </span>
                    </>
                  )}
                </div>
              </div>

              {!isLoading && samples.length > 0 && (
                <div className="max-h-48 overflow-auto rounded border border-[var(--border-grid)] bg-[var(--bg-grid-row-even)]">
                  <table className="w-full border-collapse text-left font-mono text-[11px]">
                    <thead className="sticky top-0 bg-[var(--bg-grid-header)] border-b border-[var(--border-grid)]">
                      <tr>
                        {columns.map((col) => (
                          <th
                            key={col}
                            className="px-2.5 py-1.5 text-[var(--text-secondary)] font-medium border-r border-[var(--border-grid)] whitespace-nowrap"
                          >
                            {col}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[var(--border-grid)]">
                      {samples.map((row, idx) => (
                        <tr
                          key={idx}
                          className="hover:bg-[var(--bg-grid-row-hover)]"
                        >
                          {columns.map((col) => (
                            <td
                              key={col}
                              className="px-2.5 py-1 border-r border-[var(--border-grid)] max-w-[180px] truncate text-[var(--text-primary)]"
                            >
                              {row[col] === null || row[col] === undefined ? (
                                <span className="text-[var(--state-warn-text)] font-semibold text-[10px]">
                                  NULL
                                </span>
                              ) : (
                                String(row[col])
                              )}
                            </td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          )}
        </div>

        {/* Footer */}
        <div className="px-5 py-3 bg-[var(--bg-modal-header)] border-t border-[var(--border-subtle)] flex items-center justify-between gap-3 shrink-0">
          <button
            type="button"
            onClick={onClose}
            disabled={isApplying}
            className="px-3.5 py-2 rounded-lg bg-[var(--bg-surface)] hover:bg-[var(--bg-surface-hover)] border border-[var(--border-subtle)] font-mono text-xs text-[var(--text-primary)] transition-colors"
          >
            Cerrar
          </button>

          <div className="flex items-center gap-2.5">
            <button
              type="button"
              disabled={!canSubmit}
              onClick={() =>
                onPreviewDiff(
                  null,
                  "drop_duplicates",
                  { subset: effectiveSubset, keep: keepStrategy },
                  `Eliminar duplicados (${mode === "exact" ? "Exactos" : selectedCols.join(", ")})`
                )
              }
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-[var(--bg-surface)] hover:bg-[var(--bg-surface-hover)] border border-[var(--border-subtle)] hover:border-[var(--accent-border)] font-mono text-xs font-semibold text-[var(--text-primary)] transition-colors disabled:opacity-40"
            >
              <GitCompare className="w-3.5 h-3.5 text-[var(--accent-primary)]" />
              Vista Previa Diff
            </button>

            <button
              type="button"
              disabled={!canSubmit}
              onClick={() =>
                onApplyDrop({
                  subset: effectiveSubset,
                  keep: keepStrategy,
                })
              }
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-[var(--state-error-accent)] hover:opacity-90 text-white font-mono text-xs font-bold transition-opacity disabled:opacity-40"
            >
              {isApplying ? (
                <RefreshCw className="w-3.5 h-3.5 animate-spin" />
              ) : (
                <Trash2 className="w-3.5 h-3.5" />
              )}
              Eliminar Duplicados
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
