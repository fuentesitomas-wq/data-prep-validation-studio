import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  Download,
  FileSpreadsheet,
  FolderUp,
  AlertTriangle,
  RotateCcw,
  CopyMinus,
  Undo2,
  Redo2,
  ScrollText,
  FileText,
  ChevronDown,
  Database,
  CloudDownload,
  CloudUpload,
  RefreshCw,
  Lightbulb,
  CheckCircle2,
  X,
} from "lucide-react";
import {
  checkApiHealth,
  fetchSession,
  fetchRecommendations,
  uploadFile,
  reparseSession,
  transformColumn,
  previewDiff,
  inspectDuplicates,
  patchCell,
  fetchFuzzyGroups,
  undoSession,
  redoSession,
  resetSession,
  exportRecipeJson,
  exportRecipePy,
  applyRecipeJson,
  downloadAuditReport,
  importGoogleSheet,
  exportGoogleSheet,
  exportFile,
} from "./api/client.js";
import FileDropzone from "./components/FileDropzone.jsx";
import ParseControlsBar from "./components/ParseControlsBar.jsx";
import DiagnosticsPanel from "./components/DiagnosticsPanel.jsx";
import TransformPanel from "./components/TransformPanel.jsx";
import DataGrid from "./components/DataGrid.jsx";
import DiffPreviewModal from "./components/DiffPreviewModal.jsx";
import DuplicatesModal from "./components/DuplicatesModal.jsx";
import RecipeModal from "./components/RecipeModal.jsx";
import GoogleSheetsModal from "./components/GoogleSheetsModal.jsx";
import ThemeSwitcher from "./components/ThemeSwitcher.jsx";

const THEME_STORAGE_KEY = "dpvs_theme";
const ACTIVE_SESSION_STORAGE_KEY = "dpvs_active_session_id";

function readInitialTheme() {
  try {
    const saved = window.localStorage.getItem(THEME_STORAGE_KEY);
    return saved === "excel" ? "excel" : "dark";
  } catch {
    return "dark";
  }
}

function readActiveSessionId() {
  try {
    return window.sessionStorage.getItem(ACTIVE_SESSION_STORAGE_KEY) || null;
  } catch {
    return null;
  }
}

function saveActiveSessionId(sessionId) {
  if (!sessionId) return;
  try {
    window.sessionStorage.setItem(ACTIVE_SESSION_STORAGE_KEY, sessionId);
  } catch {
    // Ignore storage restrictions
  }
}

function clearActiveSessionId() {
  try {
    window.sessionStorage.removeItem(ACTIVE_SESSION_STORAGE_KEY);
  } catch {
    // Ignore storage restrictions
  }
}

const INITIAL_DIFF_STATE = {
  isOpen: false,
  title: "",
  column: null,
  operation: null,
  params: {},
  diffData: null,
  isLoading: false,
  error: null,
};

function isEditableElement(el) {
  if (!el) return false;
  const tag = el.tagName?.toUpperCase();
  if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return true;
  return Boolean(el.isContentEditable);
}

export default function App() {
  const [theme, setTheme] = useState(readInitialTheme);
  const [session, setSession] = useState(null);
  const [isRestoringSession, setIsRestoringSession] = useState(() =>
    Boolean(readActiveSessionId())
  );
  const [exportedStepsCount, setExportedStepsCount] = useState(0);
  const [isUploading, setIsUploading] = useState(false);
  const [isReparsing, setIsReparsing] = useState(false);
  const [isTransforming, setIsTransforming] = useState(false);
  const [isPatchingCell, setIsPatchingCell] = useState(false);
  const [isHistoryBusy, setIsHistoryBusy] = useState(false);
  const [isResetting, setIsResetting] = useState(false);
  const [error, setError] = useState(null);
  const [selectedColumn, setSelectedColumn] = useState(null);
  const [selectionTick, setSelectionTick] = useState(0);
  const [apiStatus, setApiStatus] = useState("checking"); // "checking" | "online" | "offline"
  const pendingReconnectRef = useRef(false);

  // Sync theme attribute and localStorage
  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
    document.documentElement.classList.toggle("dark", theme === "dark");
    try {
      window.localStorage.setItem(THEME_STORAGE_KEY, theme);
    } catch {
      // Ignore storage restrictions
    }
  }, [theme]);

  // Persist active session_id whenever a session is loaded or updated
  useEffect(() => {
    if (session?.session_id) {
      saveActiveSessionId(session.session_id);
      pendingReconnectRef.current = false;
    }
  }, [session?.session_id]);

  // Rehydrate persisted session on initial mount without clearing ID on transient errors
  useEffect(() => {
    const savedId = readActiveSessionId();
    if (!savedId) {
      setIsRestoringSession(false);
      return;
    }

    let active = true;
    const restore = async () => {
      setIsRestoringSession(true);
      try {
        const payload = await fetchSession(savedId);
        if (!active) return;
        setSession(payload);
        setError(null);
        pendingReconnectRef.current = false;
      } catch (err) {
        if (!active) return;
        if (err?.status === 404) {
          clearActiveSessionId();
          pendingReconnectRef.current = false;
        } else {
          // Keep saved ID intact so session can be restored once backend/network recovers
          pendingReconnectRef.current = true;
          setError(
            "No se pudo reconectar con el backend para restaurar tu sesión. Se reintentará automáticamente al reconectar."
          );
        }
      } finally {
        if (active) {
          setIsRestoringSession(false);
        }
      }
    };

    restore();
    return () => {
      active = false;
    };
  }, []);

  // Poll backend health on mount and every 15s (state only updates on change; no focus side effects)
  useEffect(() => {
    let active = true;
    const verifyHealth = async () => {
      const ok = await checkApiHealth();
      if (!active) return;
      const nextStatus = ok ? "online" : "offline";
      setApiStatus((prev) => (prev === nextStatus ? prev : nextStatus));
    };
    verifyHealth();
    const intervalId = setInterval(verifyHealth, 15000);
    return () => {
      active = false;
      clearInterval(intervalId);
    };
  }, []);

  // Auto-retry session recovery once backend transitions back online after a transient disconnect
  useEffect(() => {
    if (apiStatus !== "online" || session || isRestoringSession) return;
    if (!pendingReconnectRef.current) return;
    const savedId = readActiveSessionId();
    if (!savedId) return;

    let active = true;
    pendingReconnectRef.current = false;
    setIsRestoringSession(true);

    fetchSession(savedId)
      .then((payload) => {
        if (!active) return;
        setSession(payload);
        setError(null);
      })
      .catch((err) => {
        if (!active) return;
        if (err?.status === 404) {
          clearActiveSessionId();
          setError(null);
        } else {
          pendingReconnectRef.current = true;
        }
      })
      .finally(() => {
        if (active) {
          setIsRestoringSession(false);
        }
      });

    return () => {
      active = false;
    };
  }, [apiStatus, session, isRestoringSession]);

  // Modals & Menus
  const [isDuplicatesOpen, setIsDuplicatesOpen] = useState(false);
  const [isRecipeOpen, setIsRecipeOpen] = useState(false);
  const [gsheetsModal, setGsheetsModal] = useState({
    isOpen: false,
    mode: "import",
  });
  const [isExportMenuOpen, setIsExportMenuOpen] = useState(false);
  const [isRecommendationsOpen, setIsRecommendationsOpen] = useState(false);
  const [recommendations, setRecommendations] = useState([]);
  const [applyingRecId, setApplyingRecId] = useState(null);
  const [diffState, setDiffState] = useState(INITIAL_DIFF_STATE);

  const exportMenuRef = useRef(null);
  const recMenuRef = useRef(null);
  const isExcel = theme === "excel";

  const selectedColumnProfile = useMemo(() => {
    if (!selectedColumn || !session?.profile?.columns) return null;
    return (
      session.profile.columns.find((c) => c.name === selectedColumn) || null
    );
  }, [selectedColumn, session]);

  // Close export dropdown on outside click
  useEffect(() => {
    if (!isExportMenuOpen) return;
    const handleOutside = (e) => {
      if (exportMenuRef.current && !exportMenuRef.current.contains(e.target)) {
        setIsExportMenuOpen(false);
      }
    };
    document.addEventListener("mousedown", handleOutside);
    return () => document.removeEventListener("mousedown", handleOutside);
  }, [isExportMenuOpen]);

  // Close recommendations popover on outside click
  useEffect(() => {
    if (!isRecommendationsOpen) return;
    const handleOutside = (e) => {
      if (recMenuRef.current && !recMenuRef.current.contains(e.target)) {
        setIsRecommendationsOpen(false);
      }
    };
    document.addEventListener("mousedown", handleOutside);
    return () => document.removeEventListener("mousedown", handleOutside);
  }, [isRecommendationsOpen]);

  // Refresh contextual recommendations whenever session state changes
  useEffect(() => {
    if (!session?.session_id) {
      setRecommendations([]);
      setIsRecommendationsOpen(false);
      return;
    }
    let active = true;
    fetchRecommendations(session.session_id)
      .then((res) => {
        if (active) {
          setRecommendations(res?.recommendations || []);
        }
      })
      .catch(() => {
        // Keep previous recommendations on transient error
      });
    return () => {
      active = false;
    };
  }, [session]);

  const handleUndo = useCallback(async () => {
    if (!session?.session_id || !session?.can_undo || isHistoryBusy) return;
    setIsHistoryBusy(true);
    setError(null);
    try {
      const payload = await undoSession(session.session_id);
      setSession(payload);
    } catch (err) {
      setError(err.message || "Error al deshacer la última acción.");
    } finally {
      setIsHistoryBusy(false);
    }
  }, [session?.session_id, session?.can_undo, isHistoryBusy]);

  const handleRedo = useCallback(async () => {
    if (!session?.session_id || !session?.can_redo || isHistoryBusy) return;
    setIsHistoryBusy(true);
    setError(null);
    try {
      const payload = await redoSession(session.session_id);
      setSession(payload);
    } catch (err) {
      setError(err.message || "Error al rehacer la acción.");
    } finally {
      setIsHistoryBusy(false);
    }
  }, [session?.session_id, session?.can_redo, isHistoryBusy]);

  // Keep refs fresh for stable global keyboard shortcut listener (Ctrl+Z / Ctrl+Y)
  const shortcutStateRef = useRef({
    hasSession: false,
    canUndo: false,
    canRedo: false,
    handleUndo,
    handleRedo,
  });
  shortcutStateRef.current = {
    hasSession: Boolean(session?.session_id),
    canUndo: Boolean(session?.can_undo),
    canRedo: Boolean(session?.can_redo),
    handleUndo,
    handleRedo,
  };

  // Global keyboard shortcuts Ctrl+Z / Ctrl+Y (mounted once; guarded against editable elements)
  useEffect(() => {
    const handleKeyDown = (e) => {
      const state = shortcutStateRef.current;
      if (!state.hasSession) return;
      if (!(e.ctrlKey || e.metaKey) || e.altKey) return;
      if (isEditableElement(document.activeElement)) return;

      const key = e.key.toLowerCase();
      if (key === "z" && !e.shiftKey) {
        if (state.canUndo) {
          e.preventDefault();
          state.handleUndo();
        }
      } else if (key === "y" || (key === "z" && e.shiftKey)) {
        if (state.canRedo) {
          e.preventDefault();
          state.handleRedo();
        }
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, []);

  const handleFileSelected = async (file) => {
    setIsUploading(true);
    setError(null);
    try {
      const payload = await uploadFile(file);
      saveActiveSessionId(payload.session_id);
      setSession(payload);
      setExportedStepsCount(0);
      setSelectedColumn(null);
      setIsDuplicatesOpen(false);
      setIsRecipeOpen(false);
      setDiffState(INITIAL_DIFF_STATE);
    } catch (err) {
      setError(err.message || "Error al subir y procesar el archivo.");
    } finally {
      setIsUploading(false);
    }
  };

  const handleImportGoogleSheet = async ({ url, credentialsJson }) => {
    const payload = await importGoogleSheet({ url, credentialsJson });
    saveActiveSessionId(payload.session_id);
    setSession(payload);
    setExportedStepsCount(0);
    setSelectedColumn(null);
    setIsDuplicatesOpen(false);
    setIsRecipeOpen(false);
    setDiffState(INITIAL_DIFF_STATE);
    setError(null);
    return payload;
  };

  const handleExportGoogleSheet = async ({
    url,
    worksheetName,
    credentialsJson,
  }) => {
    if (!session?.session_id) {
      throw new Error("No hay sesión activa para exportar.");
    }
    const result = await exportGoogleSheet({
      sessionId: session.session_id,
      url,
      worksheetName,
      credentialsJson,
    });
    setExportedStepsCount(session.applied_steps_count ?? 0);
    return result;
  };

  const handleReparse = async ({ sheetName, headerRow }) => {
    if (!session?.session_id) return;
    setIsReparsing(true);
    setError(null);
    try {
      const payload = await reparseSession({
        sessionId: session.session_id,
        sheetName,
        headerRow,
      });
      setSession(payload);
      setExportedStepsCount(0);
      setSelectedColumn(null);
      setIsDuplicatesOpen(false);
      setIsRecipeOpen(false);
      setDiffState(INITIAL_DIFF_STATE);
    } catch (err) {
      setError(err.message || "Error al re-interpretar el archivo.");
    } finally {
      setIsReparsing(false);
    }
  };

  const handleTransform = async (column, operation, params = {}) => {
    if (!session?.session_id) return;
    setIsTransforming(true);
    setError(null);
    try {
      const payload = await transformColumn({
        sessionId: session.session_id,
        column,
        operation,
        params,
      });
      setSession(payload);
      if (operation === "drop_column" && column && column === selectedColumn) {
        setSelectedColumn(null);
      }
      return payload;
    } catch (err) {
      setError(err.message || "Error al aplicar la transformación.");
      throw err;
    } finally {
      setIsTransforming(false);
    }
  };

  const handleOpenPreviewDiff = async (
    column,
    operation,
    params = {},
    title = ""
  ) => {
    if (!session?.session_id) return;
    setDiffState({
      isOpen: true,
      title: title || operation,
      column,
      operation,
      params,
      diffData: null,
      isLoading: true,
      error: null,
    });

    try {
      const diffData = await previewDiff({
        sessionId: session.session_id,
        column,
        operation,
        params,
      });
      setDiffState((prev) => ({
        ...prev,
        diffData,
        isLoading: false,
      }));
    } catch (err) {
      setDiffState((prev) => ({
        ...prev,
        isLoading: false,
        error: err.message || "Error al simular la vista previa diff.",
      }));
    }
  };

  const handleConfirmDiff = async () => {
    const { column, operation, params } = diffState;
    if (!operation) return;
    try {
      await handleTransform(column, operation, params);
      setDiffState(INITIAL_DIFF_STATE);
      if (operation === "drop_duplicates") {
        setIsDuplicatesOpen(false);
      }
    } catch {
      // Error surfaced via banner
    }
  };

  const handleInspectDuplicates = async (subset) => {
    if (!session?.session_id) return null;
    return inspectDuplicates({
      sessionId: session.session_id,
      subset,
    });
  };

  const handleDropDuplicates = async ({ subset, keep }) => {
    await handleTransform(null, "drop_duplicates", { subset, keep });
    setIsDuplicatesOpen(false);
  };

  const handlePatchCell = async (rowId, column, value) => {
    if (!session?.session_id) return;
    setIsPatchingCell(true);
    setError(null);
    try {
      const payload = await patchCell({
        sessionId: session.session_id,
        rowId,
        column,
        value,
      });
      setSession(payload);
    } catch (err) {
      setError(err.message || "Error al guardar la edición manual de celda.");
    } finally {
      setIsPatchingCell(false);
    }
  };

  const handleApplyRecipe = async (recipe) => {
    if (!session?.session_id) return null;
    const payload = await applyRecipeJson({
      sessionId: session.session_id,
      recipe,
    });
    setSession(payload);
    return payload;
  };

  const handleFetchFuzzyGroups = async (column, threshold = 82) => {
    if (!session?.session_id) return { groups: [] };
    return fetchFuzzyGroups({
      sessionId: session.session_id,
      column,
      threshold,
    });
  };

  const handleRestoreOriginal = async () => {
    if (!session?.session_id) return;
    setIsResetting(true);
    setError(null);
    try {
      const payload = await resetSession(session.session_id);
      setSession(payload);
    } catch (err) {
      setError(err.message || "Error al restaurar el dataset original.");
    } finally {
      setIsResetting(false);
    }
  };

  const handleSelectColumn = (colName) => {
    setSelectedColumn(colName);
    setSelectionTick((t) => t + 1);
  };

  const handleApplyRecommendation = async (rec) => {
    if (!session?.session_id || !rec || applyingRecId) return;
    setApplyingRecId(rec.id);
    setError(null);
    try {
      if (rec.action_type === "reparse") {
        await handleReparse({
          sheetName: rec.params?.sheet_name ?? session.sheet_name ?? null,
          headerRow: rec.params?.header_row ?? 0,
        });
      } else if (rec.action_type === "transform" && rec.operation) {
        await handleTransform(
          rec.column ?? null,
          rec.operation,
          rec.params || {}
        );
      }
    } catch {
      // Error surfaced via banner
    } finally {
      setApplyingRecId(null);
    }
  };

  const handleExport = (format, { onlyClean = false } = {}) => {
    if (!session?.session_id) return;
    setIsExportMenuOpen(false);
    setExportedStepsCount(session.applied_steps_count ?? 0);
    exportFile(session.session_id, format, { onlyClean });
  };

  const handleNewFile = () => {
    const currentSteps = session?.applied_steps_count ?? 0;
    const hasUnexportedChanges =
      Boolean(session) &&
      (currentSteps > exportedStepsCount ||
        (currentSteps > 0 && exportedStepsCount === 0));

    if (hasUnexportedChanges) {
      const confirmed = window.confirm(
        "Tienes transformaciones sin exportar en esta sesión. ¿Seguro que deseas cerrar este archivo e iniciar uno nuevo?"
      );
      if (!confirmed) return;
    }

    clearActiveSessionId();
    pendingReconnectRef.current = false;
    setSession(null);
    setRecommendations([]);
    setIsRecommendationsOpen(false);
    setExportedStepsCount(0);
    setError(null);
    setSelectedColumn(null);
    setIsDuplicatesOpen(false);
    setIsRecipeOpen(false);
    setIsExportMenuOpen(false);
    setDiffState(INITIAL_DIFF_STATE);
  };

  const appliedStepsCount = session?.applied_steps_count ?? 0;

  // Header action button styling adapted for Dark Noir vs Excel Corporate Green bar
  const headerActionBtn = isExcel
    ? "bg-white/10 hover:bg-white/20 border-white/25 text-white"
    : "bg-[#1E1E1E] hover:bg-[#262626] border-[#2E2E2E] text-zinc-200";

  return (
    <div className="h-screen w-screen flex flex-col bg-[var(--bg-app)] text-[var(--text-primary)] overflow-hidden">
      {/* Studio Top Bar */}
      <header
        className={`h-14 px-3.5 bg-[var(--bg-header)] text-[var(--text-header)] border-b flex items-center justify-between gap-2 shrink-0 transition-colors ${
          isExcel ? "border-[#0B5E31] shadow-sm" : "border-[#2E2E2E]"
        }`}
      >
        {/* Left: Brand + Active File */}
        <div className="flex items-center gap-2.5 min-w-0">
          <div className="flex items-center gap-2 shrink-0">
            <div
              className={`w-8 h-8 rounded-lg border flex items-center justify-center relative ${
                isExcel
                  ? "bg-white/15 border-white/30"
                  : "bg-[#121212] border-[#2E2E2E]"
              }`}
            >
              {isExcel ? (
                <FileSpreadsheet className="w-4 h-4 text-white" />
              ) : (
                <>
                  <Activity className="w-4 h-4 text-[#00FF94]" />
                  <span className="absolute -top-0.5 -right-0.5 w-2 h-2 rounded-full bg-[#00FF94] shadow-[0_0_8px_#00FF94]" />
                </>
              )}
            </div>
            <div className="flex items-center gap-1.5">
              <span
                className={`font-mono text-sm font-bold tracking-wider ${
                  isExcel ? "text-white" : "text-zinc-100"
                }`}
              >
                DATA PREP STUDIO
              </span>
              <span
                className={`px-1.5 py-0.5 rounded border font-mono text-[9px] font-semibold tracking-widest ${
                  isExcel
                    ? "bg-white/15 border-white/30 text-white"
                    : "bg-[#00FF94]/10 border-[#00FF94]/30 text-[#00FF94]"
                }`}
              >
                RX-v4
              </span>
            </div>
          </div>

          {session && (
            <>
              <div
                className={`h-6 w-px mx-0.5 ${
                  isExcel ? "bg-white/25" : "bg-[#2E2E2E]"
                }`}
              />
              <div className="flex items-center gap-2 min-w-0">
                <FileSpreadsheet
                  className={`w-4 h-4 shrink-0 ${
                    isExcel ? "text-white/90" : "text-[#10B981]"
                  }`}
                />
                <span
                  className={`font-mono text-xs font-medium truncate max-w-[160px] ${
                    isExcel ? "text-white" : "text-zinc-200"
                  }`}
                  title={session.filename}
                >
                  {session.filename}
                </span>
                <span
                  className={`hidden 2xl:inline-flex px-2 py-0.5 rounded border font-mono text-[10px] ${
                    isExcel
                      ? "bg-black/15 border-white/20 text-white/90"
                      : "bg-[#121212] border-[#2E2E2E] text-zinc-400"
                  }`}
                >
                  {session.total_rows.toLocaleString("es-CL")} ×{" "}
                  {session.columns.length}
                </span>
              </div>
            </>
          )}
        </div>

        {/* Right: API Status, Theme Switcher, History, Integrity, Recipes, Audit & Export */}
        <div className="flex items-center gap-1.5 shrink-0">
          {/* API Health Badge */}
          <span
            title="Estado del backend API (verificación automática cada 15 s)"
            className={`inline-flex items-center gap-1.5 px-2 py-1 rounded border font-mono text-[10px] font-semibold tracking-wide transition-colors ${
              apiStatus === "online"
                ? isExcel
                  ? "bg-white/15 border-white/30 text-white"
                  : "bg-[#00FF94]/10 border-[#00FF94]/30 text-[#00FF94]"
                : apiStatus === "offline"
                ? isExcel
                  ? "bg-[#FDE7E9] border-[#C50F1F] text-[#A4262C]"
                  : "bg-[#EF4444]/10 border-[#EF4444]/40 text-[#EF4444]"
                : isExcel
                ? "bg-white/10 border-white/25 text-white/80"
                : "bg-[#121212] border-[#2E2E2E] text-zinc-400"
            }`}
          >
            <span
              className={`w-1.5 h-1.5 rounded-full shrink-0 ${
                apiStatus === "online"
                  ? isExcel
                    ? "bg-[#6EE7B7]"
                    : "bg-[#00FF94] shadow-[0_0_6px_#00FF94]"
                  : apiStatus === "offline"
                  ? isExcel
                    ? "bg-[#C50F1F]"
                    : "bg-[#EF4444] shadow-[0_0_6px_#EF4444]"
                  : "bg-zinc-400 animate-pulse"
              }`}
            />
            <span className="whitespace-nowrap">
              {apiStatus === "online"
                ? "API ONLINE"
                : apiStatus === "offline"
                ? "API OFFLINE — Ejecuta launch_studio.bat"
                : "API..."}
            </span>
          </span>

          {/* Theme Switcher */}
          <ThemeSwitcher theme={theme} onChangeTheme={setTheme} />

          {!session && (
            <button
              type="button"
              onClick={() =>
                setGsheetsModal({ isOpen: true, mode: "import" })
              }
              className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded border font-mono text-xs font-semibold transition-colors ${
                isExcel
                  ? "bg-white hover:bg-[#E6F2EB] border-white text-[#107C41] shadow-sm"
                  : "bg-[#1E1E1E] hover:bg-[#262626] border-[#2E2E2E] hover:border-[#00FF94]/60 text-zinc-200"
              }`}
            >
              <CloudDownload
                className={`w-3.5 h-3.5 ${
                  isExcel ? "text-[#107C41]" : "text-[#00FF94]"
                }`}
              />
              Conectar Google Sheets
            </button>
          )}

          {session && (
            <>
              {/* Undo / Redo History Controls */}
              <div
                className={`inline-flex items-center rounded border p-0.5 ${
                  isExcel
                    ? "bg-black/15 border-white/25"
                    : "bg-[#121212] border-[#2E2E2E]"
                }`}
              >
                <button
                  type="button"
                  disabled={!session.can_undo || isHistoryBusy || isTransforming}
                  onClick={handleUndo}
                  title="Deshacer (Ctrl+Z)"
                  className={`inline-flex items-center gap-1 px-2 py-1 rounded font-mono text-xs transition-colors disabled:opacity-35 disabled:hover:bg-transparent ${
                    isExcel
                      ? "text-white hover:bg-white/15"
                      : "text-zinc-200 hover:bg-[#242424]"
                  }`}
                >
                  <Undo2 className="w-3.5 h-3.5" />
                  <span className="hidden 2xl:inline">Deshacer</span>
                </button>
                <div
                  className={`w-px h-4 ${
                    isExcel ? "bg-white/25" : "bg-[#2E2E2E]"
                  }`}
                />
                <button
                  type="button"
                  disabled={!session.can_redo || isHistoryBusy || isTransforming}
                  onClick={handleRedo}
                  title="Rehacer (Ctrl+Y)"
                  className={`inline-flex items-center gap-1 px-2 py-1 rounded font-mono text-xs transition-colors disabled:opacity-35 disabled:hover:bg-transparent ${
                    isExcel
                      ? "text-white hover:bg-white/15"
                      : "text-zinc-200 hover:bg-[#242424]"
                  }`}
                >
                  <Redo2 className="w-3.5 h-3.5" />
                  <span className="hidden 2xl:inline">Rehacer</span>
                </button>
              </div>

              {/* Contextual Recommendations Popover */}
              <div ref={recMenuRef} className="relative">
                <button
                  type="button"
                  onClick={() => setIsRecommendationsOpen((prev) => !prev)}
                  title="Ver recomendaciones automáticas de limpieza y validación"
                  className={`inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded border font-mono text-xs font-semibold transition-colors ${headerActionBtn} ${
                    !isExcel ? "hover:border-[#00FF94]/60" : ""
                  }`}
                >
                  <Lightbulb
                    className={`w-3.5 h-3.5 ${
                      recommendations.length > 0
                        ? isExcel
                          ? "text-amber-200"
                          : "text-[#F59E0B]"
                        : isExcel
                        ? "text-white/80"
                        : "text-zinc-400"
                    }`}
                  />
                  <span className="hidden lg:inline">
                    Recomendaciones ({recommendations.length})
                  </span>
                  <span className="lg:hidden">{recommendations.length}</span>
                </button>

                {isRecommendationsOpen && (
                  <div className="absolute right-0 mt-1.5 w-[380px] max-w-[90vw] rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] shadow-2xl z-50 overflow-hidden">
                    <div className="px-3.5 py-2.5 bg-[var(--bg-panel-header)] border-b border-[var(--border-subtle)] flex items-center justify-between gap-2">
                      <div className="flex items-center gap-2">
                        <Lightbulb className="w-3.5 h-3.5 text-[var(--state-warn-accent)]" />
                        <span className="font-mono text-xs font-semibold text-[var(--text-primary)]">
                          Recomendaciones ({recommendations.length})
                        </span>
                      </div>
                      <button
                        type="button"
                        onClick={() => setIsRecommendationsOpen(false)}
                        className="p-0.5 rounded hover:bg-[var(--bg-surface-hover)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                        aria-label="Cerrar recomendaciones"
                      >
                        <X className="w-3.5 h-3.5" />
                      </button>
                    </div>

                    <div className="max-h-96 overflow-y-auto p-2.5 space-y-2 bg-[var(--bg-modal-body)]">
                      {recommendations.length === 0 ? (
                        <div className="py-6 px-4 text-center flex flex-col items-center gap-1.5">
                          <CheckCircle2 className="w-6 h-6 text-[var(--state-sanitized-accent)]" />
                          <div className="font-mono text-xs font-semibold text-[var(--text-primary)]">
                            Sin acciones pendientes
                          </div>
                          <p className="text-[11px] text-[var(--text-secondary)]">
                            No se detectaron problemas estructurales ni sugerencias automáticas adicionales.
                          </p>
                        </div>
                      ) : (
                        recommendations.map((rec) => {
                          const isBusy =
                            applyingRecId === rec.id ||
                            isTransforming ||
                            isReparsing;
                          return (
                            <div
                              key={rec.id}
                              className="rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] p-2.5 flex items-start justify-between gap-2.5"
                            >
                              <div className="min-w-0 flex-1">
                                <div className="flex items-center gap-1.5 flex-wrap">
                                  <span className="text-xs font-semibold text-[var(--text-primary)] leading-snug">
                                    {rec.title}
                                  </span>
                                  {rec.column && (
                                    <span className="px-1.5 py-0.2 rounded bg-[var(--bg-input)] border border-[var(--border-subtle)] font-mono text-[10px] text-[var(--text-secondary)]">
                                      {rec.column}
                                    </span>
                                  )}
                                </div>
                                <p className="mt-1 text-[11px] text-[var(--text-secondary)] leading-snug">
                                  {rec.description}
                                </p>
                              </div>
                              <button
                                type="button"
                                disabled={isBusy}
                                onClick={() => handleApplyRecommendation(rec)}
                                className="shrink-0 inline-flex items-center gap-1 px-2.5 py-1.5 rounded bg-[var(--accent-primary)] hover:bg-[var(--accent-primary-hover)] text-[var(--accent-on-primary)] font-mono text-[11px] font-bold transition-colors disabled:opacity-50"
                              >
                                {applyingRecId === rec.id && (
                                  <RefreshCw className="w-3 h-3 animate-spin" />
                                )}
                                Aplicar
                              </button>
                            </div>
                          );
                        })
                      )}
                    </div>
                  </div>
                )}
              </div>

              <button
                type="button"
                onClick={() => setIsDuplicatesOpen(true)}
                className={`inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded border font-mono text-xs font-semibold transition-colors ${headerActionBtn} ${
                  !isExcel ? "hover:border-[#F59E0B]/60" : ""
                }`}
              >
                <CopyMinus
                  className={`w-3.5 h-3.5 ${
                    isExcel ? "text-amber-200" : "text-[#F59E0B]"
                  }`}
                />
                <span className="hidden lg:inline">Duplicados</span>
              </button>

              <button
                type="button"
                onClick={() => setIsRecipeOpen(true)}
                className={`inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded border font-mono text-xs font-semibold transition-colors ${headerActionBtn} ${
                  !isExcel ? "hover:border-[#00FF94]/60" : ""
                }`}
              >
                <ScrollText
                  className={`w-3.5 h-3.5 ${
                    isExcel ? "text-white" : "text-[#00FF94]"
                  }`}
                />
                <span>Recetas</span>
                {appliedStepsCount > 0 && (
                  <span
                    className={`px-1.5 rounded text-[10px] ${
                      isExcel
                        ? "bg-white text-[#107C41] font-bold"
                        : "bg-[#00FF94]/15 text-[#00FF94]"
                    }`}
                  >
                    {appliedStepsCount}
                  </span>
                )}
              </button>

              <button
                type="button"
                onClick={() => downloadAuditReport(session.session_id)}
                title="Descargar reporte técnico de auditoría (cleaning_audit.md)"
                className={`inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded border font-mono text-xs font-semibold transition-colors ${headerActionBtn} ${
                  !isExcel ? "hover:border-zinc-500" : ""
                }`}
              >
                <FileText
                  className={`w-3.5 h-3.5 ${
                    isExcel ? "text-white" : "text-zinc-300"
                  }`}
                />
                <span className="hidden xl:inline">Auditoría (.md)</span>
              </button>

              {appliedStepsCount > 0 && (
                <button
                  type="button"
                  disabled={isResetting || isTransforming}
                  onClick={handleRestoreOriginal}
                  title="Restaurar dataset al estado inicial de ingesta"
                  className={`inline-flex items-center gap-1 px-2.5 py-1.5 rounded border font-mono text-xs font-semibold transition-colors disabled:opacity-50 ${
                    isExcel
                      ? "bg-[#FFF4CE] hover:bg-[#FFEBB0] border-[#C19C00] text-[#795E00]"
                      : "bg-[rgba(245,158,11,0.12)] hover:bg-[rgba(245,158,11,0.2)] border-[#F59E0B]/50 text-[#F59E0B]"
                  }`}
                >
                  <RotateCcw
                    className={`w-3.5 h-3.5 ${isResetting ? "animate-spin" : ""}`}
                  />
                  <span className="hidden 2xl:inline">Restaurar</span>
                </button>
              )}

              <button
                type="button"
                onClick={() =>
                  setGsheetsModal({ isOpen: true, mode: "import" })
                }
                title="Importar otro documento desde Google Sheets"
                className={`inline-flex items-center gap-1 px-2.5 py-1.5 rounded border text-xs font-medium transition-colors ${headerActionBtn}`}
              >
                <CloudDownload
                  className={`w-3.5 h-3.5 ${
                    isExcel ? "text-white" : "text-[#10B981]"
                  }`}
                />
                <span className="hidden 2xl:inline">GSheets</span>
              </button>

              <button
                type="button"
                onClick={handleNewFile}
                title="Cargar un nuevo archivo local"
                className={`inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded border text-xs font-medium transition-colors ${headerActionBtn}`}
              >
                <FolderUp className="w-3.5 h-3.5" />
                <span className="hidden 2xl:inline">Nuevo</span>
              </button>

              {/* Unified Export Dropdown Menu */}
              <div ref={exportMenuRef} className="relative">
                <button
                  type="button"
                  onClick={() => setIsExportMenuOpen((prev) => !prev)}
                  className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded font-mono text-xs font-bold transition-colors ${
                    isExcel
                      ? "bg-white hover:bg-[#E6F2EB] text-[#107C41] shadow-sm"
                      : "bg-[#00FF94] hover:bg-[#00e686] text-[#091811] shadow-[0_0_16px_rgba(0,255,148,0.28)]"
                  }`}
                >
                  <Download className="w-3.5 h-3.5" />
                  <span>Exportar</span>
                  <ChevronDown className="w-3.5 h-3.5" />
                </button>

                {isExportMenuOpen && (
                  <div className="absolute right-0 mt-1.5 w-64 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] shadow-2xl py-1.5 z-50 font-mono text-xs">
                    <div className="px-3.5 py-1 text-[10px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">
                      Tabla Completa
                    </div>
                    <button
                      type="button"
                      onClick={() => handleExport("csv")}
                      className="w-full px-3.5 py-2 text-left hover:bg-[var(--bg-surface-hover)] flex items-center gap-2.5 text-[var(--text-primary)]"
                    >
                      <FileSpreadsheet className="w-4 h-4 text-[var(--state-sanitized-accent)]" />
                      <div>
                        <div className="font-semibold">CSV (UTF-8)</div>
                        <div className="text-[10px] text-[var(--text-muted)]">
                          UTF-8 BOM compatible Excel
                        </div>
                      </div>
                    </button>

                    <button
                      type="button"
                      onClick={() => handleExport("xlsx")}
                      className="w-full px-3.5 py-2 text-left hover:bg-[var(--bg-surface-hover)] flex items-center gap-2.5 text-[var(--text-primary)]"
                    >
                      <FileSpreadsheet className="w-4 h-4 text-[var(--accent-primary)]" />
                      <div>
                        <div className="font-semibold">Excel (.xlsx)</div>
                        <div className="text-[10px] text-[var(--text-muted)]">
                          Encabezados en negrita y auto-ancho
                        </div>
                      </div>
                    </button>

                    <button
                      type="button"
                      onClick={() => handleExport("parquet")}
                      className="w-full px-3.5 py-2 text-left hover:bg-[var(--bg-surface-hover)] flex items-center gap-2.5 text-[var(--text-primary)]"
                    >
                      <Database className="w-4 h-4 text-[var(--state-warn-accent)]" />
                      <div>
                        <div className="font-semibold">Parquet (.parquet)</div>
                        <div className="text-[10px] text-[var(--text-muted)]">
                          Columnar tipado para BI / Data Lake
                        </div>
                      </div>
                    </button>

                    <div className="my-1.5 border-t border-[var(--border-subtle)]" />

                    <div className="px-3.5 py-1 text-[10px] font-semibold uppercase tracking-wider text-[var(--state-sanitized-text)]">
                      Exportar Solo Filas Sanas (Sin Nulos)
                    </div>

                    <button
                      type="button"
                      onClick={() => handleExport("xlsx", { onlyClean: true })}
                      className="w-full px-3.5 py-2 text-left hover:bg-[var(--bg-surface-hover)] flex items-center gap-2.5 text-[var(--text-primary)]"
                    >
                      <CheckCircle2 className="w-4 h-4 text-[var(--state-sanitized-accent)]" />
                      <div>
                        <div className="font-semibold">Excel Solo Sanas (.xlsx)</div>
                        <div className="text-[10px] text-[var(--text-muted)]">
                          0 errores y 0 valores nulos
                        </div>
                      </div>
                    </button>

                    <button
                      type="button"
                      onClick={() => handleExport("csv", { onlyClean: true })}
                      className="w-full px-3.5 py-2 text-left hover:bg-[var(--bg-surface-hover)] flex items-center gap-2.5 text-[var(--text-primary)]"
                    >
                      <CheckCircle2 className="w-4 h-4 text-[var(--accent-primary)]" />
                      <div>
                        <div className="font-semibold">CSV Solo Sanas (.csv)</div>
                        <div className="text-[10px] text-[var(--text-muted)]">
                          UTF-8 BOM — 100% libre de nulos
                        </div>
                      </div>
                    </button>

                    <div className="my-1.5 border-t border-[var(--border-subtle)]" />

                    <button
                      type="button"
                      onClick={() => {
                        setIsExportMenuOpen(false);
                        setGsheetsModal({ isOpen: true, mode: "export" });
                      }}
                      className="w-full px-3.5 py-2 text-left hover:bg-[var(--bg-surface-hover)] flex items-center gap-2.5 text-[var(--text-primary)]"
                    >
                      <CloudUpload className="w-4 h-4 text-[var(--accent-primary)]" />
                      <div>
                        <div className="font-semibold">Google Sheets</div>
                        <div className="text-[10px] text-[var(--text-muted)]">
                          Escribir vía Service Account
                        </div>
                      </div>
                    </button>
                  </div>
                )}
              </div>
            </>
          )}
        </div>
      </header>

      {/* Inline error banner when session is active */}
      {session && error && (
        <div className="px-4 py-2 bg-[var(--state-error-bg)] border-b border-[var(--state-error-border)] flex items-center justify-between text-xs font-mono text-[var(--state-error-text)] shrink-0">
          <div className="flex items-center gap-2">
            <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
            <span>{error}</span>
          </div>
          <button
            type="button"
            onClick={() => setError(null)}
            className="p-0.5 hover:bg-[var(--state-error-bg-hover)] rounded"
            aria-label="Cerrar error"
          >
            <X className="w-3.5 h-3.5" />
          </button>
        </div>
      )}

      {/* Main Content */}
      {!session && isRestoringSession ? (
        <div className="flex-1 flex items-center justify-center p-6 noir-grid-bg">
          <div className="rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] px-6 py-5 flex items-center gap-3 shadow-sm">
            <RefreshCw className="w-4 h-4 text-[var(--accent-primary)] animate-spin shrink-0" />
            <div>
              <div className="font-mono text-xs font-semibold text-[var(--text-primary)]">
                Restaurando sesión de trabajo...
              </div>
              <div className="text-[11px] text-[var(--text-secondary)] mt-0.5">
                Recuperando archivo, transformaciones e historial desde el servidor local.
              </div>
            </div>
          </div>
        </div>
      ) : !session ? (
        <FileDropzone
          theme={theme}
          onFileSelected={handleFileSelected}
          onOpenGoogleSheets={() =>
            setGsheetsModal({ isOpen: true, mode: "import" })
          }
          isLoading={isUploading}
          error={error}
        />
      ) : (
        <div className="flex-1 flex flex-col min-h-0 overflow-hidden">
          <ParseControlsBar
            fileType={session.file_type}
            encoding={session.encoding}
            delimiter={session.delimiter}
            sheetNames={session.sheet_names}
            sheetName={session.sheet_name}
            headerRow={session.header_row}
            rawPreview={session.raw_preview}
            isReparsing={isReparsing}
            onReparse={handleReparse}
          />

          <div className="flex-1 flex min-h-0 overflow-hidden">
            {selectedColumn && session.columns.includes(selectedColumn) && (
              <TransformPanel
                column={selectedColumn}
                columnProfile={selectedColumnProfile}
                cellState={session.cell_states?.[selectedColumn]}
                isTransforming={isTransforming}
                lastOperation={session.last_operation}
                onTransform={handleTransform}
                onPreviewDiff={handleOpenPreviewDiff}
                onFetchFuzzyGroups={handleFetchFuzzyGroups}
                onClose={() => setSelectedColumn(null)}
              />
            )}

            <DataGrid
              theme={theme}
              columns={session.columns}
              rows={session.rows}
              profileColumns={session.profile?.columns || []}
              cellStates={session.cell_states || {}}
              totalRows={session.total_rows}
              previewRows={session.preview_rows}
              selectedColumn={selectedColumn}
              selectionTick={selectionTick}
              isPatchingCell={isPatchingCell}
              onSelectColumn={handleSelectColumn}
              onPatchCell={handlePatchCell}
            />

            <DiagnosticsPanel
              theme={theme}
              profile={session.profile}
              selectedColumn={selectedColumn}
              onSelectColumn={handleSelectColumn}
            />
          </div>
        </div>
      )}

      {/* Phase 3 & Phase 4 Modals */}
      <DuplicatesModal
        isOpen={isDuplicatesOpen}
        columns={session?.columns || []}
        onInspect={handleInspectDuplicates}
        onPreviewDiff={handleOpenPreviewDiff}
        onApplyDrop={handleDropDuplicates}
        isApplying={isTransforming}
        onClose={() => setIsDuplicatesOpen(false)}
      />

      <DiffPreviewModal
        isOpen={diffState.isOpen}
        title={diffState.title}
        diffData={diffState.diffData}
        isLoading={diffState.isLoading}
        isApplying={isTransforming}
        error={diffState.error}
        onCancel={() => setDiffState(INITIAL_DIFF_STATE)}
        onConfirm={handleConfirmDiff}
      />

      <RecipeModal
        isOpen={isRecipeOpen}
        appliedSteps={session?.applied_steps || []}
        onExportJson={() => session && exportRecipeJson(session.session_id)}
        onExportPy={() => session && exportRecipePy(session.session_id)}
        onApplyRecipe={handleApplyRecipe}
        onClose={() => setIsRecipeOpen(false)}
      />

      <GoogleSheetsModal
        isOpen={gsheetsModal.isOpen}
        mode={gsheetsModal.mode}
        onImportSheet={handleImportGoogleSheet}
        onExportSheet={handleExportGoogleSheet}
        onClose={() =>
          setGsheetsModal((prev) => ({ ...prev, isOpen: false }))
        }
      />
    </div>
  );
}
