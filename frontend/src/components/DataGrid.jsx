import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  useReactTable,
  getCoreRowModel,
  flexRender,
} from "@tanstack/react-table";
import { useVirtualizer } from "@tanstack/react-virtual";
import { Table2, AlertCircle, Filter, Pencil } from "lucide-react";

const ROW_HEIGHT = 34;
const INDEX_COL_WIDTH = 60;

function getHealthBarColor(score, isExcel) {
  if (score === undefined || score === null) {
    return isExcel ? "#A19F9D" : "#52525B";
  }
  if (score > 85) return isExcel ? "#107C41" : "#00FF94";
  if (score >= 60) return isExcel ? "#C19C00" : "#F59E0B";
  return isExcel ? "#C50F1F" : "#EF4444";
}

function estimateColumnWidth(colName) {
  const base = Math.max(150, colName.length * 10 + 70);
  return Math.min(300, base);
}

export default function DataGrid({
  theme = "dark",
  columns,
  rows,
  profileColumns,
  cellStates,
  totalRows,
  previewRows,
  selectedColumn,
  selectionTick,
  isPatchingCell,
  onSelectColumn,
  onPatchCell,
}) {
  const isExcel = theme === "excel";
  const scrollContainerRef = useRef(null);
  const headerRefs = useRef({});
  const [flashedColumn, setFlashedColumn] = useState(null);
  const [rowFilter, setRowFilter] = useState("all"); // "all" | "problems" | "clean"

  // Inline manual edit state (Human-in-the-Loop) keyed by stable __row_id
  const [editingCell, setEditingCell] = useState(null); // { rowId, column }
  const [editDraft, setEditDraft] = useState("");
  const initialDraftRef = useRef("");
  const cancelEditRef = useRef(false);

  // Never render internal __row_id as a visible data column
  const visibleColumns = useMemo(
    () => (columns || []).filter((c) => c !== "__row_id"),
    [columns]
  );

  const profileMap = useMemo(() => {
    const map = {};
    for (const col of profileColumns || []) {
      map[col.name] = col;
    }
    return map;
  }, [profileColumns]);

  // O(1) lookup sets per column keyed by original DataFrame row index
  const cellStateLookup = useMemo(() => {
    const map = {};
    if (!cellStates) return map;
    for (const [colName, state] of Object.entries(cellStates)) {
      map[colName] = {
        error: new Set(state?.error || []),
        sanitized: new Set(state?.sanitized || []),
      };
    }
    return map;
  }, [cellStates]);

  // Preserve stable __row_id across row filters (fallback to positional idx if absent)
  const indexedRows = useMemo(() => {
    return (rows || []).map((row, idx) => ({
      ...row,
      __row_id:
        row.__row_id !== undefined && row.__row_id !== null
          ? Number(row.__row_id)
          : idx,
    }));
  }, [rows]);

  const problemRowIds = useMemo(() => {
    const set = new Set();
    for (let idx = 0; idx < indexedRows.length; idx++) {
      const row = indexedRows[idx];
      const rowId = row.__row_id;
      let hasProblem = false;

      // 1. Any error state cell in current visible columns (keyed by stable __row_id)
      for (const colName of visibleColumns) {
        if (cellStateLookup[colName]?.error?.has(rowId)) {
          hasProblem = true;
          break;
        }
      }

      // 2. Any NULL / empty value in current visible columns
      if (!hasProblem) {
        for (const colName of visibleColumns) {
          const val = row[colName];
          if (
            val === null ||
            val === undefined ||
            (typeof val === "string" && val.trim() === "")
          ) {
            hasProblem = true;
            break;
          }
        }
      }

      if (hasProblem) {
        set.add(rowId);
      }
    }
    return set;
  }, [indexedRows, visibleColumns, cellStateLookup]);

  const cleanRowCount = Math.max(0, indexedRows.length - problemRowIds.size);

  const visibleRows = useMemo(() => {
    if (rowFilter === "problems") {
      return indexedRows.filter((row) => problemRowIds.has(row.__row_id));
    }
    if (rowFilter === "clean") {
      return indexedRows.filter((row) => !problemRowIds.has(row.__row_id));
    }
    return indexedRows;
  }, [rowFilter, indexedRows, problemRowIds]);

  const startEditing = (rowId, colName, rawValue) => {
    if (isPatchingCell) return;
    const strVal =
      rawValue === null || rawValue === undefined ? "" : String(rawValue);
    cancelEditRef.current = false;
    initialDraftRef.current = strVal;
    setEditDraft(strVal);
    setEditingCell({ rowId, column: colName });
  };

  const commitEditing = async () => {
    if (!editingCell) return;
    const target = editingCell;
    const draft = editDraft;
    setEditingCell(null);

    if (cancelEditRef.current) {
      cancelEditRef.current = false;
      return;
    }

    if (draft === initialDraftRef.current) {
      return;
    }

    if (onPatchCell) {
      await onPatchCell(target.rowId, target.column, draft);
    }
  };

  const cancelEditing = () => {
    cancelEditRef.current = true;
    setEditingCell(null);
  };

  const tableColumns = useMemo(() => {
    const indexCol = {
      id: "__row_index__",
      header: () => "#",
      size: INDEX_COL_WIDTH,
      cell: ({ row }) => (
        <span className="font-mono text-[11px] text-[var(--text-muted)] select-none">
          {row.original.__row_id + 1}
        </span>
      ),
    };

    const dataCols = visibleColumns.map((colName) => ({
      id: colName,
      accessorFn: (row) => row[colName],
      size: estimateColumnWidth(colName),
      header: () => colName,
      cell: (info) => {
        const rowId = info.row.original.__row_id;
        const value = info.getValue();
        const isEditing =
          editingCell?.rowId === rowId && editingCell?.column === colName;

        if (isEditing) {
          return (
            <input
              type="text"
              autoFocus
              value={editDraft}
              onChange={(e) => setEditDraft(e.target.value)}
              onBlur={commitEditing}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  e.preventDefault();
                  e.currentTarget.blur();
                } else if (e.key === "Escape") {
                  e.preventDefault();
                  cancelEditing();
                }
              }}
              onClick={(e) => e.stopPropagation()}
              placeholder="NULL"
              className="w-full px-1.5 py-0.5 rounded bg-[var(--bg-input)] ring-2 ring-[var(--accent-primary)] font-mono text-xs text-[var(--text-primary)] focus:outline-none"
            />
          );
        }

        const isNull =
          value === null ||
          value === undefined ||
          (typeof value === "string" && value === "");

        if (isNull) {
          return (
            <span className="inline-flex items-center px-1.5 py-0.5 rounded font-mono text-[10px] font-semibold tracking-wider bg-[var(--state-warn-bg)] text-[var(--state-warn-text)] border border-[var(--state-warn-border)]">
              NULL
            </span>
          );
        }

        const strVal = String(value);
        if (strVal.trim() === "") {
          return (
            <span
              title="Celda solo con espacios en blanco (doble clic para editar)"
              className="inline-flex items-center px-1.5 py-0.5 rounded font-mono text-[10px] font-semibold tracking-wider bg-[var(--state-warn-bg)] text-[var(--state-warn-text)] border border-[var(--state-warn-border)]"
            >
              NULL
            </span>
          );
        }

        const colLookup = cellStateLookup[colName];
        const isError = colLookup?.error?.has(rowId);
        const isSanitized = !isError && colLookup?.sanitized?.has(rowId);

        return (
          <span
            className={`block truncate font-mono text-xs ${
              isError
                ? "text-[var(--state-error-cell-text)] font-semibold"
                : isSanitized
                ? "text-[var(--state-sanitized-cell-text)] font-medium"
                : "text-[var(--text-primary)]"
            }`}
            title={
              isError
                ? `Error de validación / anomalía: ${strVal} (doble clic para corregir)`
                : isSanitized
                ? `Dato saneado: ${strVal} (doble clic para editar)`
                : `${strVal} (doble clic para editar)`
            }
          >
            {strVal}
          </span>
        );
      },
    }));

    return [indexCol, ...dataCols];
  }, [visibleColumns, cellStateLookup, editingCell, editDraft]);

  const table = useReactTable({
    data: visibleRows,
    columns: tableColumns,
    getRowId: (row) => String(row.__row_id),
    getCoreRowModel: getCoreRowModel(),
  });

  const tableRows = table.getRowModel().rows;

  const rowVirtualizer = useVirtualizer({
    count: tableRows.length,
    getScrollElement: () => scrollContainerRef.current,
    estimateSize: () => ROW_HEIGHT,
    overscan: 15,
  });

  useEffect(() => {
    if (!selectedColumn) return;
    const container = scrollContainerRef.current;
    const thEl = headerRefs.current[selectedColumn];
    if (!container || !thEl) return;

    const targetLeft = Math.max(0, thEl.offsetLeft - INDEX_COL_WIDTH - 24);
    container.scrollTo({
      left: targetLeft,
      behavior: "smooth",
    });

    setFlashedColumn(selectedColumn);
    const timer = setTimeout(() => {
      setFlashedColumn((current) =>
        current === selectedColumn ? null : current
      );
    }, 1250);

    return () => clearTimeout(timer);
  }, [selectedColumn, selectionTick]);

  const virtualItems = rowVirtualizer.getVirtualItems();
  const totalSize = rowVirtualizer.getTotalSize();
  const paddingTop = virtualItems.length > 0 ? virtualItems[0].start : 0;
  const paddingBottom =
    virtualItems.length > 0
      ? totalSize - virtualItems[virtualItems.length - 1].end
      : 0;

  const totalTableWidth = tableColumns.reduce(
    (sum, col) => sum + (col.size || 160),
    0
  );

  if (visibleColumns.length === 0) {
    return (
      <div className="flex-1 flex flex-col items-center justify-center bg-[var(--bg-app)] text-[var(--text-muted)] p-8">
        <AlertCircle className="w-8 h-8 text-[var(--state-warn-accent)] mb-2" />
        <p className="font-mono text-sm text-[var(--text-primary)]">
          No hay columnas para mostrar con la fila de encabezado seleccionada.
        </p>
        <p className="mt-1 text-xs text-[var(--text-secondary)]">
          Abre &ldquo;Ver Crudo (Primeras 15 filas)&rdquo; y ajusta la fila de encabezado.
        </p>
      </div>
    );
  }

  return (
    <div className="flex-1 flex flex-col min-w-0 bg-[var(--bg-grid-row-even)] overflow-hidden">
      {/* Grid 3-State Filter & Human-in-the-Loop Hint Toolbar */}
      <div className="px-4 py-1.5 bg-[var(--bg-subbar)] border-b border-[var(--border-subtle)] flex flex-wrap items-center justify-between gap-2 shrink-0">
        <div
          role="group"
          aria-label="Filtro de filas por estado"
          className="inline-flex items-center gap-1 p-0.5 rounded-md bg-[var(--bg-input)] border border-[var(--border-subtle)] font-mono text-[11px]"
        >
          <Filter className="w-3 h-3 text-[var(--text-muted)] ml-1.5 mr-0.5 shrink-0" />
          <button
            type="button"
            onClick={() => setRowFilter("all")}
            aria-pressed={rowFilter === "all"}
            className={`px-2.5 py-1 rounded transition-colors ${
              rowFilter === "all"
                ? "bg-[var(--accent-soft)] text-[var(--accent-primary)] border border-[var(--accent-border)] font-semibold"
                : "text-[var(--text-secondary)] hover:text-[var(--text-primary)] border border-transparent"
            }`}
          >
            Todas ({indexedRows.length.toLocaleString("es-CL")})
          </button>
          <button
            type="button"
            onClick={() => setRowFilter("problems")}
            aria-pressed={rowFilter === "problems"}
            className={`px-2.5 py-1 rounded transition-colors ${
              rowFilter === "problems"
                ? "bg-[var(--state-error-bg)] text-[var(--state-error-btn-text)] border border-[var(--state-error-border)] font-semibold"
                : "text-[var(--text-secondary)] hover:text-[var(--text-primary)] border border-transparent"
            }`}
          >
            Con problemas / nulos ({problemRowIds.size.toLocaleString("es-CL")})
          </button>
          <button
            type="button"
            onClick={() => setRowFilter("clean")}
            aria-pressed={rowFilter === "clean"}
            className={`px-2.5 py-1 rounded transition-colors ${
              rowFilter === "clean"
                ? "bg-[var(--state-sanitized-bg)] text-[var(--state-sanitized-text)] border border-[var(--state-sanitized-border)] font-semibold"
                : "text-[var(--text-secondary)] hover:text-[var(--text-primary)] border border-transparent"
            }`}
          >
            Solo sanas / sin nulos ({cleanRowCount.toLocaleString("es-CL")})
          </button>
        </div>

        <div className="flex items-center gap-1.5 font-mono text-[10px] text-[var(--text-muted)]">
          <Pencil className="w-3 h-3 text-[var(--accent-primary)]" />
          <span>Doble clic en cualquier celda para edición manual</span>
        </div>
      </div>

      {/* Virtualized Scroll Area */}
      <div ref={scrollContainerRef} className="flex-1 overflow-auto relative">
        <table
          className="border-collapse table-fixed text-left"
          style={{ width: `${totalTableWidth}px`, minWidth: "100%" }}
        >
          <thead className="sticky top-0 z-20 bg-[var(--bg-grid-header)] shadow-[0_1px_0_var(--border-grid)]">
            {table.getHeaderGroups().map((headerGroup) => (
              <tr key={headerGroup.id}>
                {headerGroup.headers.map((header) => {
                  const colId = header.column.id;
                  const isIndex = colId === "__row_index__";
                  const colProfile = profileMap[colId];
                  const barColor = getHealthBarColor(
                    colProfile?.health_score,
                    isExcel
                  );
                  const hasAlerts = (colProfile?.alerts?.length || 0) > 0;
                  const isFlashed = flashedColumn === colId;
                  const isSelected = !isIndex && selectedColumn === colId;

                  return (
                    <th
                      key={header.id}
                      ref={(el) => {
                        if (!isIndex && el) {
                          headerRefs.current[colId] = el;
                        }
                      }}
                      onClick={() => {
                        if (!isIndex && onSelectColumn) {
                          onSelectColumn(colId);
                        }
                      }}
                      title={
                        isIndex
                          ? undefined
                          : `Clic para abrir herramientas de limpieza y validación de "${colId}"`
                      }
                      style={{ width: `${header.getSize()}px` }}
                      className={`relative border-r border-b border-[var(--border-grid)] select-none transition-colors ${
                        isIndex
                          ? "sticky left-0 z-30 bg-[var(--bg-grid-index)] text-center px-2 py-2.5 font-mono text-[11px] text-[var(--text-muted)]"
                          : `px-3 py-2 align-top cursor-pointer ${
                              isSelected
                                ? isExcel
                                  ? "grid-th-selected"
                                  : "bg-[#232A26] ring-1 ring-inset ring-[#00FF94]/60"
                                : "bg-[var(--bg-grid-header)] hover:bg-[var(--bg-grid-header-hover)]"
                            } ${isFlashed ? "col-focus-flash" : ""}`
                      }`}
                    >
                      {!isIndex && (
                        <div
                          className="absolute top-0 left-0 right-0 h-[3px]"
                          style={{ backgroundColor: barColor }}
                        />
                      )}

                      {isIndex ? (
                        flexRender(
                          header.column.columnDef.header,
                          header.getContext()
                        )
                      ) : (
                        <div className="flex flex-col gap-1 pt-0.5">
                          <div className="flex items-center justify-between gap-1.5">
                            <span
                              className={`text-xs font-semibold truncate ${
                                isSelected
                                  ? "text-[var(--accent-primary)]"
                                  : "text-[var(--text-grid-header)]"
                              }`}
                              title={colId}
                            >
                              {colId}
                            </span>
                            {hasAlerts && (
                              <span
                                title={colProfile.alerts.join(", ")}
                                className="w-2 h-2 rounded-full shrink-0"
                                style={{
                                  backgroundColor:
                                    colProfile.alerts.includes(
                                      "EMPTY_COLUMN"
                                    ) ||
                                    colProfile.alerts.includes("MIXED_TYPES") ||
                                    colProfile.alerts.includes(
                                      "VALIDATION_ERRORS"
                                    )
                                      ? isExcel
                                        ? "#C50F1F"
                                        : "#EF4444"
                                      : isExcel
                                      ? "#C19C00"
                                      : "#F59E0B",
                                }}
                              />
                            )}
                          </div>
                          <div className="flex items-center justify-between gap-2 font-mono text-[10px]">
                            <span className="text-[var(--text-secondary)]">
                              {colProfile?.inferred_type || "String"}
                            </span>
                            <span
                              className="font-semibold"
                              style={{ color: barColor }}
                            >
                              {colProfile
                                ? `${colProfile.health_score.toFixed(0)}%`
                                : ""}
                            </span>
                          </div>
                        </div>
                      )}
                    </th>
                  );
                })}
              </tr>
            ))}
          </thead>

          <tbody>
            {paddingTop > 0 && (
              <tr>
                <td
                  colSpan={tableColumns.length}
                  style={{ height: `${paddingTop}px`, padding: 0, border: 0 }}
                />
              </tr>
            )}

            {virtualItems.map((virtualRow) => {
              const row = tableRows[virtualRow.index];
              const rowId = row.original.__row_id;
              const isEven = virtualRow.index % 2 === 0;
              return (
                <tr
                  key={row.id}
                  style={{ height: `${ROW_HEIGHT}px` }}
                  className={`border-b border-[var(--border-grid)] transition-colors hover:bg-[var(--bg-grid-row-hover)] ${
                    isEven
                      ? "bg-[var(--bg-grid-row-even)]"
                      : "bg-[var(--bg-grid-row-odd)]"
                  }`}
                >
                  {row.getVisibleCells().map((cell) => {
                    const colId = cell.column.id;
                    const isIndex = colId === "__row_index__";
                    const isSelectedCol =
                      selectedColumn && colId === selectedColumn;

                    const colLookup = !isIndex ? cellStateLookup[colId] : null;
                    const isErrorCell = colLookup?.error?.has(rowId);
                    const isSanitizedCell =
                      !isErrorCell && colLookup?.sanitized?.has(rowId);

                    let cellStateClasses = "";
                    if (isErrorCell) {
                      cellStateClasses = "grid-cell-error";
                    } else if (isSanitizedCell) {
                      cellStateClasses = "grid-cell-sanitized";
                    } else if (isSelectedCol) {
                      cellStateClasses = "grid-cell-selected-col";
                    }

                    return (
                      <td
                        key={cell.id}
                        onDoubleClick={() => {
                          if (!isIndex) {
                            startEditing(rowId, colId, cell.getValue());
                          }
                        }}
                        style={{
                          width: `${cell.column.getSize()}px`,
                        }}
                        className={`border-r border-[var(--border-grid)] whitespace-nowrap overflow-hidden ${
                          isIndex
                            ? "sticky left-0 z-10 bg-[var(--bg-grid-index)] text-center px-2"
                            : `px-3 py-1.5 cursor-text ${cellStateClasses}`
                        }`}
                      >
                        {flexRender(
                          cell.column.columnDef.cell,
                          cell.getContext()
                        )}
                      </td>
                    );
                  })}
                </tr>
              );
            })}

            {paddingBottom > 0 && (
              <tr>
                <td
                  colSpan={tableColumns.length}
                  style={{
                    height: `${paddingBottom}px`,
                    padding: 0,
                    border: 0,
                  }}
                />
              </tr>
            )}
          </tbody>
        </table>
      </div>

      {/* Bottom Telemetry Bar */}
      <div className="px-4 py-1.5 bg-[var(--bg-toolbar)] border-t border-[var(--border-subtle)] flex flex-wrap items-center justify-between gap-2 text-[11px] font-mono text-[var(--text-secondary)] shrink-0">
        <div className="flex items-center gap-2">
          <Table2 className="w-3.5 h-3.5 text-[var(--accent-primary)]" />
          <span>
            {rowFilter === "problems"
              ? "Mostrando con problemas:"
              : rowFilter === "clean"
              ? "Mostrando solo sanas:"
              : "Filas renderizadas:"}{" "}
            <strong className="text-[var(--text-primary)]">
              {visibleRows.length.toLocaleString("es-CL")}
            </strong>{" "}
            de{" "}
            <strong className="text-[var(--text-primary)]">
              {(totalRows ?? rows.length).toLocaleString("es-CL")}
            </strong>
          </span>
          {totalRows > previewRows && (
            <span className="px-1.5 py-0.5 rounded bg-[var(--state-warn-bg)] text-[var(--state-warn-text)] border border-[var(--state-warn-border)] text-[10px]">
              Vista previa limitada a {previewRows.toLocaleString("es-CL")} filas (exportación incluye el 100%)
            </span>
          )}
        </div>
        <div className="flex items-center gap-3 text-[10px] text-[var(--text-secondary)]">
          <span className="inline-flex items-center gap-1">
            <span className="w-2 h-2 rounded-sm bg-[var(--state-sanitized-accent)]" />
            Saneada
          </span>
          <span className="inline-flex items-center gap-1">
            <span className="w-2 h-2 rounded-sm bg-[var(--state-error-accent)]" />
            Error
          </span>
          <span className="inline-flex items-center gap-1">
            <span className="w-2 h-2 rounded-sm bg-[var(--state-warn-accent)]" />
            NULL
          </span>
          <span>• {visibleColumns.length} cols</span>
        </div>
      </div>
    </div>
  );
}
