"""Pruebas sin descargar modelos. Uso: python -m unittest"""
import tempfile
import threading
import time
import unittest
import wave
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np

import app
import transcribir_reunion as tr


class ModeloFalso:
    """Imita la parte de WhisperModel que usa el programa."""

    def transcribe(self, audio, **opciones):
        self.opciones = opciones
        info = SimpleNamespace(language="es", language_probability=0.9)
        return iter([SimpleNamespace(start=0.0, end=1.0, text=" hola ")]), info


def crear_wav(ruta: Path, segundos=2, amplitud=0.3) -> Path:
    t = np.arange(int(tr.SAMPLE_RATE * segundos)) / tr.SAMPLE_RATE
    datos = (np.sin(2 * np.pi * 440 * t) * amplitud * 32767).astype(np.int16)
    with wave.open(str(ruta), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(tr.SAMPLE_RATE)
        w.writeframes(datos.tobytes())
    return ruta


class ConCarpeta(unittest.TestCase):
    def setUp(self):
        temporal = tempfile.TemporaryDirectory()
        self.addCleanup(temporal.cleanup)
        self.carpeta = Path(temporal.name)


class PruebasTexto(ConCarpeta):
    def test_unir_ordena_y_agrupa(self):
        turnos = tr.unir([(5, "Yo", "c"), (0, "Otros", "a"), (2, "Otros", "b")])
        self.assertEqual(turnos, [[0, "Otros", "a b"], [5, "Yo", "c"]])

    def test_unir_corta_al_minuto(self):
        self.assertEqual(len(tr.unir([(0, "Yo", "a"), (59, "Yo", "b"), (60, "Yo", "c")])), 2)

    def test_hhmmss(self):
        self.assertEqual(tr.hhmmss(3725.9), "01:02:05")

    def test_guardar_no_pisa(self):
        destino = self.carpeta / "reunion.txt"
        self.assertEqual(tr.guardar("uno", destino).name, "reunion.txt")
        self.assertEqual(tr.guardar("dos", destino).name, "reunion-1.txt")
        self.assertEqual(destino.read_text(encoding="utf-8"), "uno")


class PruebasTerminos(ConCarpeta):
    def setUp(self):
        super().setUp()
        self.archivo = self.carpeta / "terminos.txt"
        parche = mock.patch.object(tr, "ARCHIVO_TERMINOS", self.archivo)
        parche.start()
        self.addCleanup(parche.stop)

    def test_filtra_por_idioma(self):
        self.archivo.write_text("# nota\nSAP\n\nes: padrón\nen: rollout\n", encoding="utf-8")
        self.assertEqual(tr.leer_terminos("es"), "SAP, padrón")
        self.assertEqual(tr.leer_terminos("en"), "SAP, rollout")
        self.assertEqual(tr.leer_terminos("auto"), "SAP, padrón, rollout")

    def test_sin_archivo(self):
        self.assertEqual(tr.leer_terminos("es"), "")

    def test_codificacion_invalida(self):
        self.archivo.write_bytes("padrón".encode("cp1252"))
        with self.assertRaisesRegex(ValueError, "UTF-8"):
            tr.leer_terminos("es")


class PruebasProcesar(ConCarpeta):
    def test_una_pista(self):
        avisos, modelo = [], ModeloFalso()
        ruta = crear_wav(self.carpeta / "a.wav")
        texto = tr.procesar(ruta, modelo, "es", "SAP", lambda f, x: None, avisos.append)
        self.assertEqual(texto, "[00:00:00] hola\n")
        self.assertEqual(modelo.opciones["hotwords"], "SAP")
        self.assertIn("una sola pista", avisos[0])

    def test_silencio(self):
        avisos = []
        ruta = crear_wav(self.carpeta / "a.wav", amplitud=0)
        self.assertEqual(tr.procesar(ruta, ModeloFalso(), "es", "", lambda f, x: None, avisos.append), "")
        self.assertIn("silencio", avisos[-1])

    def test_se_puede_cortar_mientras_lee(self):
        llamadas = []

        def revisar():
            llamadas.append(1)
            if len(llamadas) == 3:
                raise app.Cancelado

        with self.assertRaises(app.Cancelado):
            tr.leer_pista(crear_wav(self.carpeta / "a.wav", segundos=10), 0, revisar)
        self.assertEqual(len(llamadas), 3)


class PruebasCola(ConCarpeta):
    @classmethod
    def setUpClass(cls):
        threading.Thread(target=app.trabajar, daemon=True).start()

    def setUp(self):
        super().setUp()
        parche = mock.patch.object(app, "SALIDA", self.carpeta / "salida")
        parche.start()
        self.addCleanup(parche.stop)

    def encolar(self, tid, modelo):
        app.trabajos[tid] = dict(
            estado="en_cola", ruta=crear_wav(self.carpeta / f"{tid}.tmp"), base=tid, nombre=tid,
            idioma="es", modelo=modelo, terminos="", avance=0, frase="", avisos=[], error=None,
            texto=None, inicio=None, duracion=None, destino=None, cancelar=False,
        )
        app.cola.put(tid)
        return app.trabajos[tid]

    def esperar(self, t, *estados):
        limite = time.time() + 5
        while t["estado"] not in estados:
            self.assertLess(time.time(), limite, f"quedó en {t['estado']}")
            time.sleep(0.01)

    def test_cancelar_mientras_carga_y_seguir(self):
        soltar = threading.Event()
        self.addCleanup(soltar.set)

        def cargar(nombre):
            soltar.wait(5)
            return ModeloFalso()

        with mock.patch.object(tr, "cargar_modelo", cargar):
            uno = self.encolar("uno", "lento")
            self.esperar(uno, "cargando")
            app.cancelar("uno")
            # La interfaz ya lo ve cancelado, aunque el modelo siga cargando.
            self.assertEqual(app.ver("uno")["estado"], "cancelado")
            self.assertEqual(uno["estado"], "cargando")
            dos = self.encolar("dos", "lento")
            soltar.set()
            self.esperar(dos, "listo", "error")
        self.assertEqual((uno["estado"], dos["estado"]), ("cancelado", "listo"))
        self.assertIsNone(uno["destino"])
        self.assertTrue(dos["destino"].exists())

    def test_cancelar_algo_terminado_no_lo_oculta(self):
        with mock.patch.object(tr, "cargar_modelo", lambda nombre: ModeloFalso()):
            t = self.encolar("tres", "otro")
            self.esperar(t, "listo", "error")
        app.cancelar("tres")
        self.assertEqual(app.ver("tres")["estado"], "listo")


class PruebasTemporales(ConCarpeta):
    def test_limpia_solo_los_propios(self):
        propio, ajeno = self.carpeta / "transcriptor-x.tmp", self.carpeta / "ajeno.tmp"
        propio.touch()
        ajeno.touch()
        with mock.patch.object(tempfile, "gettempdir", lambda: str(self.carpeta)):
            app.limpiar_temporales()
        self.assertFalse(propio.exists())
        self.assertTrue(ajeno.exists())


class PruebasPuerto(unittest.TestCase):
    def responder(self, cuerpo: bytes):
        class Pagina(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(cuerpo)

            def log_message(self, *args):
                pass

        servidor = HTTPServer(("127.0.0.1", 0), Pagina)
        self.addCleanup(servidor.server_close)
        self.addCleanup(servidor.shutdown)
        threading.Thread(target=servidor.serve_forever, daemon=True).start()
        parche = mock.patch.object(app, "PUERTO", servidor.server_port)
        parche.start()
        self.addCleanup(parche.stop)

    def test_reconoce_al_transcriptor(self):
        self.responder((app.AQUI / "index.html").read_bytes())
        self.assertTrue(app.ya_hay_servidor())
        self.assertTrue(app.es_transcriptor())

    def test_reconoce_otro_programa(self):
        self.responder(b"otra cosa")
        self.assertTrue(app.ya_hay_servidor())
        self.assertFalse(app.es_transcriptor())


if __name__ == "__main__":
    unittest.main()
