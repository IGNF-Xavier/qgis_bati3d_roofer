from qgis.core import QgsApplication, QgsProcessingProvider

from .algorithmes import Afficher, Calculer, Installer, OuvrirCityJSON, Tuiles3D


class Fournisseur(QgsProcessingProvider):
    def id(self):
        return "batiments3d"

    def name(self):
        return "Bâtiments 3D"

    def icon(self):
        return QgsApplication.getThemeIcon("/mActionNew3DMap.svg")

    def loadAlgorithms(self):
        for classe in (Installer, Calculer, Afficher, OuvrirCityJSON, Tuiles3D):
            self.addAlgorithm(classe())
