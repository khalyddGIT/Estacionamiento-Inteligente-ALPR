# ALPR Perú — Estacionamiento Inteligente

Módulo independiente de **Reconocimiento Automático de Placas (ALPR/ANPR)** para Perú. Funciona **100% local sobre CPU** (ONNX Runtime), expone una **API REST** con FastAPI y una interfaz web moderna para probar con imágenes y videos. Pensado para integrarse en un sistema de estacionamiento.

## Características

- **Local y gratuito:** `fast-alpr` con detector `yolo-v9-s-608-license-plate-end2end` y OCR `cct-s-v2-global-model`. Sin servicios en la nube.
- **Validación MTC / SUNARP:** autos, camionetas, buses y camiones (`XXX-123`); motos y trimotos (`A1-0000`, `ABC-1234`, `1234-5A`); placas especiales (`EGA`, `EPA`, `EUA`, `ECD`, `ERM`, `EEX`, `EZA`).
- **Corrección OCR:** limpia el encabezado `PERU`, corrige confusiones posicionales (`O↔0`, `I↔1`, `B↔8`, `S↔5`, `Z↔2`) e identifica la Zona Registral SUNARP.
- **Relectura verificadora:** si el OCR primario duda de algún carácter (p. ej. un dígito parcialmente tapado por un dedo o bolígrafo), un segundo OCR ligero (`cct-xs-v2-global-model`) relee el recorte con padding del 20 % y solo corrige posiciones dudosas con alta confianza y placa válida.
- **Interfaz web (React + TypeScript + Vite + Tailwind + shadcn/ui):** imagen individual (arrastrar y soltar, `Ctrl+V`, zoom, vista anotada/original), lote con exportación CSV/JSON, video multi-frame con votación ponderada e historial de sesión.

## Estructura

```text
Estacionamiento/
├── app/                        # Backend FastAPI
│   ├── alpr/
│   │   ├── engine.py           # Motor ONNX, anotación y recortes
│   │   ├── peru_validator.py   # Reglas MTC/SUNARP y corrección OCR
│   │   ├── plate_analysis.py   # Análisis de placas
│   │   └── video_processor.py  # Fusión multi-frame para videos
│   ├── config.py               # Configuración y límites
│   ├── main.py                 # API REST + sirve el frontend compilado
│   └── schemas.py              # Esquemas Pydantic
├── frontend/                   # Frontend React + TypeScript + Vite
│   ├── src/
│   │   ├── api/                # Cliente HTTP y tipos
│   │   ├── components/         # Vistas (single, batch, video, history) y UI
│   │   ├── hooks/
│   │   ├── lib/
│   │   ├── App.tsx
│   │   └── main.tsx
│   ├── dist/                   # Build de producción servido por FastAPI
│   ├── index.html
│   ├── package.json
│   └── vite.config.ts          # Proxy /api → 127.0.0.1:8000 en desarrollo
├── scripts/                    # Utilidades (generador de muestras)
├── tests/                      # Pruebas unitarias e integración
├── requirements.txt
└── run.py
```

## Inicio rápido

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python run.py
```

- **Interfaz web:** http://127.0.0.1:8000
- **Documentación API (Swagger):** http://127.0.0.1:8000/docs

> La primera lectura descarga los modelos ONNX (~30–45 MB, incluido el OCR verificador de desempate). Después todo funciona sin internet.

### Desarrollo del frontend

El build ya incluido en `frontend/dist` se sirve automáticamente. Para desarrollar con recarga en caliente:

```powershell
cd frontend
npm install
npm run dev      # http://localhost:5173 (proxy /api → 127.0.0.1:8000)
npm run build    # regenera frontend/dist para producción
```

## Endpoints

| Método | Ruta | Descripción |
| :--- | :--- | :--- |
| `GET` | `/api/health` | Estado del motor y modelos |
| `GET` | `/api/validate?plate=A1B085` | Valida/corrige una placa |
| `POST` | `/api/recognize/image` | Reconoce placas en una imagen |
| `POST` | `/api/recognize/batch` | Reconoce placas en lote (máx. 50) |
| `POST` | `/api/recognize/video` | Reconoce placas en video (multi-frame) |
| `GET` / `DELETE` | `/api/history` | Lista o limpia el historial |

## Configuración opcional

```powershell
$env:ALPR_DETECTOR_MODEL = "yolo-v9-s-608-license-plate-end2end"  # Más precisión
$env:ALPR_OCR_MODEL = "cct-s-v2-global-model"                     # O "cct-xs-v2-global-model" (más rápido)
$env:ALPR_OCR_VERIFIER_MODEL = "cct-xs-v2-global-model"           # OCR de desempate (vacío para desactivar)
python run.py
```

## Pruebas

```powershell
python -m pytest -v
cd frontend; npm run build
```
