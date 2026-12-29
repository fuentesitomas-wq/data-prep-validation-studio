import React, { useRef, useState } from "react";
import {
  FileCode2,
  FileJson,
  Upload,
  X,
  AlertTriangle,
  CheckCircle2,
  RefreshCw,
  ScrollText,
} from "lucide-react";

export default function RecipeModal({
  isOpen,
  appliedSteps,
  onExportJson,
  onExportPy,
  onApplyRecipe,
  onClose,
}) {
  const fileInputRef = useRef(null);
  const [isApplying, setIsApplying] = useState(false);
  const [warnings, setWarnings] = useState([]);
  const [statusMessage, setStatusMessage] = useState(null);
  const [error, setError] = useState(null);

  if (!isOpen) return null;

  const steps = appliedSteps || [];

  const handleFileChange = async (e) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;

    setError(null);
    setStatusMessage(null);
    setWarnings([]);

    let parsedRecipe;
    try {
      const text = await file.text();
      parsedRecipe = JSON.parse(text);
    } catch {
      setError("El archivo seleccionado no es un JSON válido.");
      return;
    }

    if (!parsedRecipe || !Array.isArray(parsedRecipe.steps)) {
      setError(
        "Formato de receta inválido: se requiere un objeto JSON con el arreglo 'steps'."
      );
      return;
    }

    setIsApplying(true);
    try {
      const res = await onApplyRecipe(parsedRecipe);
      const appliedCount = res?.recipe_applied_count ?? 0;
      const returnedWarnings = res?.warnings || [];
      setWarnings(returnedWarnings);
      setStatusMessage(
        `Receta "${file.name}" aplicada: ${appliedCount} paso(s) ejecutado(s) correctamente.`
      );
    } catch (err) {
      setError(err.message || "Error al aplicar la receta sobre el dataset.");
    } finally {
      setIsApplying(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-[var(--bg-backdrop)] backdrop-blur-sm p-4">
      <div className="w-full max-w-3xl max-h-[86vh] flex flex-col rounded-xl bg-[var(--bg-modal)] border border-[var(--border-subtle)] shadow-2xl overflow-hidden">
        {/* Header */}
        <div className="px-5 py-3.5 bg-[var(--bg-modal-header)] border-b border-[var(--border-subtle)] flex items-center justify-between shrink-0">
          <div className="flex items-center gap-2.5">
            <div className="w-8 h-8 rounded-lg bg-[var(--accent-soft)] border border-[var(--accent-border)] flex items-center justify-center">
              <ScrollText className="w-4 h-4 text-[var(--accent-primary)]" />
            </div>
            <div>
              <div className="font-mono text-[10px] uppercase tracking-widest font-semibold text-[var(--accent-primary)]">
                Módulo 5 — Reproducibilidad &amp; Codegen
              </div>
              <h3 className="text-sm font-semibold text-[var(--text-primary)]">
                Recetas de Limpieza y Exportación Python
              </h3>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            disabled={isApplying}
            className="p-1.5 rounded-lg hover:bg-[var(--bg-surface-hover)] text-[var(--text-secondary)] hover:text-[var(--text-primary)] transition-colors"
            aria-label="Cerrar modal de recetas"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Body */}
        <div className="flex-1 overflow-y-auto p-5 bg-[var(--bg-modal-body)] space-y-5">
          {/* Applied Steps History */}
          <section className="rounded-lg bg-[var(--bg-modal-card)] border border-[var(--border-subtle)] p-4">
            <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
              <div>
                <h4 className="font-mono text-xs font-semibold uppercase tracking-wider text-[var(--text-primary)]">
                  Pasos Aplicados en Esta Sesión ({steps.length})
                </h4>
                <p className="text-[11px] text-[var(--text-secondary)] mt-0.5">
                  Exporta este historial como receta reutilizable (.json) o script Polars independiente (.py).
                </p>
              </div>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={onExportJson}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-[var(--bg-surface-alt)] hover:bg-[var(--bg-surface-hover)] border border-[var(--border-subtle)] hover:border-[var(--accent-border)] font-mono text-xs font-semibold text-[var(--text-primary)] transition-colors"
                >
                  <FileJson className="w-3.5 h-3.5 text-[var(--state-warn-accent)]" />
                  Exportar Receta (.json)
                </button>
                <button
                  type="button"
                  onClick={onExportPy}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-[var(--accent-primary)] hover:bg-[var(--accent-primary-hover)] text-[var(--accent-on-primary)] font-mono text-xs font-bold transition-colors"
                >
                  <FileCode2 className="w-3.5 h-3.5" />
                  Exportar Script Python (.py)
                </button>
              </div>
            </div>

            {steps.length === 0 ? (
              <div className="py-6 text-center rounded border border-dashed border-[var(--border-subtle)] bg-[var(--bg-input)] font-mono text-xs text-[var(--text-muted)]">
                Aún no se han aplicado pasos en esta sesión. Aplica limpiezas o carga una receta previa abajo.
              </div>
            ) : (
              <ol className="max-h-56 overflow-y-auto divide-y divide-[var(--border-subtle)] rounded border border-[var(--border-subtle)] bg-[var(--bg-input)]">
                {steps.map((step, idx) => {
                  const affected =
                    step.affected_count ??
                    (step.sanitized_count || 0) +
                      (step.error_count || 0) +
                      (step.dropped_rows || 0);
                  return (
                    <li
                      key={`${step.operation}-${idx}`}
                      className="px-3 py-2 flex items-center justify-between gap-3 text-xs font-mono"
                    >
                      <div className="flex items-center gap-2.5 min-w-0">
                        <span className="w-6 h-5 rounded bg-[var(--bg-surface-alt)] border border-[var(--border-subtle)] text-[10px] text-[var(--text-secondary)] flex items-center justify-center shrink-0">
                          {idx + 1}
                        </span>
                        <div className="min-w-0">
                          <span className="text-[var(--accent-primary)] font-semibold">
                            {step.operation}
                          </span>
                          <span className="text-[var(--text-muted)] mx-1.5">
                            →
                          </span>
                          <span className="text-[var(--text-primary)]">
                            {step.column || "Dataset completo"}
                          </span>
                        </div>
                      </div>
                      <span className="px-2 py-0.5 rounded bg-[var(--bg-surface-alt)] border border-[var(--border-subtle)] text-[10px] text-[var(--text-secondary)] shrink-0">
                        {affected} afectada(s)
                      </span>
                    </li>
                  );
                })}
              </ol>
            )}
          </section>

          {/* Load & Replay JSON Recipe */}
          <section className="rounded-lg bg-[var(--bg-modal-card)] border border-[var(--border-subtle)] p-4 space-y-3">
            <div className="flex items-center justify-between gap-3">
              <div>
                <h4 className="font-mono text-xs font-semibold uppercase tracking-wider text-[var(--text-primary)]">
                  Cargar Receta (.json)
                </h4>
                <p className="text-[11px] text-[var(--text-secondary)] mt-0.5">
                  Reproduce automáticamente una receta guardada sobre el archivo actual (tolerante a columnas faltantes).
                </p>
              </div>
              <input
                ref={fileInputRef}
                type="file"
                accept=".json,application/json"
                onChange={handleFileChange}
                className="hidden"
              />
              <button
                type="button"
                disabled={isApplying}
                onClick={() => fileInputRef.current?.click()}
                className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-[var(--accent-soft)] hover:bg-[var(--accent-soft-hover)] border border-[var(--accent-border)] text-[var(--accent-primary)] font-mono text-xs font-semibold transition-colors shrink-0 disabled:opacity-50"
              >
                {isApplying ? (
                  <RefreshCw className="w-3.5 h-3.5 animate-spin" />
                ) : (
                  <Upload className="w-3.5 h-3.5" />
                )}
                Seleccionar .json
              </button>
            </div>

            {error && (
              <div className="p-3 rounded-lg bg-[var(--state-error-bg)] border border-[var(--state-error-border)] text-[var(--state-error-text)] font-mono text-xs flex items-start gap-2">
                <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" />
                <span>{error}</span>
              </div>
            )}

            {statusMessage && (
              <div className="p-3 rounded-lg bg-[var(--state-sanitized-bg)] border border-[var(--state-sanitized-border)] text-[var(--state-sanitized-text)] font-mono text-xs flex items-start gap-2">
                <CheckCircle2 className="w-4 h-4 shrink-0 mt-0.5" />
                <span>{statusMessage}</span>
              </div>
            )}

            {warnings.length > 0 && (
              <div className="p-3 rounded-lg bg-[var(--state-warn-bg)] border border-[var(--state-warn-border)] text-[var(--state-warn-text)] font-mono text-xs space-y-1.5">
                <div className="flex items-center gap-1.5 font-semibold">
                  <AlertTriangle className="w-4 h-4 shrink-0" />
                  <span>
                    Advertencias de esquema ({warnings.length} paso(s) omitido(s)):
                  </span>
                </div>
                <ul className="list-disc list-inside space-y-0.5 text-[11px] opacity-90">
                  {warnings.map((w, idx) => (
                    <li key={idx}>{w}</li>
                  ))}
                </ul>
              </div>
            )}
          </section>
        </div>

        {/* Footer */}
        <div className="px-5 py-3 bg-[var(--bg-modal-header)] border-t border-[var(--border-subtle)] flex justify-end shrink-0">
          <button
            type="button"
            onClick={onClose}
            disabled={isApplying}
            className="px-4 py-2 rounded-lg bg-[var(--bg-surface)] hover:bg-[var(--bg-surface-hover)] border border-[var(--border-subtle)] font-mono text-xs text-[var(--text-primary)] transition-colors"
          >
            Cerrar
          </button>
        </div>
      </div>
    </div>
  );
}
