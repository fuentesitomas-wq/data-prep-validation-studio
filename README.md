# Data Prep & Validation Studio

![CI](https://github.com/fuentesitomas-wq/data-prep-validation-studio/actions/workflows/ci.yml/badge.svg)

Estudio interactivo **local-first** de perfilado, limpieza estructural, validación de reglas de negocio y generación de pipelines reproducibles para datasets tabulares sucios (CSV, Excel `.xlsx` y Google Sheets), diseñado con foco en datos reales de ERPs y formatos **LATAM**.

![Data Prep & Validation Studio — Excel Light con diagnóstico Rayos X y formato condicional en vivo](docs/screenshots/screenshot_1.png)

---

## 1. Propuesta de Valor

- **100% Local-First y Privado:** Todos los datos se procesan en memoria y disco local (`127.0.0.1:8010`). Las credenciales de Google Sheets (opcionales) nunca se persisten en disco ni se exponen en errores HTTP 422.
- **Limpieza No Destructiva con Trazabilidad por Celda:** Ningún dato inválido se pierde silenciosamente: los valores no parseables se conservan y marcan por identidad estable de fila (`__row_id`), con flujo *Human-in-the-Loop* (doble clic con revalidación en vivo) e historial *Undo / Redo* de hasta 25 estados.
- **Nativo para Realidad LATAM:** Detección inteligente de delimitador `;` con coma decimal (`1250,5`), parseo monetario unificado (`$ 1.250.500`, `($ 500)`, rechazo seguro de doble signo `(-1.250)` y porcentajes `15%`), validación estricta de **RUT chileno (Módulo 11 ASCII)**, fechas `DD/MM/YYYY` + seriales Excel con guardas de rango y conectores en español para *Title Case*.
- **De la Exploración a Producción:** Exporta recetas portables JSON, código Python/Polars autónomo libre de inyección (`pipeline_limpieza.py`) y auditoría técnica ejecutiva (`cleaning_audit.md`).

---

## 2. Capturas y Flujo Visual

### Motor de Recomendaciones Contextuales en 1 clic
Detecta automáticamente encabezados ERP desplazados, columnas vacías, duplicados, montos mixtos, columnas de RUT sin validar, falsos nulos y fechas en texto para resolverlos en un solo clic.

![Motor de Recomendaciones Contextuales en 1 clic](docs/screenshots/screenshot_2.png)

### Vista Previa Diff (Dry-Run) antes de confirmar cambios masivos
Simula cualquier transformación sobre una copia segura en memoria mostrando filas eliminadas, celdas modificadas (antes/después) y anomalías marcadas antes de aplicar cambios reales.

![Vista Previa Diff (Dry-Run) antes de confirmar cambios masivos](docs/screenshots/screenshot_3.png)

### Auditoría Técnica Automática
Al finalizar una sesión, el estudio genera documentación reproducible con el antes/después del Health Score, la bitácora cronológica de pasos y el checklist *Human-in-the-Loop* de celdas pendientes:

- [Ver reporte de auditoría generado (sample_cleaning_audit.md)](docs/sample_cleaning_audit.md)
* [Manual de Usuario y Arquitectura Operativa (v1.0)](docs/USER_MANUAL.md)

<details>
<summary>Ver tema alternativo: Dark Tech Noir</summary>

<br />

![Data Prep & Validation Studio — Tema Dark Tech Noir](docs/screenshots/screenshot_4.png)

</details>

---

## 3. Arquitectura Técnica

```mermaid
flowchart LR
    subgraph UI["Frontend — React + Vite + TanStack Table/Virtual"]
        Web["Navegador Web (localhost:5175)"]
        Desktop["Escritorio Nativo Windows (pywebview / WebView2)"]
    end

    subgraph API["Backend Local — FastAPI (127.0.0.1:8010)"]
        Router["API REST + Locks por Sesión + Sanitización 422"]
        Core["Motores Polars Core\n(ingestor · profiler · cleaner · validator · integrity · recommender)"]
        Export["Exportación Segura\n(CSV BOM · XLSX anti-fórmula · Parquet · GSheets RAW)"]
        Codegen["Recipe Engine & Codegen JSON\n(Intérprete fijo sin interpolación)"]
    end

    subgraph Storage["Persistencia Local Segura (.sessions/<uuid>/)"]
        Raw["raw_source.bin (inmutable)"]
        Parquet["base.parquet + current.parquet"]
        Meta["meta.json (escritura atómica)"]
    end

    Web --> Router
    Desktop --> Router
    Router --> Core
    Core --> Parquet
    Core --> Meta
    Router --> Raw
    Router --> Export
    Router --> Codegen
```

### Garantías de Ingeniería y Seguridad
- **Identidad Estable (`__row_id`):** Cada fila recibe un identificador entero inmutable al ingestar; los estados de error/saneamiento sobreviven a deduplicaciones sin remapeo posicional y `__row_id` nunca se muestra al usuario ni se exporta.
- **Persistencia Sin `pickle`:** Sesiones almacenadas en carpetas `backend/.sessions/{uuid}/` mediante archivos atómicos **Parquet + JSON** con caché LRU en RAM (máximo 12 sesiones simultáneas), locks reentrantes por sesión (`threading.RLock`) contra *lost updates*, validación estricta UUID (`fullmatch`) y tope de carga de **50 MB** (HTTP 413).
- **Seguridad Aplicada:** `defusedxml` activo en `openpyxl` contra XML Bombs, motor RegEx lineal en Rust (Polars) inmune a **ReDoS**, escape contra *CSV/Excel Formula Injection* preservando números negativos válidos, y codegen Python basado estrictamente en `RECIPE_JSON` + allowlist de operaciones.

---

## 4. Capacidades Principales (5 Módulos + Experiencia de Estudio)

| Módulo | Capacidades Clave |
| :--- | :--- |
| **1. Ingesta Inteligente & Rayos X** | Detección de encoding (`UTF-8-SIG`, `UTF-16/32` BOM, `CP1252`, `Latin-1`), delimitador LATAM con penalización de coma decimal, selector de hoja y fila de encabezado ERP (`raw_preview`), Health Score `0–100` y alertas automáticas (`EMPTY_COLUMN`, `HIGH_NULLS`, `MIXED_TYPES`, `UNNAMED_COLUMN`, `VALIDATION_ERRORS`). |
| **2. Limpieza Estructural** | Trim/espacios múltiples, remoción de controles Unicode/invisibles (`\u200b`, `\x0b`, `\ufeff`, `\xad`), *Title Case* inteligente (apóstrofes, ordinales y conectores en español), remoción de diacríticos `NFD/NFC` (preserva `m²`, `Nº 5` y opción `preserve_ñ`) y parseo monetario/numérico con protección anti-pérdida. |
| **3. Validación, Fechas & Fuzzy** | Unificación a ISO `YYYY-MM-DD` (con guardas de seriales Excel `[18000..60000]` y rechazo determinista de fechas parciales), agrupación difusa segura con `token_sort_ratio` + guardas de identificadores numéricos/sufijos (`Sucursal 1/2`, `Zona A/B`), y validadores `email`, `rut_cl`, `phone`, `postal_code` y `custom_regex` lineal. |
| **4. Integridad & Human-in-the-Loop** | Inspección y eliminación de duplicados (`first`, `last`, `most_complete`) sin colapsar claves nulas, homologación de falsos nulos (`N/A`, `Sin información`, `-`), imputación (`fixed`, `mean`, `median`, `mode`, `ffill`), anomalías estadísticas (`IQR` interpolación lineal, negativos, fechas futuras, rangos), Vista Previa Diff (*dry-run*) y edición manual de celdas en vivo. |
| **5. Recetas, Auditoría & Conectores** | Exportación segura a CSV (UTF-8 BOM), Excel estilizado (`.xlsx`) y Parquet (tabla completa o *Solo Filas Sanas*), importación/exportación no destructiva a Google Sheets (`RAW`), recetas portables `.json`, script autónomo `pipeline_limpieza.py`, recomendaciones 1-clic y reporte `cleaning_audit.md`. |

- **Dual Theme:** Alternancia instantánea entre **Excel Light** (estética corporativa familiar para analistas financieros y operativos) y **Dark Tech Noir** (alto contraste técnico).
- **Modo Escritorio Nativo:** Empaquetable y ejecutable como ventana nativa Windows 11 vía `pywebview` (WebView2) sirviendo el frontend compilado desde el mismo origen sin consola visible (`launch_desktop.bat`).

---

## 5. Comparativa Honesta: Power Query vs. OpenRefine vs. Data Prep Studio

| Dimensión | Power Query (Excel / Power BI) | OpenRefine | Data Prep & Validation Studio |
| :--- | :--- | :--- | :--- |
| **Mejor escenario de uso** | ETL recurrente dentro del ecosistema Microsoft (Excel / Power BI) con múltiples fuentes y joins complejos. | Limpieza exploratoria masiva de texto, reconciliación con APIs externas (Wikidata) y facetas avanzadas en GREL. | Diagnóstico rápido de archivos sucios LATAM, validación no destructiva con corrección humana celda a celda y generación de pipelines Python/Polars listos para ingeniería. |
| **Perfilado & Health Score** | Perfilado por columna básico (1.000 filas por defecto). | Facetas manuales, sin índice global de salud. | **Rayos X automático** con Health Score por columna/dataset, alertas semánticas y recomendaciones 1-clic. |
| **Validadores LATAM nativos** | Requiere fórmulas M personalizadas. | Requiere expresiones GREL personalizadas. | **Nativos:** RUT chileno Módulo 11 estricto, coma decimal con `;`, moneda contable `($ 1.250)` y fechas mixtas. |
| **Exportación a código productivo** | Código M (acoplado a Microsoft). | Historial JSON (acoplado a OpenRefine). | **Script Python + Polars autónomo** (`pipeline_limpieza.py`) + receta JSON + auditoría `cleaning_audit.md`. |
| **Límite de complejidad** | Muy alto (joins, merges, conectores SQL/SaaS). | Alto en texto y transformaciones complejas. | Enfocado en preparación tabular de una tabla a la vez (sin joins multi-tabla en v1). |

---

## 6. Limitaciones Conocidas y Roadmap v2

### Limitaciones Actuales (MVP v1)
- **Estación local monousuario:** Pensado para ejecución en equipo local (`127.0.0.1`), sin autenticación multiusuario ni control de roles.
- **Límites de memoria y renderizado:** Subida acotada a **50 MB** por archivo (`HTTP 413`) y ventana de vista previa en grilla de hasta **10.000 filas** (las transformaciones y exportaciones operan siempre sobre el 100% del dataset).
- **Alcance monotabla:** Operaciones orientadas a una tabla/pestaña activa; no incluye `JOIN` ni `UNION` entre múltiples archivos.
- **Frontend en JavaScript (JSX):** Sin tipado estático TypeScript en la interfaz actual.

### Roadmap v2
1. **Paginación y ordenamiento server-side** para navegar datasets de >100.000 filas sin truncamiento de vista previa.
2. **Migración progresiva del frontend a TypeScript** con contratos compartidos desde el esquema OpenAPI de FastAPI.
3. **Motor multi-tabla ligero** (cruce por clave / `LEFT JOIN` y consolidación vertical de archivos mensuales con mismo esquema).
4. **Empaquetado distribuible firmado** (`.exe` / instalador Windows con PyInstaller + WebView2 embebido).

---

## 7. Guía Rápida de Instalación, Arranque y Tests

### Requisitos Previos
- **Python 3.11+** (recomendado 3.12)
- **Node.js 18+** y `npm`

### Instalación Manual
```powershell
# 1. Backend (entorno virtual + dependencias)
python -m venv backend\.venv
backend\.venv\Scripts\pip install -r backend\requirements.txt

# 2. Frontend (dependencias + build de producción)
cd frontend
npm install
npm run build
cd ..
```

### Arranque Rápido (Windows)
- **Modo Escritorio Nativo (recomendado):** Doble clic o ejecutar `launch_desktop.bat` (compila `frontend/dist` si falta y abre la ventana nativa WebView2 vía `backend/desktop.py`).
- **Modo Desarrollo Web (Vite + FastAPI):** Ejecutar `launch_studio.bat` (levanta API en `http://127.0.0.1:8010` y UI dev en `http://localhost:5175`).

### Ejecución de la Suite de Pruebas (`pytest`)
```powershell
backend\.venv\Scripts\pytest backend\tests -v
```
La suite verifica reglas de negocio y casos borde de `cleaner`/`validator`, ingesta LATAM/UTF-16/XLSX y escape de fórmulas, estabilidad de `__row_id`, persistencia Parquet+JSON sin `pickle`, sanitización HTTP 422, límite 50 MB (HTTP 413), concurrencia, seguridad contra inyección en codegen, paridad celda a celda motor vs. `pipeline_limpieza.py` e idempotencia.

---

## Licencia

Distribuido bajo licencia **MIT**. Consulta el archivo [LICENSE](LICENSE) para más detalles.
