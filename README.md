# SimiAccess

Sube un documento en español y recibe una explicación en quechua chanka (ayacuchano), lista para leer, escuchar y descargar en WAV. SimiAccess fue preparado como prototipo para SlayHacks.

## Arquitectura

```text
web/                 Interfaz React + TypeScript, compilada por Vite para Vercel
  src/api.ts         Cliente HTTP y tipos de intercambio
  public/            Documento ficticio para usar en la demo
backend/             Servicio FastAPI, desplegable en Railway
  simiaccess/        API, contratos, extracción, LLM, traducción y voz
  tests/             Pruebas del flujo, formatos y normalización
experimentos/        Comparativas locales y prototipos de modelos
docs/                Guion de la demo
```

La web envía el archivo directamente a Railway. La API extrae bloques de texto y los devuelve para revisión. Con consentimiento, envía los fragmentos revisados al proveedor de IA. El modelo indica qué fragmento respalda cada sección y la API adjunta la cita literal. La traducción y la voz se generan en el backend. El navegador conserva los resultados en la sesión y puede reintentar una etapa por separado.

| Ruta | Entrada | Respuesta |
| --- | --- | --- |
| `POST /api/extraer` | Bytes del archivo con su tipo MIME | Bloques y avisos |
| `POST /api/explicar` | Bloques revisados y consentimiento | Secciones en español y citas |
| `POST /api/traducir` | Secciones en español | Secciones en quechua ayacuchano |
| `POST /api/audio` | Secciones en quechua | `audio/wav` |
| `GET /health` | | Estado de la API y proveedor configurado |

Los límites son 10 MiB por archivo, 10 páginas por PDF, 16 megapíxeles por imagen y 20 000 caracteres de texto. Se aceptan PDF, JPG, PNG, DOCX y TXT en UTF-8. En DOCX se leen párrafos y tablas, y en PDF se aplica OCR a páginas sin texto extraíble. El original y el audio no se guardan en el servidor.

## Desarrollo local

Requisitos: CPython 3.12, Node.js 22.12 o posterior de la rama 22, y Tesseract con los datos `spa` para OCR. Si Tesseract no está en el PATH, indica su ruta en `SIMIACCESS_TESSERACT`.

Desde la raíz, en PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --index-url https://download.pytorch.org/whl/cpu 'torch>=2.6,<3'
.\.venv\Scripts\python.exe -m pip install -r backend/requirements-test.txt -r backend/requirements-modelos.txt
Copy-Item backend/.env.example backend/.env
```

Configura `SIMIACCESS_LLM_API_KEY` en `backend/.env`. El proveedor por defecto es Groq con `openai/gpt-oss-20b`. En otra configuración, el endpoint de Chat Completions debe soportar el esquema JSON estricto.

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.simiaccess.api:app --env-file backend/.env --host 127.0.0.1 --port 8765 --no-access-log
```

En otra terminal:

```powershell
cd web
npm ci
npm run dev
```

Abre la URL de Vite. La primera traducción y la primera síntesis descargan los pesos. En despliegue, el contenedor hace ese trabajo durante el arranque.

## Despliegue

1. Crea un servicio Railway desde este repositorio. Define **Root Directory** como `/backend` y **Config File Path** como `/backend/railway.toml`. El Dockerfile instala Tesseract en español y PyTorch para CPU. La aplicación usa el `PORT` que proporciona Railway. [Monorepos en Railway](https://docs.railway.com/deployments/monorepo)
2. Configura la clave y el proveedor en las variables de Railway y genera el dominio HTTPS. Define un presupuesto de uso en el proveedor. El límite de llamadas al LLM de la API se configura con `SIMIACCESS_MAX_LLM_PER_HOUR`. El caché de modelos usa `HF_HOME` y contiene únicamente pesos y archivos de configuración públicos. La precarga y el tamaño del caché dependen del modelo seleccionado.
3. Crea un proyecto Vercel con **Root Directory** `web` y define `VITE_API_URL` como la URL HTTPS de Railway. Añade la URL exacta de la web a `SIMIACCESS_WEB_ORIGIN` en Railway. Para permitir varios orígenes conocidos, sepáralos con espacios.
4. Confirma `GET /health` y completa una prueba con el ejemplo ficticio desde la URL pública. Comprueba que el servicio pueda sostener el consumo observado, y revisa los controles de retención del proveedor antes de aceptar texto de terceros. [Controles de datos de Groq](https://console.groq.com/docs/your-data)

## Modelos y pruebas

- Traducción base: `facebook/nllb-200-distilled-600M`, de `spa_Latn` a `quy_Latn`. Evalúa el candidato de la UNI y las configuraciones de dos y cuatro haces con `python -m experimentos.evaluar_modelos --help`. Los resultados del script incluyen tiempos y texto para una revisión ciega. Cambia `SIMIACCESS_TRANSLATION_MODEL` solo después de comprobar fidelidad y latencia.
- CPU con INT8: convierte el mismo modelo con `ct2-transformers-converter --model facebook/nllb-200-distilled-600M --output_dir modelos/nllb-int8 --quantization int8`. Configura `SIMIACCESS_TRANSLATION_BACKEND=ct2` y `SIMIACCESS_CT2_MODEL_DIR` con la ruta absoluta. El tokenizador debe corresponder al modelo convertido. [Guía de NLLB en CTranslate2](https://opennmt.net/CTranslate2/guides/transformers.html#nllb)
- Voz: `facebook/mms-tts-quy`, con ajuste `SIMIACCESS_TTS_RATE`. `SIMIACCESS_TTS_REPLACEMENTS` acepta un mapa JSON de pronunciaciones. Antes de presentar, escucha fechas, montos y siglas con una persona hablante de quechua chanka.
- NLLB y MMS-TTS usan CC BY-NC 4.0. Atribuye los modelos y verifica que sus condiciones correspondan al uso que planeas darles. Las explicaciones automáticas son borradores y los datos importantes deben cotejarse con el documento. [NLLB-200](https://huggingface.co/facebook/nllb-200-distilled-600M) · [MMS-TTS Ayacucho](https://huggingface.co/facebook/mms-tts-quy/blob/main/README.md)

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s backend/tests -v
cd web
npm run build
npm test
```

Las pruebas del backend sustituyen al proveedor y a los modelos. La prueba de OCR real se ejecuta si Tesseract está disponible. Las pruebas web usan Chrome instalado y respuestas simuladas de la API en tamaños de escritorio y móvil. Para la presentación, sigue el [guion de la demo](docs/demo.md).
