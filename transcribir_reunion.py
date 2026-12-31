"""Transcribe localmente una grabacion de OBS con dos pistas de audio.

Pista 1 = audio del sistema (los demas). Pista 2 = microfono (yo).

Uso:
    python transcribir_reunion.py reunion.mkv
    python transcribir_reunion.py reunion.mkv --idioma en
    python transcribir_reunion.py reunion.mkv --idioma auto
    python transcribir_reunion.py reunion.mkv --modelo small
    python transcribir_reunion.py reunion.mkv --terminos "Kubernetes, sprint, Ana"
"""
import argparse
import os
import sys
import time
from pathlib import Path

import av
import numpy as np
from faster_whisper import WhisperModel

SAMPLE_RATE = 16000
ETIQUETAS = ["Otros", "Yo"]
ARCHIVO_TERMINOS = Path(__file__).resolve().parent / "terminos.txt"
# Hasta 8 hilos, sin pasar los que tiene el equipo (4 si no se puede saber).
HILOS = min(8, os.cpu_count() or 4)


def contar_pistas(ruta: Path) -> int:
    with av.open(str(ruta)) as contenedor:
        return len(contenedor.streams.audio)


def leer_pista(ruta: Path, indice: int, revisar=lambda: None) -> np.ndarray:
    """Decodifica una pista a mono, 16 kHz, float32. Llama a revisar() en cada bloque."""
    bloques = []
    with av.open(str(ruta)) as contenedor:
        resampler = av.AudioResampler(format="s16", layout="mono", rate=SAMPLE_RATE)
        for frame in contenedor.decode(audio=indice):
            revisar()
            frame.pts = None
            bloques.extend(f.to_ndarray().reshape(-1) for f in resampler.resample(frame))
        bloques.extend(f.to_ndarray().reshape(-1) for f in resampler.resample(None))
    if not bloques:
        return np.zeros(0, dtype=np.float32)
    return np.concatenate(bloques).astype(np.float32) / 32768.0


def hhmmss(segundos: float) -> str:
    s = int(segundos)
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"


def unir(segmentos):
    """Ordena por tiempo y agrupa segmentos seguidos de la misma pista."""
    turnos = []
    for inicio, etiqueta, texto in sorted(segmentos, key=lambda x: x[0]):
        if turnos and turnos[-1][1] == etiqueta and inicio - turnos[-1][0] < 60:
            turnos[-1][2] += " " + texto
        else:
            turnos.append([inicio, etiqueta, texto])
    return turnos


def leer_terminos(idioma: str) -> str:
    """Lee terminos.txt, si existe. Una linea "es: palabra" se usa solo con ese idioma o con "auto"."""
    if not ARCHIVO_TERMINOS.is_file():
        return ""
    try:
        contenido = ARCHIVO_TERMINOS.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as e:
        raise ValueError("terminos.txt no está en UTF-8. Guardalo de nuevo con esa codificación.") from e
    terminos = []
    for linea in contenido.splitlines():
        linea = linea.strip()
        if not linea or linea.startswith("#"):
            continue
        if linea[:3] in ("es:", "en:"):
            if idioma not in (linea[:2], "auto"):
                continue
            linea = linea[3:].strip()
        terminos.append(linea)
    return ", ".join(terminos)


def cargar_modelo(nombre: str, hilos: int = HILOS):
    return WhisperModel(nombre, device="cpu", compute_type="int8", cpu_threads=hilos)


def procesar(ruta: Path, modelo, idioma: str, terminos: str, avance, aviso, revisar=lambda: None) -> str:
    """Transcribe el archivo y devuelve el texto.

    avance(fraccion, frase) se llama con cada segmento; aviso(texto) informa novedades.
    revisar() se llama seguido y puede lanzar una excepcion para cortar el proceso.
    """
    pistas = min(contar_pistas(ruta), 2)
    if pistas == 0:
        raise ValueError("El archivo no tiene audio.")
    if pistas == 1:
        aviso("Hay una sola pista de audio: no se puede separar 'Yo' de 'Otros'.")
    segmentos = []
    for i in range(pistas):
        etiqueta = ETIQUETAS[i] if pistas > 1 else ""
        nombre = etiqueta or "Audio"
        audio = leer_pista(ruta, i, revisar)
        if audio.size == 0 or np.abs(audio).max() < 1e-3:
            aviso(f"La pista '{nombre}' está en silencio. Revisá las fuentes de audio en OBS.")
            continue
        total = audio.size / SAMPLE_RATE
        resultado, info = modelo.transcribe(
            audio,
            language=None if idioma == "auto" else idioma,
            beam_size=5,
            vad_filter=True,  # saltea silencios y reduce texto inventado
            condition_on_previous_text=False,  # evita que un error se repita en cadena
            hotwords=terminos or None,
        )
        if idioma == "auto":
            aviso(f"Idioma detectado en '{nombre}': {info.language} ({info.language_probability:.0%})")
        for s in resultado:
            texto = s.text.strip()
            if texto:
                segmentos.append((s.start, etiqueta, texto))
            avance((i + min(s.end / total, 1)) / pistas, texto)
    lineas = [
        f"[{hhmmss(t)}] {quien + ': ' if quien else ''}{texto}"
        for t, quien, texto in unir(segmentos)
    ]
    return "\n".join(lineas) + "\n" if lineas else ""


def guardar(texto: str, destino: Path) -> Path:
    """Guarda sin pisar una transcripcion anterior."""
    base, n = destino, 1
    while destino.exists():
        destino = base.with_name(f"{base.stem}-{n}.txt")
        n += 1
    destino.write_text(texto, encoding="utf-8")
    return destino


def main() -> int:
    p = argparse.ArgumentParser(description="Transcribe una reunion grabada con OBS")
    p.add_argument("archivo", type=Path)
    p.add_argument("--modelo", default="large-v3-turbo", help="large-v3-turbo, small, medium...")
    p.add_argument("--idioma", default="es", choices=["es", "en", "auto"])
    p.add_argument("--terminos", default=None, help="vocabulario a favorecer (por defecto, terminos.txt)")
    p.add_argument("--hilos", type=int, default=HILOS, help="hilos de CPU (por defecto, %(default)s)")
    args = p.parse_args()
    if not args.archivo.is_file():
        print(f"No existe el archivo: {args.archivo}", file=sys.stderr)
        return 1
    try:
        terminos = leer_terminos(args.idioma) if args.terminos is None else args.terminos
    except (OSError, ValueError) as e:
        print(f"No pude leer los términos: {e}", file=sys.stderr)
        return 1

    print(f"Cargando {args.modelo} (la primera vez lo descarga)...")
    modelo = cargar_modelo(args.modelo, args.hilos)
    t0 = time.time()
    try:
        texto = procesar(
            args.archivo, modelo, args.idioma, terminos,
            avance=lambda f, _: print(f"\r{f:4.0%}", end="", flush=True),
            aviso=lambda m: print(f"\nAVISO: {m}"),
        )
    except (av.error.FFmpegError, ValueError) as e:
        print(f"No pude procesar el archivo: {e}", file=sys.stderr)
        return 1
    if not texto:
        print("\nNo se detectó voz.")
        return 1
    destino = guardar(texto, args.archivo.with_suffix(".txt"))
    print(f"\nListo en {hhmmss(time.time() - t0)}: {destino}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
