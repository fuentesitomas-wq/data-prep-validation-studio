import React, { useEffect, useState } from "react";
import {
  Sparkles,
  ShieldCheck,
  X,
  Space,
  Eraser,
  Languages,
  CaseSensitive,
  DollarSign,
  Calendar,
  GitMerge,
  Search,
  CheckCircle2,
  AlertOctagon,
  RefreshCw,
  Wand2,
  GitCompare,
  ShieldAlert,
  DatabaseZap,
  TrendingUp,
  MinusCircle,
  CalendarClock,
  Sliders,
  Trash2,
} from "lucide-react";

const VALIDATION_RULES = [
  { value: "email", label: "Email (RFC-5322)" },
  { value: "rut_cl", label: "RUT Chileno (Mód. 11)" },
  { value: "phone", label: "Teléfono Internacional / LATAM" },
  { value: "postal_code", label: "Código Postal" },
  { value: "custom_regex", label: "RegEx Personalizado" },
];

const FAKE_NULL_PILLS = [
  { id: "n/a", label: "N/A", tokens: ["n/a", "na"] },
  { id: "null", label: "null", tokens: ["null", "none"] },
  { id: "-", label: "-", tokens: ["-", "--"] },
  {
    id: "sin_info",
    label: "Sin información",
    tokens: ["sin informacion", "sin información"],
  },
  { id: "s/i", label: "S/I", tokens: ["s/i"] },
  { id: "#n/a", label: "#N/A", tokens: ["#n/a", "nan"] },
];

const IMPUTE_STRATEGIES = [
  { value: "fixed", label: "Valor fijo" },
  { value: "mean", label: "Media (Mean)" },
  { value: "median", label: "Mediana (Median)" },
  { value: "mode", label: "Moda (Mode)" },
  { value: "ffill", label: "Forward-Fill (ffill)" },
];

function DiffIconButton({ onClick, disabled, title = "Vista Previa Diff" }) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      title={title}
      className="px-2 py-2 rounded bg-[var(--bg-input)] hover:bg-[var(--bg-surface-hover)] border border-[var(--border-subtle)] hover:border-[var(--accent-border)] text-[var(--text-secondary)] hover:text-[var(--accent-primary)] transition-colors shrink-0 disabled:opacity-40"
    >
      <GitCompare className="w-3.5 h-3.5" />
    </button>
  );
}

export default function TransformPanel({
  column,
  columnProfile,
  cellState,
  isTransforming,
  lastOperation,
  onTransform,
  onPreviewDiff,
  onFetchFuzzyGroups,
  onClose,
}) {
  const [activeTab, setActiveTab] = useState("clean");
  const [dayfirst, setDayfirst] = useState(true);
  const [validationRule, setValidationRule] = useState("rut_cl");
  const [customPattern, setCustomPattern] = useState("");
  const [fuzzyThreshold, setFuzzyThreshold] = useState(82);
  const [fuzzyGroups, setFuzzyGroups] = useState(null);
  const [isScanningFuzzy, setIsScanningFuzzy] = useState(false);
  const [localError, setLocalError] = useState(null);

  // Module 4 states
  const [activeFakePills, setActiveFakePills] = useState(() =>
    FAKE_NULL_PILLS.map((p) => p.id)
  );
  const [extraNullTokens, setExtraNullTokens] = useState("");
  const [imputeStrategy, setImputeStrategy] = useState("fixed");
  const [imputeFixedVal, setImputeFixedVal] = useState("");
  const [rangeMin, setRangeMin] = useState("");
  const [rangeMax, setRangeMax] = useState("");

  useEffect(() => {
    setFuzzyGroups(null);
    setLocalError(null);
    const inferred = columnProfile?.inferred_type;
    if (inferred === "Email") {
      setValidationRule("email");
    } else if (column?.toLowerCase().includes("rut")) {
      setValidationRule("rut_cl");
    }
  }, [column]);

  const sanitizedCount = cellState?.sanitized?.length || 0;
  const errorCount = cellState?.error?.length || 0;

  const runTransform = async (operation, params = {}) => {
    setLocalError(null);
    try {
      await onTransform(column, operation, params);
      if (operation === "apply_fuzzy_mapping") {
        setIsScanningFuzzy(true);
        try {
          const refreshed = await onFetchFuzzyGroups(column, fuzzyThreshold);
          setFuzzyGroups(refreshed.groups || []);
        } finally {
          setIsScanningFuzzy(false);
        }
      }
    } catch (err) {
      setLocalError(err.message || "Error al ejecutar la transformación.");
    }
  };

  const triggerDiff = (operation, params = {}, label = operation) => {
    setLocalError(null);
    onPreviewDiff(column, operation, params, `${label} — ${column}`);
  };

  const handleScanFuzzy = async () => {
    setLocalError(null);
    setIsScanningFuzzy(true);
    try {
      const data = await onFetchFuzzyGroups(column, fuzzyThreshold);
      setFuzzyGroups(data.groups || []);
    } catch (err) {
      setLocalError(err.message || "Error al buscar variantes similares.");
    } finally {
      setIsScanningFuzzy(false);
    }
  };

  const buildGroupMappings = (group) => {
    const mappings = {};
    for (const variant of group.variants) {
      if (variant.value !== group.canonical) {
        mappings[variant.value] = group.canonical;
      }
    }
    return mappings;
  };

  const buildAllGroupsMappings = () => {
    const mappings = {};
    for (const group of fuzzyGroups || []) {
      for (const variant of group.variants) {
        if (variant.value !== group.canonical) {
          mappings[variant.value] = group.canonical;
        }
      }
    }
    return mappings;
  };

  const handleValidate = (e) => {
    e.preventDefault();
    if (validationRule === "custom_regex" && !customPattern.trim()) {
      setLocalError("Ingresa una expresión regular antes de validar.");
      return;
    }
    runTransform("validate_column_rule", {
      rule: validationRule,
      custom_pattern:
        validationRule === "custom_regex" ? customPattern : undefined,
    });
  };

  const buildFakeNullParams = () => {
    const tokens = [""];
    for (const pill of FAKE_NULL_PILLS) {
      if (activeFakePills.includes(pill.id)) {
        tokens.push(...pill.tokens);
      }
    }
    const extra_tokens = extraNullTokens
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);
    return { tokens, extra_tokens };
  };

  const toggleFakePill = (id) => {
    setActiveFakePills((prev) =>
      prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id]
    );
  };

  const buildImputeParams = () => ({
    strategy: imputeStrategy,
    fill_value: imputeStrategy === "fixed" ? imputeFixedVal : undefined,
  });

  const buildRangeParams = () => ({
    rule: "range",
    min: rangeMin.trim() !== "" ? rangeMin.trim() : null,
    max: rangeMax.trim() !== "" ? rangeMax.trim() : null,
  });

  return (
    <aside className="w-[345px] xl:w-[375px] shrink-0 bg-[var(--bg-panel)] border-r border-[var(--border-subtle)] flex flex-col h-full overflow-hidden">
      {/* Header */}
      <div className="px-4 py-3 bg-[var(--bg-panel-header)] border-b border-[var(--border-subtle)] shrink-0">
        <div className="flex items-start justify-between gap-2">
          <div className="min-w-0">
            <div className="flex items-center gap-1.5 text-[10px] font-mono uppercase tracking-widest font-semibold text-[var(--accent-primary)]">
              <Wand2 className="w-3 h-3" />
              <span>Inspector de Transformación</span>
            </div>
            <h3
              className="mt-1 text-sm font-semibold text-[var(--text-primary)] truncate"
              title={column}
            >
              {column}
            </h3>
          </div>
          <div className="flex items-center gap-1 shrink-0">
            <button
              type="button"
              disabled={isTransforming}
              onClick={() =>
                triggerDiff("drop_column", {}, "Eliminar Columna")
              }
              title="Vista Previa Diff antes de eliminar columna"
              className="p-1.5 rounded bg-[var(--bg-input)] hover:bg-[var(--bg-surface-hover)] border border-[var(--border-subtle)] hover:border-[var(--state-error-border)] text-[var(--text-secondary)] hover:text-[var(--state-error-text)] transition-colors disabled:opacity-40"
            >
              <GitCompare className="w-3.5 h-3.5" />
            </button>
            <button
              type="button"
              disabled={isTransforming}
              onClick={async () => {
                const confirmed = window.confirm(
                  `¿Eliminar la columna "${column}" del dataset? (Puedes revertirlo con Ctrl+Z)`
                );
                if (!confirmed) return;
                await runTransform("drop_column");
                onClose?.();
              }}
              title={`Eliminar la columna "${column}" del dataset`}
              className="inline-flex items-center gap-1 px-2 py-1 rounded bg-[var(--state-error-bg)] hover:bg-[var(--state-error-bg-hover)] border border-[var(--state-error-border)] font-mono text-[10px] font-semibold text-[var(--state-error-btn-text)] transition-colors disabled:opacity-40"
            >
              <Trash2 className="w-3 h-3 text-[var(--state-error-accent)] shrink-0" />
              <span>Eliminar Columna</span>
            </button>
            <button
              type="button"
              onClick={onClose}
              className="p-1 rounded hover:bg-[var(--bg-surface-hover)] text-[var(--text-secondary)] hover:text-[var(--text-primary)] transition-colors"
              title="Cerrar panel de transformación"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        </div>

        {/* Telemetry pills for selected column */}
        <div className="mt-2.5 flex flex-wrap items-center gap-1.5 font-mono text-[10px]">
          <span className="px-2 py-0.5 rounded bg-[var(--bg-input)] border border-[var(--border-subtle)] text-[var(--text-secondary)]">
            Tipo: {columnProfile?.inferred_type || "String"}
          </span>
          {sanitizedCount > 0 && (
            <span className="px-2 py-0.5 rounded bg-[var(--state-sanitized-bg)] border border-[var(--state-sanitized-border)] text-[var(--state-sanitized-text)] font-semibold">
              {sanitizedCount} saneadas
            </span>
          )}
          {errorCount > 0 && (
            <span className="px-2 py-0.5 rounded bg-[var(--state-error-bg)] border border-[var(--state-error-border)] text-[var(--state-error-text)] font-semibold">
              {errorCount} errores
            </span>
          )}
        </div>
      </div>

      {/* 3 Tabs */}
      <div className="grid grid-cols-3 border-b border-[var(--border-subtle)] bg-[var(--bg-toolbar)] shrink-0">
        <button
          type="button"
          onClick={() => setActiveTab("clean")}
          className={`flex items-center justify-center gap-1 py-2.5 px-1 text-[11px] font-mono font-semibold border-b-2 transition-colors ${
            activeTab === "clean"
              ? "border-[var(--accent-primary)] text-[var(--accent-primary)] bg-[var(--bg-surface)]"
              : "border-transparent text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
          }`}
        >
          <Sparkles className="w-3 h-3 shrink-0" />
          <span className="truncate">Limpieza</span>
        </button>
        <button
          type="button"
          onClick={() => setActiveTab("validate")}
          className={`flex items-center justify-center gap-1 py-2.5 px-1 text-[11px] font-mono font-semibold border-b-2 transition-colors ${
            activeTab === "validate"
              ? "border-[var(--accent-primary)] text-[var(--accent-primary)] bg-[var(--bg-surface)]"
              : "border-transparent text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
          }`}
        >
          <ShieldCheck className="w-3 h-3 shrink-0" />
          <span className="truncate">Tipos/Valid.</span>
        </button>
        <button
          type="button"
          onClick={() => setActiveTab("integrity")}
          className={`flex items-center justify-center gap-1 py-2.5 px-1 text-[11px] font-mono font-semibold border-b-2 transition-colors ${
            activeTab === "integrity"
              ? "border-[var(--accent-primary)] text-[var(--accent-primary)] bg-[var(--bg-surface)]"
              : "border-transparent text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
          }`}
        >
          <DatabaseZap className="w-3 h-3 shrink-0" />
          <span className="truncate">Integridad</span>
        </button>
      </div>

      {/* Inline feedback / error */}
      {localError && (
        <div className="mx-3 mt-3 px-3 py-2 rounded border border-[var(--state-error-border)] bg-[var(--state-error-bg)] text-[var(--state-error-text)] font-mono text-[11px] flex items-start gap-2 shrink-0">
          <AlertOctagon className="w-3.5 h-3.5 mt-0.5 shrink-0" />
          <span>{localError}</span>
        </div>
      )}

      {lastOperation && lastOperation.column === column && !localError && (
        <div className="mx-3 mt-3 px-3 py-2 rounded border border-[var(--border-subtle)] bg-[var(--bg-surface)] font-mono text-[11px] flex items-center justify-between shrink-0">
          <span className="text-[var(--text-secondary)] truncate mr-2">
            Última acción:{" "}
            <strong className="text-[var(--text-primary)]">
              {lastOperation.operation}
            </strong>
          </span>
          <div className="flex items-center gap-1.5 shrink-0 font-semibold">
            <span className="text-[var(--state-sanitized-text)]">
              +{lastOperation.sanitized_count}
            </span>
            {lastOperation.error_count > 0 && (
              <span className="text-[var(--state-error-text)]">
                / {lastOperation.error_count} err
              </span>
            )}
          </div>
        </div>
      )}

      {/* Tab Body */}
      <div className="flex-1 overflow-y-auto p-3.5 space-y-4">
        {activeTab === "clean" && (
          <>
            {/* Quick Structural Sanitization */}
            <section className="rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] p-3 space-y-2">
              <div className="flex items-center justify-between">
                <span className="text-[10px] font-mono uppercase tracking-wider text-[var(--text-secondary)] font-semibold">
                  Sanitización de Texto (Mód. 2)
                </span>
                <span className="text-[9px] font-mono text-[var(--text-muted)]">
                  <GitCompare className="w-2.5 h-2.5 inline mr-0.5" />
                  Diff
                </span>
              </div>

              <div className="flex items-stretch gap-1.5">
                <button
                  type="button"
                  disabled={isTransforming}
                  onClick={() => runTransform("clean_whitespace")}
                  className="flex-1 flex items-center gap-2.5 px-3 py-2 rounded bg-[var(--bg-surface-alt)] hover:bg-[var(--bg-surface-hover)] border border-[var(--border-subtle)] hover:border-[var(--accent-border)] text-left transition-colors disabled:opacity-50"
                >
                  <Space className="w-4 h-4 text-[var(--accent-primary)] shrink-0" />
                  <div className="min-w-0">
                    <div className="text-xs font-medium text-[var(--text-primary)]">
                      Trim + Colapsar Espacios
                    </div>
                    <div className="text-[10px] font-mono text-[var(--text-muted)] truncate">
                      Elimina extremos y dobles espacios
                    </div>
                  </div>
                </button>
                <DiffIconButton
                  disabled={isTransforming}
                  onClick={() =>
                    triggerDiff("clean_whitespace", {}, "Trim + Espacios")
                  }
                />
              </div>

              <div className="flex items-stretch gap-1.5">
                <button
                  type="button"
                  disabled={isTransforming}
                  onClick={() => runTransform("strip_hidden_chars")}
                  className="flex-1 flex items-center gap-2.5 px-3 py-2 rounded bg-[var(--bg-surface-alt)] hover:bg-[var(--bg-surface-hover)] border border-[var(--border-subtle)] hover:border-[var(--accent-border)] text-left transition-colors disabled:opacity-50"
                >
                  <Eraser className="w-4 h-4 text-[var(--state-warn-accent)] shrink-0" />
                  <div className="min-w-0">
                    <div className="text-xs font-medium text-[var(--text-primary)]">
                      Eliminar Caracteres Ocultos (\n \r \t)
                    </div>
                    <div className="text-[10px] font-mono text-[var(--text-muted)] truncate">
                      Saltos, tabs y bytes nulos → espacio
                    </div>
                  </div>
                </button>
                <DiffIconButton
                  disabled={isTransforming}
                  onClick={() =>
                    triggerDiff(
                      "strip_hidden_chars",
                      {},
                      "Caracteres Ocultos"
                    )
                  }
                />
              </div>

              <div className="flex items-stretch gap-1.5">
                <button
                  type="button"
                  disabled={isTransforming}
                  onClick={() => runTransform("remove_diacritics")}
                  className="flex-1 flex items-center gap-2.5 px-3 py-2 rounded bg-[var(--bg-surface-alt)] hover:bg-[var(--bg-surface-hover)] border border-[var(--border-subtle)] hover:border-[var(--accent-border)] text-left transition-colors disabled:opacity-50"
                >
                  <Languages className="w-4 h-4 text-[var(--state-sanitized-accent)] shrink-0" />
                  <div className="min-w-0">
                    <div className="text-xs font-medium text-[var(--text-primary)]">
                      Quitar Tildes / Diacríticos
                    </div>
                    <div className="text-[10px] font-mono text-[var(--text-muted)] truncate">
                      NFKD: Ñuñoa → Nunoa
                    </div>
                  </div>
                </button>
                <DiffIconButton
                  disabled={isTransforming}
                  onClick={() =>
                    triggerDiff("remove_diacritics", {}, "Quitar Diacríticos")
                  }
                />
              </div>
            </section>

            {/* Case Standardization */}
            <section className="rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] p-3">
              <div className="flex items-center gap-1.5 text-[10px] font-mono uppercase tracking-wider font-semibold text-[var(--text-secondary)] mb-2.5">
                <CaseSensitive className="w-3.5 h-3.5 text-[var(--text-secondary)]" />
                <span>Capitalización</span>
              </div>
              <div className="space-y-1.5">
                {[
                  { mode: "upper", label: "MAYÚSCULAS" },
                  { mode: "lower", label: "minúsculas" },
                  { mode: "title", label: "Title Case" },
                ].map((opt) => (
                  <div key={opt.mode} className="flex items-stretch gap-1.5">
                    <button
                      type="button"
                      disabled={isTransforming}
                      onClick={() =>
                        runTransform("standardize_case", { mode: opt.mode })
                      }
                      className="flex-1 px-2.5 py-1.5 rounded bg-[var(--bg-surface-alt)] hover:bg-[var(--bg-surface-hover)] border border-[var(--border-subtle)] hover:border-[var(--accent-border)] font-mono text-[11px] font-semibold text-[var(--text-primary)] transition-colors disabled:opacity-50"
                    >
                      {opt.label}
                    </button>
                    <DiffIconButton
                      disabled={isTransforming}
                      onClick={() =>
                        triggerDiff(
                          "standardize_case",
                          { mode: opt.mode },
                          `Capitalización ${opt.label}`
                        )
                      }
                    />
                  </div>
                ))}
              </div>
            </section>

            {/* Numeric / Currency Parsing */}
            <section className="rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] p-3">
              <div className="flex items-center gap-1.5 text-[10px] font-mono uppercase tracking-wider font-semibold text-[var(--text-secondary)] mb-1.5">
                <DollarSign className="w-3.5 h-3.5 text-[var(--accent-primary)]" />
                <span>Parseo Numérico / Moneda</span>
              </div>
              <p className="text-[11px] text-[var(--text-secondary)] leading-relaxed mb-3">
                Limpia divisas (<code className="text-[var(--text-primary)] font-semibold">$, €, CLP, USD, UF</code>) y separadores LATAM/US.
              </p>
              <div className="space-y-2">
                <div className="flex items-stretch gap-1.5">
                  <button
                    type="button"
                    disabled={isTransforming}
                    onClick={() =>
                      runTransform("parse_numeric_currency", {
                        target_type: "float",
                      })
                    }
                    className="flex-1 flex items-center justify-center gap-1.5 px-3 py-2 rounded bg-[var(--accent-soft)] hover:bg-[var(--accent-soft-hover)] border border-[var(--accent-border)] font-mono text-xs font-semibold text-[var(--accent-primary)] transition-colors disabled:opacity-50"
                  >
                    <DollarSign className="w-3.5 h-3.5" />
                    Convertir a Float
                  </button>
                  <DiffIconButton
                    disabled={isTransforming}
                    onClick={() =>
                      triggerDiff(
                        "parse_numeric_currency",
                        { target_type: "float" },
                        "Moneda → Float"
                      )
                    }
                  />
                </div>
                <div className="flex items-stretch gap-1.5">
                  <button
                    type="button"
                    disabled={isTransforming}
                    onClick={() =>
                      runTransform("parse_numeric_currency", {
                        target_type: "int",
                      })
                    }
                    className="flex-1 flex items-center justify-center gap-1.5 px-3 py-2 rounded bg-[var(--accent-soft)] hover:bg-[var(--accent-soft-hover)] border border-[var(--accent-border)] font-mono text-xs font-semibold text-[var(--accent-primary)] transition-colors disabled:opacity-50"
                  >
                    <DollarSign className="w-3.5 h-3.5" />
                    Convertir a Int
                  </button>
                  <DiffIconButton
                    disabled={isTransforming}
                    onClick={() =>
                      triggerDiff(
                        "parse_numeric_currency",
                        { target_type: "int" },
                        "Moneda → Int"
                      )
                    }
                  />
                </div>
              </div>
            </section>
          </>
        )}

        {activeTab === "validate" && (
          <>
            {/* 1. Date ISO Unification */}
            <section className="rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] p-3">
              <div className="flex items-center gap-1.5 text-[10px] font-mono uppercase tracking-wider font-semibold text-[var(--text-secondary)] mb-2">
                <Calendar className="w-3.5 h-3.5 text-[var(--accent-primary)]" />
                <span>Fechas a ISO (YYYY-MM-DD)</span>
              </div>
              <p className="text-[11px] text-[var(--text-secondary)] mb-2.5 leading-relaxed">
                Normaliza formatos mixtos y seriales numéricos de Excel (<code className="text-[var(--text-primary)] font-semibold">45621</code>).
              </p>

              <div className="grid grid-cols-2 gap-1.5 p-1 rounded bg-[var(--bg-input)] border border-[var(--border-subtle)] mb-2.5">
                <button
                  type="button"
                  onClick={() => setDayfirst(true)}
                  className={`py-1.5 rounded font-mono text-[11px] font-semibold transition-colors ${
                    dayfirst
                      ? "bg-[var(--accent-soft)] text-[var(--accent-primary)] border border-[var(--accent-border)]"
                      : "text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                  }`}
                >
                  DD/MM (LATAM)
                </button>
                <button
                  type="button"
                  onClick={() => setDayfirst(false)}
                  className={`py-1.5 rounded font-mono text-[11px] font-semibold transition-colors ${
                    !dayfirst
                      ? "bg-[var(--accent-soft)] text-[var(--accent-primary)] border border-[var(--accent-border)]"
                      : "text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                  }`}
                >
                  MM/DD (US)
                </button>
              </div>

              <div className="flex items-stretch gap-1.5">
                <button
                  type="button"
                  disabled={isTransforming}
                  onClick={() => runTransform("unify_dates_iso", { dayfirst })}
                  className="flex-1 flex items-center justify-center gap-1.5 px-3 py-2 rounded bg-[var(--accent-soft)] hover:bg-[var(--accent-soft-hover)] border border-[var(--accent-border)] font-mono text-xs font-semibold text-[var(--accent-primary)] transition-colors disabled:opacity-50"
                >
                  <Calendar className="w-3.5 h-3.5" />
                  Normalizar Fechas
                </button>
                <DiffIconButton
                  disabled={isTransforming}
                  onClick={() =>
                    triggerDiff(
                      "unify_dates_iso",
                      { dayfirst },
                      "Normalizar Fechas ISO"
                    )
                  }
                />
              </div>
            </section>

            {/* 2. Fuzzy Grouping */}
            <section className="rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] p-3">
              <div className="flex items-center justify-between mb-2">
                <div className="flex items-center gap-1.5 text-[10px] font-mono uppercase tracking-wider font-semibold text-[var(--text-secondary)]">
                  <GitMerge className="w-3.5 h-3.5 text-[var(--state-warn-accent)]" />
                  <span>Fuzzy Grouping (Categorías)</span>
                </div>
                <span className="font-mono text-[10px] text-[var(--text-secondary)]">
                  Umbral:{" "}
                  <strong className="text-[var(--text-primary)]">
                    {fuzzyThreshold}%
                  </strong>
                </span>
              </div>

              <input
                type="range"
                min={65}
                max={98}
                value={fuzzyThreshold}
                onChange={(e) => setFuzzyThreshold(Number(e.target.value))}
                className="w-full accent-[var(--accent-primary)] mb-2.5 cursor-pointer"
              />

              <button
                type="button"
                disabled={isScanningFuzzy || isTransforming}
                onClick={handleScanFuzzy}
                className="w-full flex items-center justify-center gap-1.5 px-3 py-2 rounded bg-[var(--bg-surface-alt)] hover:bg-[var(--bg-surface-hover)] border border-[var(--border-subtle)] hover:border-[var(--state-warn-border)] font-mono text-xs font-semibold text-[var(--text-primary)] transition-colors disabled:opacity-50"
              >
                {isScanningFuzzy ? (
                  <RefreshCw className="w-3.5 h-3.5 animate-spin text-[var(--state-warn-accent)]" />
                ) : (
                  <Search className="w-3.5 h-3.5 text-[var(--state-warn-accent)]" />
                )}
                Buscar Variantes Similares
              </button>

              {fuzzyGroups !== null && (
                <div className="mt-3 space-y-2.5">
                  {fuzzyGroups.length === 0 ? (
                    <div className="p-2.5 rounded bg-[var(--bg-input)] border border-[var(--border-subtle)] font-mono text-[11px] text-[var(--text-secondary)] flex items-center gap-2">
                      <CheckCircle2 className="w-3.5 h-3.5 text-[var(--state-sanitized-accent)] shrink-0" />
                      <span>
                        Sin variantes similares con umbral {fuzzyThreshold}%.
                      </span>
                    </div>
                  ) : (
                    <>
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-mono text-[10px] font-semibold text-[var(--state-warn-text)]">
                          {fuzzyGroups.length} grupo(s)
                        </span>
                        <div className="flex items-center gap-1.5">
                          <button
                            type="button"
                            disabled={isTransforming}
                            onClick={() =>
                              triggerDiff(
                                "apply_fuzzy_mapping",
                                { mappings: buildAllGroupsMappings() },
                                "Unificar Todos Fuzzy"
                              )
                            }
                            className="px-2 py-1 rounded bg-[var(--bg-surface-alt)] border border-[var(--border-subtle)] hover:border-[var(--accent-border)] text-[var(--text-primary)] font-mono text-[10px]"
                            title="Vista Previa Diff"
                          >
                            Diff
                          </button>
                          <button
                            type="button"
                            disabled={isTransforming}
                            onClick={() =>
                              runTransform("apply_fuzzy_mapping", {
                                mappings: buildAllGroupsMappings(),
                              })
                            }
                            className="px-2 py-1 rounded bg-[var(--accent-primary)] hover:bg-[var(--accent-primary-hover)] text-[var(--accent-on-primary)] font-mono text-[10px] font-bold transition-colors disabled:opacity-50"
                          >
                            Unificar Todos
                          </button>
                        </div>
                      </div>

                      <div className="space-y-2 max-h-60 overflow-y-auto pr-0.5">
                        {fuzzyGroups.map((group) => {
                          const grpMap = buildGroupMappings(group);
                          return (
                            <div
                              key={group.canonical}
                              className="rounded border border-[var(--border-subtle)] bg-[var(--bg-input)] p-2.5"
                            >
                              <div className="flex items-center justify-between gap-2 mb-1.5">
                                <div className="min-w-0">
                                  <span className="text-[9px] font-mono uppercase text-[var(--text-muted)] block">
                                    Canónico sugerido
                                  </span>
                                  <span
                                    className="font-mono text-xs font-semibold text-[var(--accent-primary)] truncate block"
                                    title={group.canonical}
                                  >
                                    {group.canonical}
                                  </span>
                                </div>
                                <div className="flex items-center gap-1 shrink-0">
                                  <button
                                    type="button"
                                    disabled={isTransforming}
                                    onClick={() =>
                                      triggerDiff(
                                        "apply_fuzzy_mapping",
                                        { mappings: grpMap },
                                        `Unificar → ${group.canonical}`
                                      )
                                    }
                                    className="px-1.5 py-1 rounded bg-[var(--bg-surface-alt)] border border-[var(--border-subtle)] text-[var(--text-secondary)] hover:text-[var(--accent-primary)] font-mono text-[10px]"
                                  >
                                    Diff
                                  </button>
                                  <button
                                    type="button"
                                    disabled={isTransforming}
                                    onClick={() =>
                                      runTransform("apply_fuzzy_mapping", {
                                        mappings: grpMap,
                                      })
                                    }
                                    className="px-2 py-1 rounded bg-[var(--accent-soft)] hover:bg-[var(--accent-soft-hover)] border border-[var(--accent-border)] text-[var(--accent-primary)] font-mono text-[10px] font-semibold transition-colors disabled:opacity-50"
                                  >
                                    Unificar ({group.total_affected})
                                  </button>
                                </div>
                              </div>
                              <div className="flex flex-wrap gap-1">
                                {group.variants.map((v) => {
                                  const isCanonical = v.value === group.canonical;
                                  return (
                                    <span
                                      key={v.value}
                                      className={`inline-flex items-center gap-1 px-1.5 py-0.5 rounded font-mono text-[10px] border ${
                                        isCanonical
                                          ? "bg-[var(--state-sanitized-bg)] border-[var(--state-sanitized-border)] text-[var(--state-sanitized-text)]"
                                          : "bg-[var(--state-warn-bg)] border-[var(--state-warn-border)] text-[var(--state-warn-text)]"
                                      }`}
                                    >
                                      <span className="max-w-[140px] truncate">
                                        {v.value}
                                      </span>
                                      <span className="opacity-75">×{v.count}</span>
                                    </span>
                                  );
                                })}
                              </div>
                            </div>
                          );
                        })}
                      </div>
                    </>
                  )}
                </div>
              )}
            </section>

            {/* 3. Domain / RegEx Validator (Pandera) */}
            <section className="rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] p-3">
              <div className="flex items-center gap-1.5 text-[10px] font-mono uppercase tracking-wider font-semibold text-[var(--text-secondary)] mb-2">
                <ShieldCheck className="w-3.5 h-3.5 text-[var(--state-error-accent)]" />
                <span>Validador RegEx / Dominio (Pandera)</span>
              </div>

              <form onSubmit={handleValidate} className="space-y-2.5">
                <select
                  value={validationRule}
                  onChange={(e) => setValidationRule(e.target.value)}
                  disabled={isTransforming}
                  className="w-full px-2.5 py-2 rounded bg-[var(--bg-input)] border border-[var(--border-subtle)] text-xs font-mono text-[var(--text-primary)] focus:outline-none focus:border-[var(--accent-primary)]"
                >
                  {VALIDATION_RULES.map((opt) => (
                    <option
                      key={opt.value}
                      value={opt.value}
                      className="bg-[var(--bg-surface)] text-[var(--text-primary)]"
                    >
                      {opt.label}
                    </option>
                  ))}
                </select>

                {validationRule === "custom_regex" && (
                  <div>
                    <label
                      htmlFor="custom-regex-input"
                      className="block font-mono text-[10px] text-[var(--text-muted)] mb-1"
                    >
                      Patrón RegEx (Python)
                    </label>
                    <input
                      id="custom-regex-input"
                      type="text"
                      value={customPattern}
                      onChange={(e) => setCustomPattern(e.target.value)}
                      placeholder="Ej: ^FAC-\d{4,}$"
                      className="w-full px-2.5 py-1.5 rounded bg-[var(--bg-input)] border border-[var(--border-subtle)] font-mono text-xs text-[var(--text-primary)] focus:outline-none focus:border-[var(--accent-primary)]"
                    />
                  </div>
                )}

                <div className="flex items-stretch gap-1.5">
                  <button
                    type="submit"
                    disabled={isTransforming}
                    className="flex-1 flex items-center justify-center gap-1.5 px-3 py-2 rounded bg-[var(--state-error-bg)] hover:bg-[var(--state-error-bg-hover)] border border-[var(--state-error-border)] font-mono text-xs font-semibold text-[var(--state-error-btn-text)] transition-colors disabled:opacity-50"
                  >
                    <ShieldCheck className="w-3.5 h-3.5 text-[var(--state-error-accent)]" />
                    Validar Columna
                  </button>
                  <DiffIconButton
                    disabled={isTransforming}
                    onClick={() =>
                      triggerDiff(
                        "validate_column_rule",
                        {
                          rule: validationRule,
                          custom_pattern:
                            validationRule === "custom_regex"
                              ? customPattern
                              : undefined,
                        },
                        `Validar (${validationRule})`
                      )
                    }
                  />
                </div>
              </form>
            </section>
          </>
        )}

        {activeTab === "integrity" && (
          <>
            {/* 1. Normalize Fake Nulls */}
            <section className="rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] p-3 space-y-2.5">
              <div className="flex items-center gap-1.5 text-[10px] font-mono uppercase tracking-wider font-semibold text-[var(--text-secondary)]">
                <Eraser className="w-3.5 h-3.5 text-[var(--state-warn-accent)]" />
                <span>Homologar Falsos Nulos</span>
              </div>
              <p className="text-[11px] text-[var(--text-secondary)] leading-relaxed">
                Convierte marcadores de texto vacíos en{" "}
                <code className="text-[var(--state-warn-text)] font-semibold">
                  NULL
                </code>{" "}
                real.
              </p>

              <div className="flex flex-wrap gap-1.5">
                {FAKE_NULL_PILLS.map((pill) => {
                  const active = activeFakePills.includes(pill.id);
                  return (
                    <button
                      key={pill.id}
                      type="button"
                      onClick={() => toggleFakePill(pill.id)}
                      className={`px-2 py-1 rounded font-mono text-[10px] font-semibold border transition-colors ${
                        active
                          ? "bg-[var(--state-warn-bg)] border-[var(--state-warn-border)] text-[var(--state-warn-text)]"
                          : "bg-[var(--bg-input)] border-[var(--border-subtle)] text-[var(--text-muted)] hover:text-[var(--text-primary)]"
                      }`}
                    >
                      {pill.label}
                    </button>
                  );
                })}
              </div>

              <div>
                <label
                  htmlFor="extra-null-tokens"
                  className="block font-mono text-[10px] text-[var(--text-muted)] mb-1"
                >
                  Tokens extra (separados por coma)
                </label>
                <input
                  id="extra-null-tokens"
                  type="text"
                  value={extraNullTokens}
                  onChange={(e) => setExtraNullTokens(e.target.value)}
                  placeholder="Ej: PENDIENTE, ?, SD"
                  className="w-full px-2.5 py-1.5 rounded bg-[var(--bg-input)] border border-[var(--border-subtle)] font-mono text-xs text-[var(--text-primary)] focus:outline-none focus:border-[var(--accent-primary)]"
                />
              </div>

              <div className="flex items-stretch gap-1.5">
                <button
                  type="button"
                  disabled={isTransforming}
                  onClick={() =>
                    triggerDiff(
                      "normalize_fake_nulls",
                      buildFakeNullParams(),
                      "Homologar Falsos Nulos"
                    )
                  }
                  className="px-2.5 py-2 rounded bg-[var(--bg-surface-alt)] hover:bg-[var(--bg-surface-hover)] border border-[var(--border-subtle)] hover:border-[var(--accent-border)] font-mono text-[11px] text-[var(--text-primary)] inline-flex items-center gap-1 transition-colors disabled:opacity-40"
                >
                  <GitCompare className="w-3.5 h-3.5 text-[var(--accent-primary)]" />
                  Vista Previa Diff
                </button>
                <button
                  type="button"
                  disabled={isTransforming}
                  onClick={() =>
                    runTransform("normalize_fake_nulls", buildFakeNullParams())
                  }
                  className="flex-1 px-3 py-2 rounded bg-[var(--state-warn-bg)] hover:bg-[var(--state-warn-bg-hover)] border border-[var(--state-warn-border)] font-mono text-xs font-semibold text-[var(--state-warn-text)] transition-colors disabled:opacity-50"
                >
                  Convertir a NULL
                </button>
              </div>
            </section>

            {/* 2. Controlled Imputation */}
            <section className="rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] p-3 space-y-2.5">
              <div className="flex items-center gap-1.5 text-[10px] font-mono uppercase tracking-wider font-semibold text-[var(--text-secondary)]">
                <DatabaseZap className="w-3.5 h-3.5 text-[var(--accent-primary)]" />
                <span>Imputación Controlada</span>
              </div>

              <select
                value={imputeStrategy}
                onChange={(e) => setImputeStrategy(e.target.value)}
                disabled={isTransforming}
                className="w-full px-2.5 py-2 rounded bg-[var(--bg-input)] border border-[var(--border-subtle)] text-xs font-mono text-[var(--text-primary)] focus:outline-none focus:border-[var(--accent-primary)]"
              >
                {IMPUTE_STRATEGIES.map((s) => (
                  <option
                    key={s.value}
                    value={s.value}
                    className="bg-[var(--bg-surface)] text-[var(--text-primary)]"
                  >
                    {s.label}
                  </option>
                ))}
              </select>

              {imputeStrategy === "fixed" && (
                <div>
                  <label
                    htmlFor="impute-fixed-val"
                    className="block font-mono text-[10px] text-[var(--text-muted)] mb-1"
                  >
                    Valor fijo de reemplazo
                  </label>
                  <input
                    id="impute-fixed-val"
                    type="text"
                    value={imputeFixedVal}
                    onChange={(e) => setImputeFixedVal(e.target.value)}
                    placeholder="Ej: 0 o Sin Observaciones"
                    className="w-full px-2.5 py-1.5 rounded bg-[var(--bg-input)] border border-[var(--border-subtle)] font-mono text-xs text-[var(--text-primary)] focus:outline-none focus:border-[var(--accent-primary)]"
                  />
                </div>
              )}

              <div className="flex items-stretch gap-1.5">
                <button
                  type="button"
                  disabled={isTransforming}
                  onClick={() =>
                    triggerDiff(
                      "impute_nulls",
                      buildImputeParams(),
                      `Imputar Nulos (${imputeStrategy})`
                    )
                  }
                  className="px-2.5 py-2 rounded bg-[var(--bg-surface-alt)] hover:bg-[var(--bg-surface-hover)] border border-[var(--border-subtle)] hover:border-[var(--accent-border)] font-mono text-[11px] text-[var(--text-primary)] inline-flex items-center gap-1 transition-colors disabled:opacity-40"
                >
                  <GitCompare className="w-3.5 h-3.5 text-[var(--accent-primary)]" />
                  Vista Previa Diff
                </button>
                <button
                  type="button"
                  disabled={isTransforming}
                  onClick={() => runTransform("impute_nulls", buildImputeParams())}
                  className="flex-1 px-3 py-2 rounded bg-[var(--accent-soft)] hover:bg-[var(--accent-soft-hover)] border border-[var(--accent-border)] font-mono text-xs font-semibold text-[var(--accent-primary)] transition-colors disabled:opacity-50"
                >
                  Imputar Nulos
                </button>
              </div>
            </section>

            {/* 3. Anomalies & Outliers */}
            <section className="rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] p-3 space-y-2.5">
              <div className="flex items-center gap-1.5 text-[10px] font-mono uppercase tracking-wider font-semibold text-[var(--text-secondary)]">
                <ShieldAlert className="w-3.5 h-3.5 text-[var(--state-error-accent)]" />
                <span>Detección de Anomalías y Outliers</span>
              </div>
              <p className="text-[11px] text-[var(--text-secondary)] leading-relaxed">
                Marca valores sospechosos en rojo sin alterar los datos originales.
              </p>

              <div className="space-y-1.5">
                <div className="flex items-stretch gap-1.5">
                  <button
                    type="button"
                    disabled={isTransforming}
                    onClick={() =>
                      runTransform("detect_anomalies", {
                        rule: "iqr",
                        multiplier: 1.5,
                      })
                    }
                    className="flex-1 flex items-center gap-2 px-3 py-2 rounded bg-[var(--bg-surface-alt)] hover:bg-[var(--bg-surface-hover)] border border-[var(--border-subtle)] hover:border-[var(--state-error-border)] text-left text-xs font-medium text-[var(--text-primary)] transition-colors disabled:opacity-50"
                  >
                    <TrendingUp className="w-3.5 h-3.5 text-[var(--state-error-accent)] shrink-0" />
                    <span>Outliers Numéricos (IQR 1.5x)</span>
                  </button>
                  <DiffIconButton
                    disabled={isTransforming}
                    onClick={() =>
                      triggerDiff(
                        "detect_anomalies",
                        { rule: "iqr", multiplier: 1.5 },
                        "Outliers IQR (1.5x)"
                      )
                    }
                  />
                </div>

                <div className="flex items-stretch gap-1.5">
                  <button
                    type="button"
                    disabled={isTransforming}
                    onClick={() =>
                      runTransform("detect_anomalies", { rule: "negative" })
                    }
                    className="flex-1 flex items-center gap-2 px-3 py-2 rounded bg-[var(--bg-surface-alt)] hover:bg-[var(--bg-surface-hover)] border border-[var(--border-subtle)] hover:border-[var(--state-error-border)] text-left text-xs font-medium text-[var(--text-primary)] transition-colors disabled:opacity-50"
                  >
                    <MinusCircle className="w-3.5 h-3.5 text-[var(--state-error-accent)] shrink-0" />
                    <span>Valores Negativos (&lt; 0)</span>
                  </button>
                  <DiffIconButton
                    disabled={isTransforming}
                    onClick={() =>
                      triggerDiff(
                        "detect_anomalies",
                        { rule: "negative" },
                        "Valores Negativos (< 0)"
                      )
                    }
                  />
                </div>

                <div className="flex items-stretch gap-1.5">
                  <button
                    type="button"
                    disabled={isTransforming}
                    onClick={() =>
                      runTransform("detect_anomalies", { rule: "future_date" })
                    }
                    className="flex-1 flex items-center gap-2 px-3 py-2 rounded bg-[var(--bg-surface-alt)] hover:bg-[var(--bg-surface-hover)] border border-[var(--border-subtle)] hover:border-[var(--state-error-border)] text-left text-xs font-medium text-[var(--text-primary)] transition-colors disabled:opacity-50"
                  >
                    <CalendarClock className="w-3.5 h-3.5 text-[var(--state-error-accent)] shrink-0" />
                    <span>Fechas Futuras (&gt; Hoy)</span>
                  </button>
                  <DiffIconButton
                    disabled={isTransforming}
                    onClick={() =>
                      triggerDiff(
                        "detect_anomalies",
                        { rule: "future_date" },
                        "Fechas Futuras (> Hoy)"
                      )
                    }
                  />
                </div>
              </div>

              {/* Numeric Range */}
              <div className="pt-2 border-t border-[var(--border-subtle)] space-y-2">
                <div className="flex items-center gap-1.5 font-mono text-[10px] text-[var(--text-secondary)]">
                  <Sliders className="w-3 h-3" />
                  <span>Rango Numérico Permitido</span>
                </div>
                <div className="grid grid-cols-2 gap-2">
                  <input
                    type="number"
                    step="any"
                    value={rangeMin}
                    onChange={(e) => setRangeMin(e.target.value)}
                    placeholder="Mín"
                    className="px-2.5 py-1.5 rounded bg-[var(--bg-input)] border border-[var(--border-subtle)] font-mono text-xs text-[var(--text-primary)] focus:outline-none focus:border-[var(--accent-primary)]"
                  />
                  <input
                    type="number"
                    step="any"
                    value={rangeMax}
                    onChange={(e) => setRangeMax(e.target.value)}
                    placeholder="Máx"
                    className="px-2.5 py-1.5 rounded bg-[var(--bg-input)] border border-[var(--border-subtle)] font-mono text-xs text-[var(--text-primary)] focus:outline-none focus:border-[var(--accent-primary)]"
                  />
                </div>
                <div className="flex items-stretch gap-1.5">
                  <DiffIconButton
                    disabled={isTransforming}
                    onClick={() =>
                      triggerDiff(
                        "detect_anomalies",
                        buildRangeParams(),
                        "Anomalías de Rango"
                      )
                    }
                  />
                  <button
                    type="button"
                    disabled={isTransforming}
                    onClick={() =>
                      runTransform("detect_anomalies", buildRangeParams())
                    }
                    className="flex-1 px-3 py-2 rounded bg-[var(--state-error-bg)] hover:bg-[var(--state-error-bg-hover)] border border-[var(--state-error-border)] font-mono text-xs font-semibold text-[var(--state-error-btn-text)] transition-colors disabled:opacity-50"
                  >
                    Detectar Rango
                  </button>
                </div>
              </div>
            </section>
          </>
        )}
      </div>
    </aside>
  );
}
