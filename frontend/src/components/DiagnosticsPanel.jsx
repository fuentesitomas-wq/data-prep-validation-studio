import React from "react";
import {
  Activity,
  AlertOctagon,
  AlertTriangle,
  Crosshair,
  Hash,
  Type,
  Calendar,
  Mail,
  ToggleLeft,
  CircleOff,
} from "lucide-react";

const ALERT_META = {
  EMPTY_COLUMN: {
    label: "EMPTY",
    severity: "red",
    title: "Columna 100% vacía (sin valores útiles)",
  },
  MIXED_TYPES: {
    label: "MIXED_TYPES",
    severity: "red",
    title: "Valores incompatibles mezclados dentro del tipo inferido (>0% y <20%)",
  },
  VALIDATION_ERRORS: {
    label: "VALIDATION_ERRORS",
    severity: "red",
    title: "Celdas que fallaron una regla de validación o conversión de tipo",
  },
  HIGH_NULLS: {
    label: "HIGH_NULLS",
    severity: "amber",
    title: "Porcentaje elevado de valores nulos (>= 20%)",
  },
  CONSTANT_COLUMN: {
    label: "CONSTANT",
    severity: "amber",
    title: "Columna constante con un único valor distinto",
  },
  UNNAMED_COLUMN: {
    label: "UNNAMED",
    severity: "amber",
    title: "El encabezado original estaba vacío y fue renombrado automáticamente",
  },
};

function getScorePalette(score, isExcel) {
  if (score > 85) {
    return isExcel
      ? {
          stroke: "#107C41",
          text: "#0B6A0B",
          bg: "#DFF6DD",
          border: "#107C10",
        }
      : {
          stroke: "#00FF94",
          text: "#00FF94",
          bg: "rgba(0, 255, 148, 0.10)",
          border: "rgba(0, 255, 148, 0.30)",
        };
  }
  if (score >= 60) {
    return isExcel
      ? {
          stroke: "#C19C00",
          text: "#795E00",
          bg: "#FFF4CE",
          border: "#C19C00",
        }
      : {
          stroke: "#F59E0B",
          text: "#F59E0B",
          bg: "rgba(245, 158, 11, 0.12)",
          border: "rgba(245, 158, 11, 0.35)",
        };
  }
  return isExcel
    ? {
        stroke: "#C50F1F",
        text: "#A4262C",
        bg: "#FDE7E9",
        border: "#C50F1F",
      }
    : {
        stroke: "#EF4444",
        text: "#EF4444",
        bg: "rgba(239, 68, 68, 0.12)",
        border: "rgba(239, 68, 68, 0.35)",
      };
}

function getScoreLabel(score) {
  if (score > 85) return "SALUDABLE";
  if (score >= 60) return "REQUIERE LIMPIEZA";
  return "CRÍTICO";
}

function TypeIcon({ type }) {
  switch (type) {
    case "Integer":
    case "Float":
      return <Hash className="w-3 h-3" />;
    case "Date":
      return <Calendar className="w-3 h-3" />;
    case "Email":
      return <Mail className="w-3 h-3" />;
    case "Boolean":
      return <ToggleLeft className="w-3 h-3" />;
    case "Empty":
      return <CircleOff className="w-3 h-3" />;
    default:
      return <Type className="w-3 h-3" />;
  }
}

function HealthGauge({ score, isExcel }) {
  const clamped = Math.max(0, Math.min(100, Number(score) || 0));
  const radius = 34;
  const circumference = 2 * Math.PI * radius;
  const strokeDashoffset = circumference - (clamped / 100) * circumference;
  const palette = getScorePalette(clamped, isExcel);

  return (
    <div className="relative w-20 h-20 shrink-0 flex items-center justify-center">
      <svg className="w-20 h-20 -rotate-90" viewBox="0 0 84 84">
        <circle
          cx="42"
          cy="42"
          r={radius}
          fill="none"
          stroke={isExcel ? "#E1DFDD" : "#2A2A2A"}
          strokeWidth="6"
        />
        <circle
          cx="42"
          cy="42"
          r={radius}
          fill="none"
          stroke={palette.stroke}
          strokeWidth="6"
          strokeLinecap="round"
          strokeDasharray={circumference}
          strokeDashoffset={strokeDashoffset}
          style={{
            transition: "stroke-dashoffset 450ms ease, stroke 300ms ease",
            filter: isExcel
              ? "none"
              : `drop-shadow(0 0 6px ${palette.stroke}55)`,
          }}
        />
      </svg>
      <div className="absolute inset-0 flex flex-col items-center justify-center">
        <span
          className="font-mono text-lg font-bold leading-none"
          style={{ color: palette.text }}
        >
          {clamped.toFixed(1)}
        </span>
        <span className="font-mono text-[9px] text-[var(--text-muted)] mt-0.5">
          /100
        </span>
      </div>
    </div>
  );
}

export default function DiagnosticsPanel({
  theme = "dark",
  profile,
  selectedColumn,
  onSelectColumn,
}) {
  const isExcel = theme === "excel";
  const columns = profile?.columns || [];
  const overallScore = profile?.overall_health_score ?? 0;
  const totalAlerts = columns.reduce(
    (sum, col) => sum + (col.alerts?.length || 0),
    0
  );
  const criticalCols = columns.filter((col) => col.health_score < 60).length;
  const overallPalette = getScorePalette(overallScore, isExcel);

  return (
    <aside className="w-[330px] xl:w-[360px] shrink-0 bg-[var(--bg-panel)] border-l border-[var(--border-subtle)] flex flex-col h-full overflow-hidden">
      {/* Header & Global Health Score */}
      <div className="p-4 border-b border-[var(--border-subtle)] bg-[var(--bg-panel-header)] shrink-0">
        <div className="flex items-center justify-between mb-3">
          <div className="flex items-center gap-2">
            <Activity className="w-4 h-4 text-[var(--accent-primary)]" />
            <h2 className="text-xs font-mono font-semibold uppercase tracking-widest text-[var(--text-primary)]">
              Inspector Rayos X
            </h2>
          </div>
          <span
            className="font-mono text-[10px] font-semibold px-2 py-0.5 rounded border"
            style={{
              color: overallPalette.text,
              borderColor: overallPalette.border,
              backgroundColor: overallPalette.bg,
            }}
          >
            {getScoreLabel(overallScore)}
          </span>
        </div>

        <div className="flex items-center gap-4">
          <HealthGauge score={overallScore} isExcel={isExcel} />
          <div className="flex-1 min-w-0">
            <div className="text-xs font-medium text-[var(--text-primary)]">
              Health Score Global
            </div>
            <p className="text-[11px] text-[var(--text-secondary)] mt-0.5 leading-snug">
              Promedio ponderado de completitud, consistencia de tipos y validaciones.
            </p>
            <div className="mt-2.5 grid grid-cols-3 gap-1.5 font-mono">
              <div className="rounded bg-[var(--bg-input)] border border-[var(--border-subtle)] px-2 py-1">
                <div className="text-[9px] text-[var(--text-muted)] uppercase">
                  Cols
                </div>
                <div className="text-xs font-semibold text-[var(--text-primary)]">
                  {columns.length}
                </div>
              </div>
              <div className="rounded bg-[var(--bg-input)] border border-[var(--border-subtle)] px-2 py-1">
                <div className="text-[9px] text-[var(--text-muted)] uppercase">
                  Alertas
                </div>
                <div
                  className={`text-xs font-semibold ${
                    totalAlerts > 0
                      ? "text-[var(--state-warn-text)]"
                      : "text-[var(--accent-primary)]"
                  }`}
                >
                  {totalAlerts}
                </div>
              </div>
              <div className="rounded bg-[var(--bg-input)] border border-[var(--border-subtle)] px-2 py-1">
                <div className="text-[9px] text-[var(--text-muted)] uppercase">
                  Crít.
                </div>
                <div
                  className={`text-xs font-semibold ${
                    criticalCols > 0
                      ? "text-[var(--state-error-text)]"
                      : "text-[var(--accent-primary)]"
                  }`}
                >
                  {criticalCols}
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>

      {/* Column List Header */}
      <div className="px-4 py-2 border-b border-[var(--border-subtle)] bg-[var(--bg-subbar)] flex items-center justify-between shrink-0">
        <span className="text-[10px] font-mono uppercase tracking-wider text-[var(--text-muted)]">
          Diagnóstico por columna ({columns.length})
        </span>
        <span className="text-[10px] font-mono text-[var(--text-muted)] flex items-center gap-1">
          <Crosshair className="w-3 h-3" /> Clic para editar
        </span>
      </div>

      {/* Scrollable Column Cards */}
      <div className="flex-1 overflow-y-auto p-3 space-y-2.5">
        {columns.length === 0 ? (
          <div className="text-center py-10 font-mono text-xs text-[var(--text-muted)]">
            Sin columnas detectadas en la fila de encabezado actual.
          </div>
        ) : (
          columns.map((col, idx) => {
            const completeness = Math.max(
              0,
              Math.min(100, 100 - (col.null_pct ?? 0))
            );
            const colPalette = getScorePalette(col.health_score, isExcel);
            const isSelected = selectedColumn === col.name;
            const invalidCount = col.invalid_count ?? 0;

            return (
              <button
                key={col.name}
                type="button"
                onClick={() => onSelectColumn(col.name)}
                className={`w-full text-left rounded-lg border p-3 transition-all group ${
                  isSelected
                    ? isExcel
                      ? "bg-[#E6F2EB] border-[#107C41] ring-1 ring-[#107C41]/30"
                      : "bg-[#222925] border-[#00FF94] ring-1 ring-[#00FF94]/40 shadow-[0_0_18px_rgba(0,255,148,0.14)]"
                    : "bg-[var(--bg-surface)] border-[var(--border-subtle)] hover:border-[var(--border-strong)] hover:bg-[var(--bg-surface-hover)]"
                }`}
              >
                {/* Top row: Name + Health Score */}
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-1.5">
                      <span className="font-mono text-[10px] text-[var(--text-muted)]">
                        {String(idx + 1).padStart(2, "0")}
                      </span>
                      <span
                        className={`text-xs font-semibold truncate transition-colors ${
                          isSelected
                            ? "text-[var(--accent-primary)]"
                            : "text-[var(--text-primary)] group-hover:text-[var(--accent-primary)]"
                        }`}
                        title={col.name}
                      >
                        {col.name}
                      </span>
                      {isSelected && (
                        <span className="px-1 py-0.2 rounded bg-[var(--accent-soft)] border border-[var(--accent-border)] font-mono text-[9px] font-semibold text-[var(--accent-primary)] shrink-0">
                          ACTIVA
                        </span>
                      )}
                    </div>
                  </div>
                  <span
                    className="font-mono text-xs font-bold shrink-0 px-1.5 py-0.5 rounded"
                    style={{
                      color: colPalette.text,
                      backgroundColor: colPalette.bg,
                    }}
                  >
                    {col.health_score.toFixed(1)}
                  </span>
                </div>

                {/* Type badge + Cardinality */}
                <div className="mt-2 flex items-center justify-between gap-2">
                  <span
                    className={`inline-flex items-center gap-1 px-2 py-0.5 rounded font-mono text-[10px] font-medium border ${
                      col.inferred_type === "Empty"
                        ? "bg-[var(--state-error-bg)] text-[var(--state-error-text)] border-[var(--state-error-border)]"
                        : "bg-[var(--bg-surface-alt)] text-[var(--text-secondary)] border-[var(--border-subtle)]"
                    }`}
                  >
                    <TypeIcon type={col.inferred_type} />
                    {col.inferred_type}
                  </span>

                  <span className="font-mono text-[11px] text-[var(--text-secondary)]">
                    <span className="text-[var(--text-primary)] font-medium">
                      {col.unique_count}
                    </span>{" "}
                    únicos{" "}
                    <span className="text-[var(--text-muted)]">
                      ({col.cardinality_pct.toFixed(1)}%)
                    </span>
                  </span>
                </div>

                {/* Completeness bar */}
                <div className="mt-2.5">
                  <div className="flex items-center justify-between font-mono text-[10px] mb-1">
                    <span className="text-[var(--text-muted)]">Completitud</span>
                    <span className="text-[var(--text-secondary)]">
                      {completeness.toFixed(1)}%{" "}
                      <span
                        className={
                          col.null_count > 0
                            ? "text-[var(--state-warn-text)] font-semibold"
                            : "text-[var(--text-muted)]"
                        }
                      >
                        ({col.null_count} nulos)
                      </span>
                    </span>
                  </div>
                  <div className="h-1.5 w-full rounded-full bg-[var(--border-subtle)] overflow-hidden">
                    <div
                      className="h-full rounded-full transition-all duration-300"
                      style={{
                        width: `${completeness}%`,
                        backgroundColor:
                          completeness === 0
                            ? isExcel
                              ? "#C50F1F"
                              : "#EF4444"
                            : completeness < 80
                            ? isExcel
                              ? "#C19C00"
                              : "#F59E0B"
                            : isExcel
                            ? "#107C41"
                            : "#10B981",
                      }}
                    />
                  </div>
                </div>

                {/* Alert Badges & Invalid Count */}
                {((col.alerts && col.alerts.length > 0) ||
                  invalidCount > 0) && (
                  <div className="mt-2.5 flex flex-wrap gap-1.5">
                    {invalidCount > 0 && (
                      <span
                        title={`${invalidCount} fila(s) con errores de validación o parseo`}
                        className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded font-mono text-[10px] font-bold tracking-wide border bg-[var(--state-error-bg)] text-[var(--state-error-text)] border-[var(--state-error-border)]"
                      >
                        <AlertOctagon className="w-2.5 h-2.5" />
                        {invalidCount} inválidos
                      </span>
                    )}
                    {(col.alerts || []).map((code) => {
                      const meta = ALERT_META[code] || {
                        label: code,
                        severity: "amber",
                        title: code,
                      };
                      const isRed = meta.severity === "red";
                      return (
                        <span
                          key={code}
                          title={meta.title}
                          className={`inline-flex items-center gap-1 px-1.5 py-0.5 rounded font-mono text-[10px] font-semibold tracking-wide border ${
                            isRed
                              ? "bg-[var(--state-error-bg)] text-[var(--state-error-text)] border-[var(--state-error-border)]"
                              : "bg-[var(--state-warn-bg)] text-[var(--state-warn-text)] border-[var(--state-warn-border)]"
                          }`}
                        >
                          {isRed ? (
                            <AlertOctagon className="w-2.5 h-2.5" />
                          ) : (
                            <AlertTriangle className="w-2.5 h-2.5" />
                          )}
                          {meta.label}
                        </span>
                      );
                    })}
                  </div>
                )}

                {/* Sample values */}
                {col.sample_values && col.sample_values.length > 0 && (
                  <div className="mt-2.5 pt-2 border-t border-[var(--border-subtle)] flex flex-wrap gap-1">
                    {col.sample_values.map((sample, sIdx) => (
                      <span
                        key={sIdx}
                        title={sample}
                        className="max-w-[140px] truncate px-1.5 py-0.5 rounded bg-[var(--bg-input)] border border-[var(--border-subtle)] font-mono text-[10px] text-[var(--text-secondary)]"
                      >
                        {sample}
                      </span>
                    ))}
                  </div>
                )}
              </button>
            );
          })
        )}
      </div>
    </aside>
  );
}
