# ALPR Perú — Módulo Independiente de Reconocimiento de Placas

Módulo autónomo de **Reconocimiento Automático de Placas (ALPR/ANPR)** diseñado para pruebas rápidas con imágenes y videos, y listo para integrarse vía **API REST** en un sistema completo de estacionamiento.

## Características

- **100% local y gratuito (CPU / ONNX Runtime):** Usa `fast-alpr` con detector `yolo-v9-s-608-license-plate-end2end` y OCR global `cct-s-v2-global-model`.
- **Validación y corrección normativa Perú (MTC / SUNARP):**
  - Autos, camionetas, buses y camiones (`XXX-123` / `A1B-234`).
  - Motos y trimotos placa azul (`A1-0000`, `A1-6000`).
  - Motocicletas nuevo formato D.S. 021-2024-MTC (`ABC-1234`).
  - Motos y mototaxis clásicas (`1234-5A`, `1234-AB`).
  - Placas especiales MTC (`EGA`, `EPA`, `EUA`, `ECD`, `ERM`, `EEX`, `EZA`) con recuperación auditable de la `E` pequeña lateral en baja resolución.
  - Limpieza automática del encabezado `PERU` y corrección posicional de confusiones OCR (`O↔0`, `I↔1`, `B↔8`, `S↔5`, `Z↔2`).
  - Identificación de **Zona Registral SUNARP** (Lima y Callao, Arequipa, Trujillo, Cusco, etc.).
- **Interfaz Web Interactiva:**
  - **Imagen individual:** arrastrar y soltar, seleccionar archivo o pegar captura (`Ctrl+V`), comparador Anotada/Original, recorte de placa, barra de confianza y copia rápida.
  - **Lote de imágenes:** evalúa varias fotos a la vez y exporta resultados a **CSV** o **JSON**.
  - **Video (Multi-Frame):** muestreo configurable y votación ponderada por confianza + nitidez para estabilizar lecturas en movimiento.
  - **Historial de sesión** y documentación automática **Swagger UI** en `/docs`.

## Estructura del Proyecto

```text
Estacionamiento/
├── app/
│   ├── alpr/
│   │   ├── engine.py           # Motor ONNX (fast-alpr), anotación y recortes
│   │   ├── peru_validator.py   # Reglas MTC/SUNARP y corrección posicional OCR
│   │   └── video_processor.py  # Fusión multi-frame ponderada para videos
│   ├── config.py               # Configuración de modelos y límites
│   ├── main.py                 # API REST FastAPI + UI estática
│   └── schemas.py              # Esquemas Pydantic
├── static/                     # Interfaz web (HTML/CSS/JS)
├── tests/                      # Pruebas unitarias y de integración
├── requirements.txt
└── run.py
```

## Cómo Ejecutar

Desde PowerShell en la carpeta del proyecto:

```powershell
.\.venv\Scripts\python.exe run.py
```

Luego abre en tu navegador:
- **Interfaz Web:** `http://127.0.0.1:8000`
- **Documentación API (Swagger):** `http://127.0.0.1:8000/docs`

> **Nota:** La primera vez que analices una imagen, `fast-alpr` descargará automáticamente los modelos ONNX a la caché local del sistema (~25–40 MB). A partir de la segunda lectura todo funciona 100% sin internet.

## Endpoints Principales para Integración

| Método | Ruta | Descripción |
| :--- | :--- | :--- |
| `GET` | `/api/health` | Estado del motor y modelos cargados |
| `GET` | `/api/validate?plate=A1B085` | Valida/corrige un texto contra normativa Perú |
| `POST` | `/api/recognize/image` | Reconoce placas en una imagen (`multipart/form-data`) |
| `POST` | `/api/recognize/batch` | Reconoce placas en múltiples imágenes |
| `POST` | `/api/recognize/video` | Procesa un video con votación multi-frame |
| `GET` | `/api/history` | Lista el historial de la sesión |

## Variables de Entorno Opcionales

Puedes cambiar los modelos ONNX sin tocar el código:

```powershell
$env:ALPR_DETECTOR_MODEL = "yolo-v9-s-608-license-plate-end2end"  # Mayor precisión para placas lejanas
$env:ALPR_OCR_MODEL = "cct-s-v2-global-model"                     # O "cct-xs-v2-global-model" para máxima velocidad
.\.venv\Scripts\python.exe run.py
```

## Ejecutar Pruebas

```powershell
.\.venv\Scripts\python.exe -m pytest -v
```
