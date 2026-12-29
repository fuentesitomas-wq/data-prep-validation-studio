# Auditoría Técnica de Limpieza y Validación — Data Prep Studio

## 1. Metadatos del Dataset

- **Archivo origen:** `dataset_integral_pruebas_dpvs.xlsx`
- **Fecha/Hora de auditoría:** `2026-12-29 21:22:47 UTC`
- **Formato detectado:** `XLSX`
- **Encoding detectado:** `N/A (binario XLSX)`
- **Delimitador detectado:** N/A
- **Hoja seleccionada (XLSX):** `Ventas_ERP_Sucio`
- **Fila de encabezado (0-indexed):** `3`
- **Pasos de transformación registrados:** `8`

## 2. Resumen Ejecutivo de Calidad (Antes vs. Después)

| Métrica | Inicial (Ingesta) | Final (Actual) | Variación |
| :--- | :---: | :---: | :---: |
| **Health Score Global** | `86.4 / 100` | `91.9 / 100` | `+5.5` |
| **Total Filas** | `25` | `24` | `-1` |
| **Total Columnas** | `13` | `12` | `-1` |
| **Celdas con Errores / Anomalías** | `0` | `4` | `+4` |

## 3. Bitácora Cronológica de Transformaciones (`applied_steps`)

1. **`unify_dates_iso`** sobre `Fecha_Emision` — parámetros: `{"dayfirst": true}` — impacto: **24** celda(s)/fila(s) _(UTC: 2026-12-29T21:19:48.004101Z)_.
2. **`normalize_fake_nulls`** sobre `Codigo_Postal` — parámetros: `{"tokens": ["", "n/a", "na", "null", "none", "-", "--", "sin informacion", "sin información", "s/i", "#n/a", "nan"], "extra_tokens": ["@@@"]}` — impacto: **1** celda(s)/fila(s) _(UTC: 2026-12-29T21:21:15.072117Z)_.
3. **`parse_numeric_currency`** sobre `Monto_Bruto` — parámetros: `{"target_type": "int"}` — impacto: **25** celda(s)/fila(s) _(UTC: 2026-12-29T21:21:48.037242Z)_.
4. **`drop_column`** sobre `col_12` — parámetros: `{}` — impacto: **25** celda(s)/fila(s) _(UTC: 2026-12-29T21:22:09.245330Z)_.
5. **`drop_duplicates`** sobre `Dataset completo` — parámetros: `{"subset": null, "keep": "most_complete"}` — impacto: **1** celda(s)/fila(s) _(UTC: 2026-12-29T21:22:12.366327Z)_.
6. **`validate_column_rule`** sobre `RUT_Cliente` — parámetros: `{"rule": "rut_cl"}` — impacto: **2** celda(s)/fila(s) _(UTC: 2026-12-29T21:22:14.395507Z)_.
7. **`parse_numeric_currency`** sobre `Monto_Bruto` — parámetros: `{"target_type": "float"}` — impacto: **1** celda(s)/fila(s) _(UTC: 2026-12-29T21:22:21.247020Z)_.
8. **`normalize_fake_nulls`** sobre `Observaciones` — parámetros: `{}` — impacto: **6** celda(s)/fila(s) _(UTC: 2026-12-29T21:22:35.164000Z)_.

## 4. Diagnóstico Detallado por Columna

| Columna | Tipo Inferido | Health Inicial | Health Final | % Nulos Final | Errores Pendientes | Alertas Activas |
| :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| `ID_Venta` | `Integer` | `100.0` | `100.0` | `0.00%` | `0` | Ninguna |
| `Fecha_Emision` | `Date` | `85.0` | `80.8` | `0.00%` | `1` | MIXED_TYPES, VALIDATION_ERRORS |
| `Cliente` | `String` | `100.0` | `100.0` | `0.00%` | `0` | Ninguna |
| `RUT_Cliente` | `String` | `100.0` | `91.7` | `0.00%` | `2` | VALIDATION_ERRORS |
| `Ciudad` | `String` | `100.0` | `100.0` | `0.00%` | `0` | Ninguna |
| `Email` | `Email` | `82.6` | `82.5` | `4.17%` | `0` | MIXED_TYPES |
| `Telefono` | `String` | `100.0` | `100.0` | `0.00%` | `0` | Ninguna |
| `Codigo_Postal` | `Integer` | `85.0` | `97.5` | `4.17%` | `0` | Ninguna |
| `Monto_Bruto` | `Float` | `85.0` | `80.8` | `0.00%` | `1` | MIXED_TYPES, VALIDATION_ERRORS |
| `Descuento` | `Integer` | `88.0` | `87.5` | `20.83%` | `0` | HIGH_NULLS |
| `Estado` | `String` | `100.0` | `100.0` | `0.00%` | `0` | Ninguna |
| `Observaciones` | `String` | `97.6` | `82.5` | `29.17%` | `0` | HIGH_NULLS |

## 5. Checklist Human-in-the-Loop

Las siguientes columnas mantienen registros marcados en rojo que requieren revisión o corrección manual:

- [ ] **`Fecha_Emision`**: **1** registro(s) con error/anomalía (filas: #13).
- [ ] **`RUT_Cliente`**: **2** registro(s) con error/anomalía (filas: #8, #17).
- [ ] **`Monto_Bruto`**: **1** registro(s) con error/anomalía (filas: #9).


