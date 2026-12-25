"""Bâtiments 3D en ligne de commande, sans ouvrir QGIS : calcul d'une zone puis 3D Tiles.

À lancer avec le Python de QGIS, depuis le dépôt :

    python-qgis-ltr.bat scripts\\calculer_zone.py --adresse "73 avenue de Paris, Saint-Mandé" --dossier C:\\resultats
    python-qgis-ltr.bat scripts\\calculer_zone.py --emprise 657670 6860685 657870 6860885 --dossier C:\\resultats

Le script exécute le modèle « Tout enchaîner » de l'extension. Code de sortie : 0 si tout va bien,
1 si le calcul échoue, 2 si les arguments sont refusés.
roofer est rangé dans le profil QGIS « default » (autre dossier : variable BATIMENTS3D_OUTILS).
"""
import argparse
import os
import sys
from pathlib import Path

sys.stdout.reconfigure(errors="replace", line_buffering=True)

lecteur = argparse.ArgumentParser(description="Bâtiments 3D d'une zone et 3D Tiles (expérimental).")
zone = lecteur.add_mutually_exclusive_group(required=True)
zone.add_argument("--adresse", help="adresse ou lieu ; un carré est pris autour")
zone.add_argument("--emprise", nargs=4, type=float, metavar=("XMIN", "YMIN", "XMAX", "YMAX"),
                  help="emprise en mètres, dans la projection --epsg")
lecteur.add_argument("--epsg", type=int, default=2154,
                     help="projection de --emprise (défaut : 2154, Lambert-93)")
lecteur.add_argument("--cote", type=int, default=500,
                     help="côté du carré autour de l'adresse, de 100 à 5000 m (défaut : 500)")
lecteur.add_argument("--dossier", required=True, help="dossier des résultats")
lecteur.add_argument("--sans-routes", action="store_true", help="ne pas ajouter les routes")
lecteur.add_argument("--decalage-z", type=float, default=0.0,
                     help="décalage vertical des 3D Tiles en mètres (défaut : 0)")
args = lecteur.parse_args()
if not 100 <= args.cote <= 5000:
    lecteur.error("--cote doit être compris entre 100 et 5000")
if args.adresse is not None and not args.adresse.strip():
    lecteur.error("--adresse est vide")
if args.emprise and not (args.emprise[0] < args.emprise[2] and args.emprise[1] < args.emprise[3]):
    lecteur.error("--emprise : XMIN < XMAX et YMIN < YMAX attendus")

try:
    from qgis.core import QgsApplication, QgsProcessingException, QgsProcessingFeedback
except ImportError:
    sys.exit("Module qgis introuvable : lancez ce script avec python-qgis-ltr.bat (ou python-qgis.bat).")

# roofer est rangé avec le profil QGIS « default », comme le fait l'extension dans ce profil
if os.environ.get("APPDATA"):
    os.environ.setdefault("BATIMENTS3D_OUTILS", str(Path(os.environ["APPDATA"]) / "QGIS" / "QGIS3"
                                                    / "profiles" / "default" / "batiments3d"))

app = QgsApplication([], False)
app.initQgis()
sys.path.append(str(Path(QgsApplication.pkgDataPath()) / "python" / "plugins"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "extension"))

import processing
from processing.core.Processing import Processing
from batiments3d.provider import Fournisseur

Processing.initialize()
fournisseur = Fournisseur()
QgsApplication.processingRegistry().addProvider(fournisseur)


class Suivi(QgsProcessingFeedback):
    def pushInfo(self, message):
        if not message.startswith(("Results: {", "Résultats: {")):  # ligne technique de processing.run
            print(message)

    def pushWarning(self, message):
        print("Attention :", message)

    def reportError(self, message, fatalError=False):
        print("ERREUR :", message, file=sys.stderr)


dossier = Path(args.dossier).resolve()
parametres = {"adresse": (args.adresse or "").strip(), "cote": args.cote, "dossier": str(dossier),
              "routes": not args.sans_routes, "decalage_z": args.decalage_z}
if args.emprise:
    x1, y1, x2, y2 = args.emprise
    parametres["emprise"] = f"{x1},{x2},{y1},{y2} [EPSG:{args.epsg}]"

suivi = Suivi()  # à garder dans une variable tant que le traitement tourne
code = 0
try:
    dossier.mkdir(parents=True, exist_ok=True)
    processing.run("batiments3d:tout_enchainer", parametres, feedback=suivi)
    print("Terminé. Résultats dans", dossier)
except (QgsProcessingException, OSError) as erreur:
    print("ÉCHEC :", erreur, file=sys.stderr)
    code = 1
sys.stdout.flush()
sys.stderr.flush()
os._exit(code)  # évite les plantages possibles à la fermeture de QGIS
