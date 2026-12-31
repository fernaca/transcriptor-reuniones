"""Interfaz web local para transcribir reuniones. Abre http://127.0.0.1:8765"""
import http.client
import os
import queue
import re
import socket
import sys
import tempfile
import threading
import time
import traceback
import uuid
import webbrowser
from pathlib import Path
from typing import Literal

import av
import uvicorn
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse

import transcribir_reunion as tr

PUERTO = 8765
AQUI = Path(__file__).resolve().parent
SALIDA = AQUI / "transcripciones"
PREFIJO_TMP, SUFIJO_TMP = "transcriptor-", ".tmp"

app = FastAPI(title="Transcriptor de reuniones", docs_url=None, redoc_url=None)
trabajos: dict[str, dict] = {}
cola: "queue.Queue[str]" = queue.Queue()


class Cancelado(Exception):
    pass


def borrar_temporal(ruta: Path):
    """Borra una copia temporal. Si falla, avisa y sigue: se reintenta al próximo arranque."""
    try:
        ruta.unlink(missing_ok=True)
    except OSError as e:
        print(f"AVISO: no pude borrar el temporal {ruta}: {e}")


def limpiar_temporales():
    """Borra las copias que quedaron si el programa se cerró con trabajos pendientes."""
    for ruta in Path(tempfile.gettempdir()).glob(f"{PREFIJO_TMP}*{SUFIJO_TMP}"):
        borrar_temporal(ruta)


def ya_hay_servidor() -> bool:
    try:
        with socket.create_connection(("127.0.0.1", PUERTO), timeout=1):
            return True
    except OSError:
        return False


def es_transcriptor() -> bool:
    """Indica si lo que responde en el puerto es este mismo programa."""
    conexion = http.client.HTTPConnection("127.0.0.1", PUERTO, timeout=2)
    try:
        conexion.request("GET", "/")
        return b"<title>Transcriptor de reuniones</title>" in conexion.getresponse().read(65536)
    except (OSError, http.client.HTTPException):
        return False
    finally:
        conexion.close()


@app.middleware("http")
async def solo_local(request: Request, call_next):
    # Evita que otra pagina abierta en el navegador use este servidor.
    host_ok = request.headers.get("host") in (f"127.0.0.1:{PUERTO}", f"localhost:{PUERTO}")
    post_ok = request.method != "POST" or request.headers.get("x-transcriptor") == "1"
    if not (host_ok and post_ok):
        return JSONResponse({"detail": "Acceso no permitido."}, status_code=403)
    return await call_next(request)


def trabajar():
    nombre_cargado, modelo = None, None
    while True:
        t = trabajos[cola.get()]
        try:
            if t["cancelar"]:
                raise Cancelado
            if nombre_cargado != t["modelo"]:
                t["estado"] = "cargando"
                modelo, nombre_cargado = None, None  # libera la RAM del anterior
                modelo = tr.cargar_modelo(t["modelo"])
                nombre_cargado = t["modelo"]
            t["estado"], t["inicio"] = "procesando", time.time()

            def revisar(t=t):
                if t["cancelar"]:
                    raise Cancelado

            def avance(fraccion, frase, t=t):
                revisar()
                t["avance"], t["frase"] = fraccion, frase

            revisar()  # pudo cancelarse mientras cargaba el modelo
            texto = tr.procesar(
                t["ruta"], modelo, t["idioma"], t["terminos"], avance, t["avisos"].append, revisar
            )
            revisar()
            if not texto:
                raise ValueError("No se detectó voz en el archivo.")
            SALIDA.mkdir(exist_ok=True)
            t["destino"] = tr.guardar(texto, SALIDA / f"{t['base']}.txt")
            t["texto"], t["duracion"] = texto, time.time() - t["inicio"]
            t["avance"], t["estado"] = 1, "listo"
        except Cancelado:
            t["estado"] = "cancelado"
        except av.error.FFmpegError:
            t["error"], t["estado"] = "No pude leer el archivo. ¿Es un audio o video válido?", "error"
        except Exception as e:
            traceback.print_exc()
            t["error"], t["estado"] = f"{type(e).__name__}: {e}" if not isinstance(e, ValueError) else str(e), "error"
        finally:
            borrar_temporal(t["ruta"])  # solo la copia temporal


@app.get("/")
def inicio():
    return FileResponse(AQUI / "index.html")


@app.post("/api/trabajos", status_code=201)
async def crear(
    request: Request,
    idioma: Literal["es", "en", "auto"],
    modelo: Literal["large-v3-turbo", "small"],
    nombre: str = "reunion",
    terminos: str = Query("", max_length=500),
):
    base = re.sub(r"[^\w .()-]", "_", Path(nombre).stem).strip(" .")[:100] or "reunion"
    fd, tmp = tempfile.mkstemp(prefix=PREFIJO_TMP, suffix=SUFIJO_TMP)
    ruta, total = Path(tmp), 0
    try:
        # El cuerpo es el archivo crudo: se escribe por bloques, sin cargarlo en RAM.
        with os.fdopen(fd, "wb") as f:
            async for bloque in request.stream():
                f.write(bloque)
                total += len(bloque)
        if total == 0:
            raise HTTPException(400, "El archivo está vacío.")
        try:
            propios = tr.leer_terminos(idioma)
        except (OSError, ValueError) as e:
            raise HTTPException(400, str(e)) from e
    except BaseException:
        borrar_temporal(ruta)
        raise
    vocabulario = ", ".join(x for x in (propios, terminos.strip()) if x)
    tid = uuid.uuid4().hex
    trabajos[tid] = dict(
        estado="en_cola", ruta=ruta, base=base, nombre=nombre, idioma=idioma, modelo=modelo,
        terminos=vocabulario, avance=0, frase="", avisos=[], error=None, texto=None,
        inicio=None, duracion=None, destino=None, cancelar=False,
    )
    cola.put(tid)
    return {"id": tid}


def buscar(tid: str) -> dict:
    if tid not in trabajos:
        raise HTTPException(404, "No existe esa transcripción.")
    return trabajos[tid]


@app.get("/api/trabajos/{tid}")
def ver(tid: str):
    t = buscar(tid)
    datos = {k: t[k] for k in ("estado", "nombre", "avance", "frase", "avisos", "error", "texto", "duracion")}
    if t["cancelar"] and t["estado"] in ("en_cola", "cargando", "procesando"):
        # La interfaz se libera ya; el trabajo corta en su próximo control.
        datos["estado"] = "cancelado"
    datos["archivo"] = t["destino"].name if t["destino"] else None
    if t["estado"] == "procesando" and t["avance"] > 0.02:
        datos["resta"] = (time.time() - t["inicio"]) * (1 - t["avance"]) / t["avance"]
    return datos


@app.post("/api/trabajos/{tid}/cancelar", status_code=204)
def cancelar(tid: str):
    buscar(tid)["cancelar"] = True


@app.get("/api/trabajos/{tid}/descargar")
def descargar(tid: str):
    destino = buscar(tid)["destino"]
    if not destino or not destino.exists():
        raise HTTPException(404, "El archivo ya no está.")
    return FileResponse(destino, media_type="text/plain; charset=utf-8", filename=destino.name)


if __name__ == "__main__":
    # Con otra instancia abierta se sale sin limpiar: sus temporales pueden estar en uso.
    if ya_hay_servidor():
        if not es_transcriptor():
            print(f"El puerto {PUERTO} está ocupado por otro programa. Cerralo y volvé a intentar.")
            sys.exit(1)
        print(f"El transcriptor ya está abierto en otra ventana: http://127.0.0.1:{PUERTO}")
        if not os.environ.get("SIN_NAVEGADOR"):
            webbrowser.open(f"http://127.0.0.1:{PUERTO}")
        sys.exit(0)
    limpiar_temporales()
    threading.Thread(target=trabajar, daemon=True).start()
    if not os.environ.get("SIN_NAVEGADOR"):
        threading.Timer(1.5, webbrowser.open, [f"http://127.0.0.1:{PUERTO}"]).start()
    print(f"Transcriptor en http://127.0.0.1:{PUERTO}  (cerrá esta ventana para apagarlo)")
    uvicorn.run(app, host="127.0.0.1", port=PUERTO, log_level="warning")
