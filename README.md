# Transcriptor de reuniones

[English summary](#english-summary)

Transcribe reuniones de Teams, Meet, Zoom o cualquier otra app en tu propia computadora, sin servicios pagos y sin subir el audio a internet.

![Transcripción terminada en la interfaz web](docs/captura.png)

*Pantalla de resultado, con datos de ejemplo.*

Sirve para las calls que no tienen transcripción. Son dos partes independientes:

| Momento | Herramienta | Para qué |
|---|---|---|
| Durante la call | Subtítulos en vivo de Windows 11 | Leer lo que se dice en tiempo real |
| Después de la call | OBS + este transcriptor | Obtener un `.txt` con horarios y quién habló: "Yo" u "Otros" |

> **Antes de grabar, avisá y pedí el OK.** OBS no les muestra ninguna señal a los demás participantes. Según el país, la empresa o el contrato, grabar sin permiso puede estar prohibido.

## Instalación

Necesitás [Python](https://www.python.org/downloads/) 3.10 o posterior y, para grabar, [OBS Studio](https://obsproject.com/).

**Windows:** descargá el repo y hacé doble clic en `iniciar.bat`. La primera vez crea un entorno virtual e instala las dependencias.

**Linux y macOS:**

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python app.py
```

La interfaz queda en <http://127.0.0.1:8765>. La primera transcripción descarga el modelo de Whisper (unos 1,6 GB para `large-v3-turbo`); después funciona sin conexión.

## Durante la call: subtítulos en vivo de Windows

Windows 11 (22H2 o posterior) subtitula cualquier audio que suene en la computadora. El audio se procesa en el equipo.

1. Apretá **Win + Ctrl + L**. La primera vez descarga el paquete de idioma.
2. En el engranaje de la ventana, elegí el idioma que se habla en la reunión.
3. Entrá a la call. Por defecto subtitula lo que dicen los demás, no tu micrófono.

Si no aparece texto, revisá que tus auriculares sean la salida de audio predeterminada de Windows.

Estos subtítulos **no se guardan**. Para tener el texto después, grabá la call con OBS.

## Configurar OBS (una sola vez)

La idea es grabar solo audio, con tu voz y la de los demás en pistas separadas. Una hora ocupa unos 80 MB.

### 1. Perfil y escena

Andá a **Perfil → Duplicar** y poné el nombre "Solo audio", para no tocar tu configuración habitual. Después creá una escena vacía.

No agregues nada en **Fuentes**: la pantalla negra es lo esperado. El escritorio y el micrófono ya aparecen en el mezclador como "Global".

![Ventana principal de OBS con Fuentes vacío y dos entradas en el mezclador](docs/obs-principal.png)

### 2. Ajustes → Vídeo

Elegí la resolución de salida más baja de la lista y 10 FPS.

![Ajustes de vídeo: salida 640x360 y 10 FPS](docs/obs-video.png)

### 3. Ajustes → Salida → Grabación

Poné el modo de salida en **Avanzado** y completá:

| Opción | Valor |
|---|---|
| Formato de grabación | MKV |
| Codificador de vídeo | x264 |
| Pista de audio | **1 y 2** |
| Control de la frecuencia | CRF |
| CRF | 35 |
| Perfil de uso de CPU | ultrafast |

![Pestaña Grabación con MKV, x264, pistas 1 y 2, y CRF 35](docs/obs-grabacion.png)

No uses "Usar codificación de trasmisión" como codificador: suele aplicar un bitrate constante y el archivo puede llegar a 1 GB por hora, aun con la pantalla en negro.

### 4. Ajustes → Salida → Audio

Poné 96 en el bitrate de las pistas 1 y 2.

![Pestaña Audio con las pistas 1 y 2 en 96](docs/obs-audio.png)

### 5. Separar las pistas

En el **Mezclador de audio**, abrí **Propiedades de audio avanzadas** y revisá la columna Pistas:

- **Audio del escritorio:** en la **1** y no en la 2
- **Mic/Aux:** en la **2** y no en la 1

Las pistas 3 a 6 no influyen, porque no se graban.

![Propiedades de audio avanzadas: escritorio en la pista 1 y micrófono en la 2](docs/obs-pistas.png)

Este paso permite distinguir "Yo" de "Otros". Si las dos fuentes van a las dos pistas, cada frase sale duplicada.

## En cada call

1. Conectá los auriculares **antes** de empezar. Con parlantes, el micrófono capta también a los demás.
2. Abrí OBS, tocá **Iniciar grabación** y verificá que se muevan las dos barras del mezclador.
3. Al terminar, detené la grabación y abrí el transcriptor.
4. Subí el `.mkv`, elegí el idioma y descargá el `.txt`. También queda una copia en `transcripciones/`.

Si reproducís la grabación y no escuchás tu voz, es normal: los reproductores suelen usar solo la primera pista. En VLC se cambia en **Audio → Pista de audio**.

## Opciones

- **Idioma:** español, inglés o detección automática. Si lo sabés, elegilo: la detección usa el comienzo de cada pista y puede equivocarse.
- **Modelo:** `large-v3-turbo` es más preciso; `small` es más rápido.
- **Vocabulario:** copiá `terminos.ejemplo.txt` como `terminos.txt` y agregá nombres, siglas o jerga. Ayuda al modelo a reconocerlos, aunque no lo garantiza. Los términos marcados con `es:` o `en:` se usan solo en ese idioma; con detección automática se usan todos.

También funciona por línea de comandos:

```bash
python transcribir_reunion.py reunion.mkv --idioma en --modelo small
```

En ese caso el `.txt` queda junto a la grabación.

## Limitaciones

- "Otros" agrupa a todos los participantes remotos; no los distingue entre sí.
- Los archivos de una sola pista (un MP3, por ejemplo) se transcriben sin etiquetas.
- Usa un solo idioma por pista. Las reuniones que alternan idiomas en tramos largos salen peor.
- Corre en CPU. El tiempo depende del equipo y del modelo.
- La interfaz solo se puede abrir desde la misma computadora.

## Cómo funciona

- `app.py`: servidor local con FastAPI y una cola que procesa una grabación por vez.
- `transcribir_reunion.py`: lee las pistas, las transcribe con [faster-whisper](https://github.com/SYSTRAN/faster-whisper) y las une por horario.
- `index.html`: la interfaz, sin dependencias externas.
- `test_transcriptor.py`: pruebas que no descargan modelos. Se corren con `python -m unittest`.

El servidor borra su copia temporal al terminar y nunca modifica la grabación original. Si cerrás el programa a mitad de un trabajo, la copia se borra la próxima vez que lo abrís.

## English summary

Transcribe Teams, Meet, Zoom or any other meeting on your own computer. No paid services, and the audio is never uploaded.

1. Record the call with [OBS Studio](https://obsproject.com/), with desktop audio on track 1 and your microphone on track 2.
2. Open the local web page and drop the recording there.
3. Get a `.txt` with timestamps and speaker labels: "Yo" (me) and "Otros" (everyone else).

It runs [faster-whisper](https://github.com/SYSTRAN/faster-whisper) on the CPU and supports Spanish, English and automatic language detection. The interface and the full guide are in Spanish.

**Setup:** install Python 3.10 or later. On Windows, double-click `iniciar.bat`. On Linux or macOS:

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python app.py
```

Then open <http://127.0.0.1:8765>. The first run downloads the model (about 1.6 GB for `large-v3-turbo`).

> **Ask for consent before recording.** OBS doesn't notify the other participants, and recording without permission may be illegal or against your company's rules.

## Licencia

[MIT](LICENSE)
