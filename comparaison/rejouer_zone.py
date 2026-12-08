"""Rejoue une zone avec l'extension 'Batiments 3D' (hors interface), sous le Python de QGIS.
Usage : python-qgis.bat rejouer_zone.py <xmin> <ymin> <xmax> <ymax> <nom> [dossier_sortie]
"""
import os, sys, time
sys.path.insert(0, r"D:\Batiment3D\extension")
os.environ.setdefault("BATIMENTS3D_OUTILS", r"D:\Batiment3D\outils")
from pathlib import Path
from qgis.core import QgsApplication, QgsProcessingFeedback
QgsApplication.setPrefixPath(os.environ["OSGEO4W_ROOT"] + r"\apps\qgis", True)
app = QgsApplication([], False); app.initQgis()
from batiments3d import chaine

class Fb(QgsProcessingFeedback):
    def pushInfo(self, t): print(time.strftime("%H:%M:%S"), t, flush=True)
    def pushWarning(self, t): print(time.strftime("%H:%M:%S"), "ATTENTION", t, flush=True)
    def reportError(self, t, fatal=False): print(time.strftime("%H:%M:%S"), "ERREUR", t, flush=True)

xmin, ymin, xmax, ymax = map(float, sys.argv[1:5])
nom = sys.argv[5]
dossier = Path(sys.argv[6] if len(sys.argv) > 6 else r"D:\Batiment3D\sorties")
t0 = time.time()
res = chaine.calculer([xmin, ymin, xmax, ymax], dossier, nom, Fb(), avec_tuiles=bool(os.environ.get("TUILES")))
print("TERMINE", res, f"{(time.time()-t0)/60:.1f} min", flush=True)
app.exitQgis()
