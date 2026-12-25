from pathlib import Path

from qgis.core import QgsApplication, QgsProcessingModelAlgorithm, QgsProcessingProvider

from .algorithmes import Afficher, Calculer, Installer, OuvrirCityJSON, Tuiles3D, VueNavigateur

MODELE = Path(__file__).with_name("tout_enchainer.model3")


class Modele(QgsProcessingModelAlgorithm):
    """Le modèle livré avec l'extension, sous un nom lisible dans la boîte à outils."""

    def displayName(self):
        return "Tout enchaîner : bâtiments 3D et 3D Tiles (modèle)"

    def createInstance(self):  # sinon la boîte de dialogue reprend le nom du fichier
        copie = Modele()
        copie.fromFile(str(MODELE))
        copie.setProvider(self.provider())
        return copie


class Fournisseur(QgsProcessingProvider):
    def id(self):
        return "batiments3d"

    def name(self):
        return "Bâtiments 3D"

    def icon(self):
        return QgsApplication.getThemeIcon("/mActionNew3DMap.svg")

    def loadAlgorithms(self):
        for classe in (Installer, Calculer, Afficher, OuvrirCityJSON, Tuiles3D, VueNavigateur):
            self.addAlgorithm(classe())
        modele = Modele()
        if modele.fromFile(str(MODELE)):
            self.addAlgorithm(modele)
