import React from "react";
import {
  GitCompare,
  X,
  Check,
  RefreshCw,
  AlertOctagon,
  Trash2,
  CheckCircle2,
} from "lucide-react";

function renderValueCell(val, variant) {
  if (val === null || val === undefined || val === "") {
    return (
      <span className="inline-flex items-center px-1.5 py-0.5 rounded font-mono text-[10px] font-semibold bg-[var(--state-warn-bg)] text-[var(--state-warn-text)] border border-[var(--state-warn-border)]">
        NULL
      </span>
    );
  }

  if (variant === "before") {
    return (
      <span className="font-mono text-xs text-[var(--state-error-text)] line-through decoration-[var(--state-error-accent)] break-all">
        {val}
      </span>
    );
  }

  return (
    <span className="font-mono text-xs text-[var(--accent-primary)] font-semibold break-all">
      {val}
    </span>
  );
}

export default function DiffPreviewModal({
  isOpen,
  title,
  diffData,
  isLoading,
  isApplying,
  error,
  onCancel,
  onConfirm,
}) {
  if (!isOpen) return null;

  const summary = diffData?.summary || {
    modified_cells: 0,
    dropped_rows: 0,
    anomalies_flagged: 0,
  };
  const samples = diffData?.samples || [];
  const totalImpact =
    summary.modified_cells + summary.dropped_rows + summary.anomalies_flagged;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-[var(--bg-backdrop)] backdrop-blur-sm p-4">
      <div className="w-full max-w-4xl max-h-[85vh] flex flex-col rounded-xl bg-[var(--bg-modal)] border border-[var(--border-subtle)] shadow-2xl overflow-hidden">
        {/* Header */}
        <div className="px-5 py-3.5 bg-[var(--bg-modal-header)] border-b border-[var(--border-subtle)] flex items-center justify-between gap-3 shrink-0">
          <div className="flex items-center gap-2.5 min-w-0">
            <div className="w-8 h-8 rounded-lg bg-[var(--accent-soft)] border border-[var(--accent-border)] flex items-center justify-center shrink-0">
              <GitCompare className="w-4 h-4 text-[var(--accent-primary)]" />
            </div>
            <div className="min-w-0">
              <div className="font-mono text-[10px] uppercase tracking-widest font-semibold text-[var(--accent-primary)]">
                Vista Previa Diff (Dry-Run)
              </div>
              <h3 className="text-sm font-semibold text-[var(--text-primary)] truncate">
                {title || "Simulación de Transformación"}
              </h3>
            </div>
          </div>
          <button
            type="button"
            onClick={onCancel}
            disabled={isApplying}
            className="p-1.5 rounded-lg hover:bg-[var(--bg-surface-hover)] text-[var(--text-secondary)] hover:text-[var(--text-primary)] transition-colors"
            aria-label="Cerrar vista previa"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Summary Telemetry */}
        <div className="px-5 py-3 bg-[var(--bg-surface-alt)] border-b border-[var(--border-subtle)] grid grid-cols-3 gap-3 shrink-0">
          <div className="rounded-lg bg-[var(--bg-input)] border border-[var(--border-subtle)] px-3.5 py-2.5">
            <div className="font-mono text-[10px] uppercase text-[var(--text-muted)]">
              Celdas modificadas
            </div>
            <div className="mt-0.5 font-mono text-lg font-bold text-[var(--accent-primary)]">
              {isLoading ? "..." : summary.modified_cells.toLocaleString("es-CL")}
            </div>
          </div>
          <div className="rounded-lg bg-[var(--bg-input)] border border-[var(--border-subtle)] px-3.5 py-2.5">
            <div className="font-mono text-[10px] uppercase text-[var(--text-muted)]">
              Filas eliminadas
            </div>
            <div className="mt-0.5 font-mono text-lg font-bold text-[var(--state-error-text)]">
              {isLoading ? "..." : summary.dropped_rows.toLocaleString("es-CL")}
            </div>
          </div>
          <div className="rounded-lg bg-[var(--bg-input)] border border-[var(--border-subtle)] px-3.5 py-2.5">
            <div className="font-mono text-[10px] uppercase text-[var(--text-muted)]">
              Anomalías marcadas
            </div>
            <div className="mt-0.5 font-mono text-lg font-bold text-[var(--state-warn-text)]">
              {isLoading
                ? "..."
                : summary.anomalies_flagged.toLocaleString("es-CL")}
            </div>
          </div>
        </div>

        {/* Body */}
        <div className="flex-1 overflow-auto p-5 bg-[var(--bg-modal-body)]">
          {isLoading ? (
            <div className="py-12 flex flex-col items-center justify-center text-[var(--text-secondary)] font-mono text-xs gap-2.5">
              <RefreshCw className="w-6 h-6 text-[var(--accent-primary)] animate-spin" />
              <span>Simulando operación sobre copia segura en memoria...</span>
            </div>
          ) : error ? (
            <div className="p-4 rounded-lg bg-[var(--state-error-bg)] border border-[var(--state-error-border)] text-[var(--state-error-text)] font-mono text-xs flex items-start gap-2.5">
              <AlertOctagon className="w-4 h-4 shrink-0 mt-0.5" />
              <span>{error}</span>
            </div>
          ) : samples.length === 0 ? (
            <div className="py-12 flex flex-col items-center justify-center text-[var(--text-secondary)] font-mono text-xs gap-2">
              <CheckCircle2 className="w-7 h-7 text-[var(--state-sanitized-accent)]" />
              <span>
                Esta operación no produce cambios ni anomalías sobre los datos actuales.
              </span>
            </div>
          ) : (
            <div className="rounded-lg border border-[var(--border-grid)] bg-[var(--bg-grid-row-even)] overflow-hidden">
              <table className="w-full border-collapse text-left">
                <thead className="bg-[var(--bg-grid-header)] border-b border-[var(--border-grid)] font-mono text-[11px] uppercase text-[var(--text-secondary)]">
                  <tr>
                    <th className="px-3 py-2 border-r border-[var(--border-grid)] w-20 text-center">
                      Fila #
                    </th>
                    <th className="px-3 py-2 border-r border-[var(--border-grid)] w-44">
                      Columna
                    </th>
                    <th className="px-3 py-2 border-r border-[var(--border-grid)]">
                      Antes
                    </th>
                    <th className="px-3 py-2">Después</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--border-grid)]">
                  {samples.map((item, idx) => {
                    const displayRowId = item.row_id ?? item.row_index ?? idx;
                    return (
                    <tr
                      key={`${displayRowId}-${item.column}-${idx}`}
                      className="hover:bg-[var(--bg-grid-row-hover)]"
                    >
                      <td className="px-3 py-2 border-r border-[var(--border-grid)] text-center font-mono text-xs text-[var(--text-muted)]">
                        {displayRowId + 1}
                      </td>
                      <td className="px-3 py-2 border-r border-[var(--border-grid)] font-mono text-xs text-[var(--text-primary)] truncate max-w-[180px]">
                        {item.column}
                      </td>
                      <td className="px-3 py-2 border-r border-[var(--border-grid)] max-w-[260px]">
                        {item.status === "anomaly" ? (
                          <span className="font-mono text-xs text-[var(--text-primary)] break-all">
                            {item.before ?? "NULL"}
                          </span>
                        ) : (
                          renderValueCell(item.before, "before")
                        )}
                      </td>
                      <td className="px-3 py-2 max-w-[260px]">
                        {item.status === "dropped" ? (
                          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded font-mono text-[10px] font-bold bg-[var(--state-error-bg)] text-[var(--state-error-text)] border border-[var(--state-error-border)]">
                            <Trash2 className="w-3 h-3" />
                            ELIMINADA
                          </span>
                        ) : item.status === "anomaly" ? (
                          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded font-mono text-[10px] font-bold bg-[var(--state-error-bg)] text-[var(--state-error-text)] border border-[var(--state-error-border)]">
                            <AlertOctagon className="w-3 h-3" />
                            ANOMALÍA
                          </span>
                        ) : (
                          renderValueCell(item.after, "after")
                        )}
                      </td>
                    </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
          {!isLoading && !error && samples.length > 0 && totalImpact > samples.length && (
            <p className="mt-2.5 font-mono text-[11px] text-[var(--text-muted)] text-right">
              Mostrando los primeros {samples.length} registros afectados de {totalImpact} en total.
            </p>
          )}
        </div>

        {/* Footer */}
        <div className="px-5 py-3 bg-[var(--bg-modal-header)] border-t border-[var(--border-subtle)] flex items-center justify-end gap-2.5 shrink-0">
          <button
            type="button"
            onClick={onCancel}
            disabled={isApplying}
            className="px-3.5 py-2 rounded-lg bg-[var(--bg-surface)] hover:bg-[var(--bg-surface-hover)] border border-[var(--border-subtle)] font-mono text-xs text-[var(--text-primary)] transition-colors"
          >
            Cancelar
          </button>
          <button
            type="button"
            onClick={onConfirm}
            disabled={isLoading || isApplying || Boolean(error) || totalImpact === 0}
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-[var(--accent-primary)] hover:bg-[var(--accent-primary-hover)] text-[var(--accent-on-primary)] font-mono text-xs font-bold transition-colors disabled:opacity-40"
          >
            {isApplying ? (
              <RefreshCw className="w-3.5 h-3.5 animate-spin" />
            ) : (
              <Check className="w-3.5 h-3.5" />
            )}
            Confirmar y Aplicar
          </button>
        </div>
      </div>
    </div>
  );
}
