## @module dbr.tour
#
#  Modo Tour: recorre la aplicación de forma programática y captura
#  pantallas para la documentación del curso.
#
#  Arranque:
#
#      debreate --tour tour.json ejemplo-debreate.dbp
#
#  El fichero de proyecto de ejemplo es opcional pero recomendable:
#  si se carga, las páginas muestran datos reales y las capturas son
#  más didácticas.
#
#  Diseño (ver DISENO-MODO-TOUR.md):
#  - El estado de cada parada lo garantiza el código: navegación con
#    Wizard.ShowPage(pgid.X), nunca atajos de teclado ni coordenadas.
#  - Los diálogos se abren de forma NO modal para poder capturarlos,
#    llamando a las mismas clases que usa la interfaz real
#    (GPGKeyDialog, NewPPADialog de wizbin.source_ppa).
#  - La captura se hace con ImageMagick (import -window <XID>),
#    con scrot como alternativa. GetHandle() solo es fiable una vez
#    la ventana está mostrada, que es siempre el caso en el tour.
#  - Todo paso está protegido: un fallo en una parada se registra y
#    el tour CONTINÚA con la siguiente; nunca se congela.
#  - Al terminar, el tour emite un manifiesto.yaml compatible con
#    insertar_en_curso.py y cierra la aplicación limpiamente.

import os
import json
import shutil
import traceback
import subprocess
import wx

from dbr.language      import GT
from libdebreate.ident import pgid


class TourDriver:

  def __init__(self, main_window, tour_file):
    self.main_window = main_window
    self.tour_file = os.path.realpath(tour_file)
    self.stops = []
    self.out_dir = "imagenes"
    self.pausa = 1.2
    self.capturas = []       # metadatos para el manifiesto
    self.dialog_open = None  # diálogo no modal pendiente de cerrar

  ## Ejecuta el tour completo. Cada parada se procesa en su propio
  #  tick del bucle de eventos para que GTK renderice antes de capturar.
  def Run(self):
    try:
      self._load()
    except Exception as err:
      print("Tour: ERROR, no se pudo leer '{}': {}".format(self.tour_file, err))
      traceback.print_exc()
      wx.CallLater(300, self.main_window.saveConfigAndShutdown)
      return

    # Herramienta de captura obligatoria
    if not (shutil.which("import") or shutil.which("scrot")):
      print("Tour: ERROR, no hay herramienta de captura.")
      print("  Instala una: sudo apt install imagemagick scrot")
      wx.CallLater(300, self.main_window.saveConfigAndShutdown)
      return

    # Geometría uniforme para todas las capturas
    self.main_window.Maximize(False)
    self.main_window.SetSize(wx.Size(1100, 800))
    self.main_window.SetPosition(wx.Point(60, 40))
    self.main_window.Raise()

    # Deja terminar el primer pintado de la ventana antes de arrancar
    wx.CallLater(800, self._next)

  def _load(self):
    with open(self.tour_file, encoding="utf-8") as f:
      data = json.load(f)
    self.out_dir = data.get("salida", "imagenes")
    self.pausa = float(data.get("pausa", 1.2))
    self.stops = list(data.get("paradas", []))
    os.makedirs(self.out_dir, exist_ok=True)
    print("Tour: {} paradas, salida en '{}'".format(len(self.stops), self.out_dir))

  def _next(self):
    try:
      if self.dialog_open:
        # Destruye el diálogo de la parada anterior sin guardar nada.
        # Antes se anula OnCancel: al destruir, GTK emite una señal de
        # respuesta "delete" que wx enruta al botón Cancelar, y su
        # EndModal aserciona sobre un diálogo no modal.
        self.dialog_open.OnCancel = lambda event=None: None
        try:
          self.dialog_open.Destroy()
        except Exception:
          pass
        self.dialog_open = None

      if not self.stops:
        return self._finish()

      stop = self.stops.pop(0)
      self._ejecutar(stop)

      # Deja un tick para que se pinte y luego captura
      wx.CallLater(int(self.pausa * 1000), self._capturar, stop)
    except Exception:
      # Un fallo no congela el tour: lo registra y sigue con la siguiente
      print("Tour: ERROR en la parada '{}':".format(stop.get("id", "?")))
      traceback.print_exc()
      wx.CallLater(150, self._next)

  def _ejecutar(self, stop):
    wizard = self.main_window.GetWizard()

    if "dialogo" in stop:
      # Los diálogos se abren sobre su página para dar contexto visual
      if "pagina" in stop:
        wizard.ShowPage(getattr(pgid, stop["pagina"]))
      dlg = SCENES[stop["dialogo"]](self.main_window)
      if dlg is not None:
        dlg.Show()
        self.dialog_open = dlg
      return

    pagina = stop.get("pagina")
    if pagina:
      wizard.ShowPage(getattr(pgid, pagina))
      print("Tour: en pagina {}".format(pagina))

  def _capturar(self, stop):
    try:
      destino = os.path.join(self.out_dir, stop["id"] + ".png")
      capturada = self._captura_ventana(stop, destino)

      if capturada:
        self.capturas.append({
            "id": stop["id"],
            "titulo": stop.get("titulo", stop["id"]),
            "ancla": stop.get("ancla", ""),
            })
        print("Tour: OK  {} -> {}".format(stop["id"], destino))
      else:
        print("Tour: FALLO capturando {}".format(stop["id"]))

    except Exception:
      print("Tour: ERROR capturando '{}':".format(stop["id"]))
      traceback.print_exc()

    wx.CallLater(150, self._next)

  def _captura_ventana(self, stop, destino):
    ventana = self.dialog_open or self.main_window
    ventana.Refresh()

    if shutil.which("import"):
      xid = ventana.GetHandle()
      if xid:
        try:
          r = subprocess.run(
              ["import", "-window", str(xid), destino],
              capture_output=True, text=True, timeout=10)
          if r.returncode == 0 and os.path.isfile(destino):
            return True
          print("Tour: import devolvio {}: {}".format(r.returncode, r.stderr.strip()))
        except Exception as err:
          print("Tour: import fallo: {}".format(err))

    # Alternativa: ventana activa con scrot
    if shutil.which("scrot"):
      try:
        ventana.Raise()
        wx.Yield()
        r2 = subprocess.run(["scrot", "-u", "-o", destino],
            capture_output=True, text=True, timeout=10)
        if r2.returncode == 0 and os.path.isfile(destino):
          return True
        print("Tour: scrot devolvio {}: {}".format(r2.returncode, r2.stderr.strip()))
      except Exception as err:
        print("Tour: scrot fallo: {}".format(err))

    return False

  ## Escribe manifiesto.yaml (formato del kit de capturas) y cierra.
  def _finish(self):
    man = os.path.join(self.out_dir, "..", "manifiesto.yaml")
    with open(man, "w", encoding="utf-8") as f:
      f.write("# Generado automaticamente por el modo Tour de Debreate\n")
      f.write("aplicacion:\n")
      f.write("  clase_ventana: debreate\n")
      f.write("  titulo_contiene: Debreate\n")
      f.write("  ancho: 1100\n  alto: 800\n  pausa_entre_pasos: 1.2\n")
      f.write("\ncapturas:\n")
      for c in self.capturas:
        f.write("\n  - id: {}\n".format(c["id"]))
        f.write("    titulo: {}\n".format(c["titulo"]))
        f.write("    ancla: {}\n".format(c["ancla"]))
        f.write("    acciones: []\n")
    print("Tour: terminado. {} capturas OK. Manifiesto en {}".format(
        len(self.capturas), man))

    # Cierre limpio: guarda config como al salir normalmente
    wx.CallLater(400, self.main_window.saveConfigAndShutdown)


## Registro de escenas de diálogo. Cada escena construye el diálogo
#  REAL de la aplicación y lo devuelve SIN mostrar (lo muestra el tour
#  de forma no modal). Nunca se pulsa "Create"/"OK" dentro del tour:
#  ningún efecto secundario, solo la foto.

SCENES = {}

def escena(nombre):
  def _registrar(func):
    SCENES[nombre] = func
    return func
  return _registrar

@escena("gpg-key")
def _escena_gpg(main_window):
  from wizbin.source_ppa import GPGKeyDialog
  return GPGKeyDialog(main_window)

@escena("new-ppa")
def _escena_ppa(main_window):
  from wizbin.source_ppa import NewPPADialog
  return NewPPADialog(main_window)

@escena("add-copyright")
def _escena_copyright(main_window):
  # Dialogo 'Add Copyright' de la pagina Build: muestra la primera
  # plantilla de licencia (GetCustomLicenses) con vista previa; el
  # usuario puede cambiar la eleccion antes de la captura no es
  # necesaria: la vista previa por defecto ya es didactica.
  from wizbin.source_ppa import CopyrightDialog
  return CopyrightDialog(main_window)

@escena("generate-changes")
def _escena_generate(main_window):
  # Dialogo 'Generate Changes File' de la pagina Upload to PPA.
  # Sin changelog: campos vacios y noble preseleccionada, que es el
  # aspecto tipico al abrirlo desde un arbol fuente nuevo.
  from wizbin.source_upload import GenerateChangesDialog
  return GenerateChangesDialog(main_window)

## Para escenas futuras (p. ej. Quick Build), el patrón es el mismo:
#  construir el diálogo real de wizbin.build y devolverlo sin efectos.
#  Si el diálogo no admite uso no modal, hay que separar la construcción
#  de la ejecución en su clase; el tour nunca debe lanzar un build real.
