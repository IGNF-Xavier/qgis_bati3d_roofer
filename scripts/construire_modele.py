"""Ecrit le modele Processing « Adresse ou emprise -> bâtiments 3D et 3D Tiles ».

    python-qgis-ltr.bat scripts/construire_modele.py
Le fichier produit s'ouvre et se modifie dans le Modeleur graphique de QGIS.
"""
import os
import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "extension"))

from qgis.core import (QgsApplication, QgsProcessingModelAlgorithm, QgsProcessingModelChildAlgorithm,
                       QgsProcessingModelChildParameterSource,
                       QgsProcessingModelParameter, QgsProcessingParameterBoolean, QgsProcessingParameterExtent,
                       QgsProcessingParameterFile, QgsProcessingParameterNumber,
                       QgsProcessingParameterString)
from qgis.PyQt.QtCore import QPointF

app = QgsApplication([], False)
app.initQgis()
from batiments3d.provider import Fournisseur

fournisseur = Fournisseur()
QgsApplication.processingRegistry().addProvider(fournisseur)

modele = QgsProcessingModelAlgorithm("tout_enchainer", "Modèle")
modele.setHelpContent({
    "ALG_DESC": "Enchaîne le calcul des bâtiments 3D d'une zone et la création des 3D Tiles. Donnez une adresse "
                "(un carré est pris autour) ou laissez-la vide et donnez une emprise. Les résultats sont écrits "
                "dans le dossier choisi ; les 3D Tiles dans son sous-dossier tuiles3d.",
    "ADRESSE": "Adresse ou lieu, géocodé par la Géoplateforme.",
    "EMPRISE": "Utilisée seulement si l'adresse est vide.",
    "ALG_CREATOR": "Xavier Thauvin",
    "ALG_VERSION": "1",
    "SHORT_DESCRIPTION": "Adresse ou emprise → bâtiments 3D (CityJSON, GeoPackage, GeoJSON, 3D Tiles). Expérimental."})


def entree(definition, rang):
    composant = QgsProcessingModelParameter(definition.name())
    composant.setDescription(definition.description())
    composant.setPosition(QPointF(160, 80 + 90 * rang))
    modele.addModelParameter(definition, composant)


entree(QgsProcessingParameterString("adresse", "Adresse ou lieu", optional=True), 0)
entree(QgsProcessingParameterNumber("cote", "Côté du carré autour de l'adresse (m)",
                                    QgsProcessingParameterNumber.Integer, 500, False, 100, 5000), 1)
entree(QgsProcessingParameterExtent("emprise", "... ou emprise (si l'adresse est vide)", optional=True), 2)
entree(QgsProcessingParameterFile("dossier", "Dossier des résultats", QgsProcessingParameterFile.Folder), 3)
entree(QgsProcessingParameterBoolean("routes", "Routes : emprise au sol (BD TOPO)", True), 4)
entree(QgsProcessingParameterNumber("decalage_z", "3D Tiles : décalage vertical en mètres",
                                    QgsProcessingParameterNumber.Double, 0.0), 5)

P = QgsProcessingModelChildParameterSource.fromModelParameter
V = QgsProcessingModelChildParameterSource.fromStaticValue


def etape(identifiant, algorithme, titre, sources, position):
    enfant = QgsProcessingModelChildAlgorithm(algorithme)
    enfant.setChildId(identifiant)
    enfant.setDescription(titre)
    for nom, source in sources.items():
        enfant.addParameterSources(nom, [source])
    enfant.setPosition(position)
    modele.addChildAlgorithm(enfant)


etape("calcul", "batiments3d:calculer", "Calculer les bâtiments 3D",
      {"ADRESSE": P("adresse"), "COTE": P("cote"), "EMPRISE": P("emprise"), "DOSSIER": P("dossier"),
       "ROUTES": P("routes"), "ORTHO": V(True), "TUILES": V(False), "VUE3D": V(False), "VUE3D_QGIS": V(False)},
      QPointF(520, 200))
etape("tuiles", "batiments3d:tuiles3d", "Créer les 3D Tiles",
      {"CITYJSON": QgsProcessingModelChildParameterSource.fromChildOutput("calcul", "CITYJSON"),
       "DECALAGE_Z": P("decalage_z"), "CHARGER": V(False), "VUE3D_QGIS": V(False)},
      QPointF(520, 420))
modele.setParameterOrder(["adresse", "cote", "emprise", "dossier", "routes", "decalage_z"])

sortie = RACINE / "extension" / "batiments3d" / "tout_enchainer.model3"
assert modele.toFile(str(sortie))
relu = QgsProcessingModelAlgorithm()
assert relu.fromFile(str(sortie))
ok, message = relu.validate()
print("ecrit", sortie.name, "valide", ok, message)
print("parametres", [p.name() for p in relu.parameterDefinitions()])
print("fil principal impose", bool(relu.flags() & relu.FlagNoThreading))
sys.stdout.flush()
os._exit(0)
