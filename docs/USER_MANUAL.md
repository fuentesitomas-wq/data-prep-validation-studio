# Data Prep & Validation Studio: Manual de Usuario y Arquitectura Operativa

**Versión del Documento:** 1.0 (Production-Hardened Release) | **Categoría:** Software de Preparación, Calidad y Gobierno de Datos Tabulares | **Entorno:** Aplicación de Escritorio Nativa (Windows 11) y Navegador Web Local

---

## 1. Resumen Ejecutivo y Propuesta de Valor

**Data Prep & Validation Studio** es una plataforma *local-first* de ingeniería, diagnóstico y saneamiento de datos tabulares diseñada bajo un flujo de trabajo no destructivo de grado profesional. Su propósito es transformar archivos provenientes de sistemas ERP, exportaciones contables, hojas de cálculo manuales o archivos CSV con codificaciones heterogéneas en conjuntos de datos limpios, tipados, validados y listos para inteligencia de negocios (Power BI, SQL, analítica avanzada) o carga en sistemas corporativos.

A diferencia de la edición manual tradicional en hojas de cálculo —donde los cambios ocurren sin trazabilidad y los formatos suelen alterarse de manera silenciosa—, la plataforma estructura el trabajo en cuatro etapas auditables: **Diagnóstico Preventivo**, **Saneamiento Estructural**, **Validación Humana Focalizada (Human-in-the-Loop)** y **Exportación con Evidencia de Auditoría**, incorporando además especialización nativa para estándares de Latinoamérica (codificaciones heredadas, delimitadores con coma decimal, parseo monetario dual y validación matemática de RUT chileno).

---

## 2. Arquitectura Operativa y Seguridad: Cómo Funciona el Sistema

Esta sección resume los principios técnicos, de seguridad y de gobierno de datos de la plataforma v1.0 para presentaciones ante equipos analíticos, áreas de control de gestión o gerencias.

### 2.1 Privacidad, Ejecución 100% Local y Modo Escritorio Nativo
El sistema opera íntegramente dentro de la estación de trabajo del analista mediante una arquitectura desacoplada en dos capas: una interfaz interactiva en **React + Vite + Tailwind** (con temas intercambiables *Corporate Excel Light* y *Dark Tech Noir*) y un motor tabular en Python impulsado por **FastAPI** y **Polars**.

Puede ejecutarse tanto en navegador web local (`launch_studio.bat`) como en modo aplicación de escritorio nativa de Windows 11 mediante **`pywebview` / Edge WebView2** (`launch_desktop.bat`), sin ventanas de consola visibles y con soporte multi-ventana en paralelo mediante aislamiento de sesión por instancia (`sessionStorage`). Ningún archivo financiero, nómina ni credencial se envía a servidores externos ni a modelos en la nube.

### 2.2 Ingesta Tolerante, Inmutabilidad de Origen e Identidad Estable (`__row_id`)
Cuando una planilla tradicional abre un archivo CSV, suele aplicar conversiones automáticas que eliminan ceros a la izquierda en códigos, corrompen tildes o invierten días y meses en fechas. **Data Prep & Validation Studio** invierte ese comportamiento:

* **Conservación del origen intacto:** Al cargar un archivo, el sistema persiste una copia inmutable de los bytes originales (`raw_source.bin`) y del estado base (`base.parquet`). Esto permite cambiar de pestaña en Excel o redefinir la fila de encabezados en cualquier momento sin volver a subir el archivo.
* **Lectura inicial sin pérdida:** Todas las columnas se ingieren inicialmente como texto puro (`Utf8`) y se evalúan mediante sondas estadísticas para inferir su tipo real sin destruir datos sucios antes del diagnóstico.
* **Identidad estable de filas (`__row_id`):** Al ingerir el archivo se asigna una columna entera interna e inmutable (`__row_id`) que permanece oculta en la interfaz y excluida de toda exportación. Todos los estados de celda, filtros y ediciones manuales apuntan a ese identificador, evitando cualquier desincronización al eliminar duplicados o navegar el historial.

### 2.3 Persistencia Segura sin `pickle` y Control de Concurrencia
* **Almacenamiento atómico Parquet + JSON:** Las sesiones activas se guardan en `backend/.sessions/{session_id}/` utilizando `raw_source.bin`, `base.parquet`, `current.parquet` y `meta.json` con escritura atómica (`os.replace`). Se elimina por completo la serialización `pickle`, evitando riesgos de ejecución de código arbitrario y la amplificación de escritura en disco.
* **Concurrencia y límites operativos:** Valida `session_id` como UUID estricto, coordina mutaciones mediante locks reentrantes (`threading.RLock`) por sesión, aplica caché LRU en memoria (`MAX_RAM_SESSIONS = 12`), impone tope de subida de 50 MB (`HTTP 413`), realiza limpieza automática de sesiones expiradas (>24h) y sanitiza respuestas de validación `HTTP 422` para que nunca se filtren credenciales de Google Sheets en respuestas ni logs.

### 2.4 Motor Determinista y Reglas Verificables
La plataforma no es una "caja negra" ni realiza aproximaciones probabilísticas sobre los valores:

* **Índice de Salud (*Health Score*):** Calcula una puntuación objetiva de 0 a 100 por columna y a nivel global ponderando completitud, consistencia de tipos y tasa de registros inválidos.
* **Validación matemática de identificadores:** La verificación de RUT chileno ejecuta el algoritmo oficial de Módulo 11 restringido a dígitos ASCII estrictos.
* **Expresiones regulares en tiempo lineal (sin ReDoS):** Los patrones RegEx personalizados se evalúan sobre el motor Rust de Polars (`str.contains`), evitando bloqueos por *backtracking* exponencial.
* **Detección estadística de anomalías:** Identifica valores atípicos mediante el método del Rango Intercuartílico (`IQR 1.5x`) con interpolación lineal (paridad exacta con Excel y Pandas), sin alterar los registros subyacentes.

### 2.5 Control de Riesgo (*Human-in-the-Loop*) y Automatización Segura
1. **Previsualización comparativa (*Vista Previa Diff*):** Antes de confirmar cualquier transformación masiva o eliminación de duplicados, el motor ejecuta un *dry-run* sobre un clon en memoria y muestra una comparativa *Antes vs. Después* con el conteo exacto de celdas y filas afectadas.
2. **Regla anti-pérdida de datos:** Si una columna numérica contiene texto irreductible (por ejemplo, `"PENDIENTE"` en una columna de montos), el sistema no convierte el valor a cero ni elimina la fila; lo conserva intacto y lo resalta en rojo para revisión humana.
3. **Recetas portables y *Codegen* inmune a inyección:** Las transformaciones visuales se exportan como **Receta JSON** (excluyendo ediciones manuales posicionales no replicables) o como un script Python independiente (`pipeline_limpieza.py`) construido con un intérprete fijo alimentado por la receta JSON embebida (`RECIPE_JSON`), eliminando cualquier riesgo de inyección de código y garantizando paridad exacta con el motor interactivo.
4. **Evidencia de auditoría automática:** Cada sesión genera el informe técnico `cleaning_audit.md` con la comparativa de salud inicial vs. final y la bitácora cronológica de reglas aplicadas.

---

## 3. Guía Funcional Detallada por Módulo

### 3.1 Módulo 1: Ingesta de Datos, Recomendaciones y Diagnóstico "Rayos X"
Permite incorporar fuentes tabulares locales o en la nube y obtener una radiografía inmediata de la calidad de cada campo:

* **Carga de archivos CSV:** Detección automática de codificación (`UTF-8`, `UTF-8-BOM`, `UTF-16/32`, `Windows-1252` y `Latin-1`) junto con una sonda de delimitadores basada en `csv.reader` real que prioriza consistencia modal y penaliza comas decimales LATAM (evitando que `;` pierda frente a `,` en archivos numéricos con decimales).
* **Carga de libros Excel (`.xlsx`):** Lectura optimizada multi-hoja protegida con `defusedxml` (prevención de *XML bombs*), corrección automática de dimensiones erróneas (`reset_dimensions`), corte automático tras 500 filas vacías consecutivas y selector desplegable de pestañas.
* **Conector Google Sheets:** Importación directa mediante enlace público (descarga en *chunks* con tope de 30 MB) o autenticación en memoria mediante credenciales JSON de *Service Account*.
* **Vista Cruda y ajuste de fila de encabezado:** La herramienta **Ver Crudo (Primeras 15 filas)** muestra los índices exactos del archivo sin procesar para fijar la fila de encabezados reales cuando existen títulos ERP desplazados arriba.
* **Motor de Recomendaciones Contextuales (`Recomendaciones (N)`):** Botón en la barra superior que analiza la tabla activa y sugiere acciones concretas ejecutables en 1 clic (ajustar fila de encabezado, eliminar columnas 100% vacías, depurar duplicados, convertir montos, validar RUTs, homologar falsos nulos o unificar fechas).

#### Matriz de alertas del panel Inspector Rayos X

| Código de Alerta | Diagnóstico Técnico | Acción Recomendada |
| :--- | :--- | :--- |
| `EMPTY_COLUMN` | El 100% de las celdas de la columna están vacías (habitual en separadores exportados desde ERP). | Eliminar la columna directamente con el botón **Eliminar Columna** (`drop_column`). |
| `UNNAMED_COLUMN` | El encabezado original venía en blanco y fue nombrado automáticamente (`col_N`). | Revisar en Vista Cruda si la fila de encabezado seleccionada es la correcta o eliminar si es separadora. |
| `CONSTANT_COLUMN` | Todos los registros contienen exactamente el mismo valor (varianza cero). | Evaluar si corresponde a un atributo fijo de sistema antes de incluirlo en reportes o modelos. |
| `HIGH_NULLS` | Entre el 20% y el 99% de los registros son nulos o están vacíos. | Homologar falsos nulos y aplicar una estrategia de imputación controlada si corresponde. |
| `MIXED_TYPES` | La columna es mayoritariamente numérica o fecha, pero contiene texto mezclado. | Ejecutar conversión de tipo y corregir manualmente los registros marcados en rojo. |
| `VALIDATION_ERRORS` | Existen celdas que incumplen una regla RegEx, un dígito verificador o una regla de anomalía. | Activar el filtro *"Con problemas / nulos"* y sanear los registros señalados. |

### 3.2 Módulo 2: Limpieza Estructural y Sanitización de Texto
Disponible al seleccionar cualquier columna en la pestaña **Limpieza (Mód. 2)**. Todas las operaciones de texto verifican que la columna sea de tipo `String` para evitar regresiones silenciosas de columnas numéricas a texto:

* **Trim y colapso de espacios:** Elimina espacios en los extremos y reduce múltiples espacios internos consecutivos a uno solo.
* **Eliminación completa de caracteres ocultos:** Remueve saltos de línea, tabulaciones, *zero-width spaces*, BOM interno, *soft hyphens* y controles C0/C1 invisibles.
* **Estandarización de capitalización:** Transforma textos a `MAYÚSCULAS`, `minúsculas` o `Title Case` inteligente (respetando apóstrofes, ordinales como `1ra`/`2do` y conectores en español como `de`, `del`, `la`, `y`).
* **Remoción de tildes y diacríticos:** Normaliza mediante `NFD` + filtro de marcas combinatorias + `NFC` (preservando símbolos como `m²` y `Nº`, con opción para conservar la letra `ñ`).
* **Parseo monetario y numérico dual (Float / Int):** Depura símbolos de divisa (`$`, `CLP`, `USD`, `€`, `UF`) y reconoce el estándar latinoamericano (`$ 1.250.500,00`) e internacional (`USD 45.20`). Rechaza con alerta en rojo valores ambiguos de doble signo como `(-1.250)`, porcentajes (`15%`), guiones bajos (`1_000`) y valores no finitos (`inf`/`NaN`), preservando sin pérdida cualquier texto no numérico.

### 3.3 Módulo 3: Estandarización de Tipos y Validación de Reglas
Disponible en la pestaña **Tipos/Valid. (Mód. 3)**:

* **Unificador de fechas al estándar ISO (`YYYY-MM-DD`):** Interpreta fechas mixtas y seriales numéricos de Excel restringidos a un rango plausible (`18000–60000` con guarda por columna para no convertir años o IDs en fechas), rechaza de forma determinista fechas parciales incompletas (evitando dependencia del día de ejecución) y ofrece selector entre convención `DD/MM` y `MM/DD`.
* **Fuzzy Grouping (Estandarización categórica):** Agrupa variantes tipográficas mediante `token_sort_ratio` con tope de cardinalidad (máximo 2.000 valores únicos) y guardas estrictas que impiden fusionar identificadores numéricos o de sufijo distinto (por ejemplo, `"Sucursal 1"` vs. `"Sucursal 2"` o `"Zona A"` vs. `"Zona B"`).
* **Validadores de dominio y RegEx personalizado:** Evalúa sin modificar el dato original y marca en rojo las filas inválidas bajo reglas predefinidas (`Email`, `RUT Chileno Módulo 11 ASCII`, `Teléfono`, `Código Postal`) o mediante un patrón RegEx personalizado ejecutado en el motor Rust de tiempo lineal de Polars (con opción `fullmatch`).

### 3.4 Módulo 4: Integridad Referencial, Nulos, Columnas y Detección de Anomalías
* **Gestión de registros duplicados (Botón Duplicados):** Audita y depura duplicados exactos o por clave compuesta conservando el primer registro, el último registro o el registro más completo. Preserva siempre intactas las filas con valores nulos en la clave de búsqueda para evitar colapsar registros legítimos sin identificador.
* **Eliminar Columna (`drop_column`):** Botón dedicado en la cabecera del inspector de columna para descartar columnas vacías o irrelevantes, completamente sincronizado con *Undo/Redo*, recetas JSON y scripts Python generados.
* **Homologación de falsos nulos (Pestaña Integridad):** Convierte cadenas engañosas (`N/A`, `null`, `-`, `Sin información`, `S/I`, `#N/A` y tokens personalizados) en valores `NULL` reales.
* **Imputación controlada:** Rellena valores `NULL` mediante valor fijo, media, mediana, moda o *Forward-Fill* utilizando el mismo parser numérico unificado del sistema.
* **Detección de anomalías y valores atípicos:** Marca en rojo sin eliminar datos los registros que superan el rango intercuartílico (`IQR 1.5x` con interpolación lineal), valores negativos, fechas futuras o valores fuera de un rango mínimo/máximo definido por negocio.

### 3.5 Módulo 5: Validación Visual (HITL), Filtros, Historial, Automatización y Exportación Segura
* **Grilla virtualizada con código semántico:** Renderiza tablas de alta densidad con rojo para errores/anomalías, verde para celdas saneadas y ámbar para valores `NULL`.
* **Filtro segmentado de 3 estados:** Permite alternar en tiempo real entre **Todas**, **Con problemas / nulos** y **Solo sanas / sin nulos** con contadores dinámicos.
* **Previsualización Diff (*Dry-Run*):** Accesible mediante el botón compacto de comparación junto a cada operación y dentro del modal de duplicados.
* **Edición manual puntual con revalidación:** Al hacer doble clic en cualquier celda, el analista puede corregir el valor directamente (`Enter` guarda, `Escape` cancela). Si la columna tiene una regla de validación activa, el sistema reevalúa automáticamente el nuevo valor antes de cambiar su estado a verde.
* **Historial no destructivo:** Soporta **Deshacer** (`Ctrl+Z`), **Rehacer** (`Ctrl+Y`) hasta 25 pasos y **Restaurar Original**, restableciendo datos, estados visuales, columnas sin nombre y reglas activas.
* **Recetas JSON y generación de código Python (`.py`):** Exporta el flujo en formato `.json` (con modo estricto opcional y exclusión automática de ediciones manuales no portables) o descarga un archivo `pipeline_limpieza.py` autónomo e inmune a inyección listo para ejecutarse por consola.
* **Exportación segura multi-formato y Google Sheets:** Descarga la tabla completa o **Solo Filas Sanas (Sin Nulos)** en `.csv` (UTF-8 con BOM y escape de fórmulas que preserva números negativos válidos), `.xlsx` (limpieza de controles XML ilegales, manejo de `NaN`/`inf` y tipo texto forzado para celdas que inician con `=`), `.parquet`, escritura no destructiva en Google Sheets (`value_input_option="RAW"`, redimensionado y actualización previa antes de limpiar excedentes) y el informe `cleaning_audit.md`.

---

## 4. Flujo de Trabajo Operativo Recomendado

1. **Verificar estructura de entrada:** Cargar el archivo local (`CSV`/`XLSX`) o Google Sheet, revisar *Ver Crudo* si existen filas institucionales superiores y fijar la fila de encabezado correcta (o aplicar la sugerencia desde **Recomendaciones**).
2. **Revisar el diagnóstico Rayos X y Recomendaciones:** Eliminar columnas vacías detectadas (`drop_column`), identificar tipos mixtos y revisar alertas críticas antes de transformar.
3. **Ejecutar limpieza estructural y tipado:** Aplicar sanitización de espacios/caracteres ocultos, homologar falsos nulos, unificar fechas a ISO y convertir campos monetarios/numéricos revisando la *Vista Previa Diff* cuando corresponda.
4. **Auditar duplicados y reglas de negocio:** Depurar duplicados por clave compuesta (sin perder filas con clave nula) y ejecutar validadores (RUT Módulo 11, Email, RegEx) más detección de anomalías (IQR lineal o rangos).
5. **Resolver excepciones *Human-in-the-Loop*:** Cambiar el filtro de la grilla a *"Con problemas / nulos"* y corregir manualmente los casos puntuales en rojo mediante doble clic (verificando la revalidación inmediata).
6. **Exportar entregables y evidencia:** Descargar el dataset completo o **Solo Filas Sanas** en el formato requerido, guardar la Receta `.json` o el script `pipeline_limpieza.py` para cierres futuros y archivar `cleaning_audit.md`.

---

## 5. Matriz Resumen de Capacidades y Entregables

| Módulo | Alcance Funcional (v1.0) | Resultado / Entregable |
| :--- | :--- | :--- |
| **1. Ingesta, Recomendaciones y Rayos X** | CSV (UTF-8/16/32, CP1252, delimitador LATAM), XLSX protegido con `defusedxml`, Google Sheets, Vista Cruda, `__row_id` estable y Recomendaciones en 1 clic. | Tabla alineada en memoria + Health Score + matriz de alertas y acciones sugeridas. |
| **2. Limpieza Estructural** | Trim, colapso de espacios, controles Unicode completos, Title Case inteligente, diacríticos `NFD`/`NFC` y parser monetario único LATAM/US. | Texto normalizado y columnas numéricas limpias sin pérdida ni regresión de tipos. |
| **3. Tipos y Validación** | Fechas mixtas y seriales Excel acotados a ISO, rechazo de fechas parciales, Fuzzy Grouping con guardas y RegEx en motor Rust (sin ReDoS) + RUT Mód. 11. | Fechas deterministas, categorías estandarizadas y registros inválidos aislados en rojo. |
| **4. Integridad y Anomalías** | Deduplicación preservando claves nulas, Eliminar Columna, falsos nulos, imputación unificada y outliers (IQR lineal, negativos, fechas futuras). | Dataset íntegro sin duplicados ni columnas basura, con anomalías señaladas. |
| **5. HITL, Sesiones y Exportación Segura** | Filtro de 3 estados, Diff *dry-run*, edición con revalidación, Undo/Redo, sesiones Parquet+JSON, Recetas JSON, Codegen seguro y escape de fórmulas. | CSV, XLSX, Parquet, Solo Filas Sanas, Google Sheets (RAW), `pipeline_limpieza.py` y `cleaning_audit.md`. |

