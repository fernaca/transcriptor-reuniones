# Transcriptor de reuniones

App local que transcribe grabaciones de OBS con faster-whisper en CPU. La pista 1 es el audio del sistema ("Otros") y la 2 el micrófono ("Yo"). El uso y la configuración de OBS están en `README.md`.

## Comandos

En Windows, desde la raíz del proyecto:

```bash
.venv\Scripts\python -m unittest                                # tests, sin descargar modelos
.venv\Scripts\python -m unittest test_transcriptor.PruebasCola  # una sola clase
.venv\Scripts\python app.py                                     # interfaz web
.venv\Scripts\python transcribir_reunion.py reunion.mkv         # consola
```

- `iniciar.bat` crea el `.venv`, pero reinstala dependencias solo si falta alguna. Si cambiás `requirements.txt`, corré `pip install -r requirements.txt` en el `.venv`.
- `SIN_NAVEGADOR=1` evita que `app.py` abra el navegador.
- Si el puerto 8765 está ocupado por el transcriptor, `app.py` avisa y sale. Puede ser la ventana del usuario con una transcripción en curso: no cierres ese proceso sin preguntar.

## Arquitectura

- `transcribir_reunion.py`: lógica de audio y texto, más la consola. No depende de `app.py`.
- `app.py`: FastAPI y un único hilo (`trabajar`) que procesa la cola de a un trabajo. El estado vive en memoria, en `trabajos`; al reiniciar solo quedan los `.txt` de `transcripciones/`.
- `index.html`: toda la interfaz, sin dependencias ni compilación. Consulta el estado del trabajo cada segundo.

## Reglas que hay que mantener

- **Todo es local.** El audio no sale de la máquina y el servidor escucha solo en `127.0.0.1`. No agregar servicios externos, CDN ni telemetría.
- **Middleware `solo_local`:** valida el `Host` y exige el header `X-Transcriptor: 1` en los POST. Si agregás otro método que modifique datos, extendé el control.
- **El hilo de trabajo no puede morir:** si se corta, la cola queda trabada sin aviso. Borrá temporales con `borrar_temporal`, que no lanza `OSError`.
- **Temporales:** son copias de reuniones privadas. Crealos con `PREFIJO_TMP` y `SUFIJO_TMP`, para que `limpiar_temporales` los encuentre al arrancar.
- **Cancelación:** en `procesar`, los tramos largos llaman a `revisar()`, que lanza `Cancelado`. La carga del modelo no se puede interrumpir.
- **`<title>` de `index.html`:** `es_transcriptor` lo usa para reconocer otra instancia. Si lo cambiás, actualizá los dos.
- **`guardar` nunca pisa** una transcripción anterior, y la grabación original no se modifica.

## Repo público

- No subir grabaciones, transcripciones ni `terminos.txt`: están en `.gitignore`. Para ejemplos, usar `terminos.ejemplo.txt`.
- Las capturas de `docs/` y los datos de ejemplo no deben mostrar información real.
- Los commits se firman con el mail `noreply` de GitHub, configurado en este repo.

## Dependencias

- Tienen mínimo y tope en versiones probadas. Al subirlas, corré los tests y una transcripción real: los tests usan un modelo simulado.
- El mínimo es Python 3.11, por FastAPI y uvicorn. Si cambia, actualizá el README en español y en el resumen en inglés.

## Estilo

- Nombres, comentarios, mensajes y commits en español; los textos de la interfaz, con voseo.
- Los errores que ve el usuario dicen qué pasó y qué hacer, sin detalles internos.
