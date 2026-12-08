"""Essaie chaque surface avec le triangulateur 3D de QGIS, dans un processus a part.

Certaines surfaces pourtant valides le font deborder sa pile, ce qui ferme QGIS.
Le dernier identifiant inscrit dans le journal avant l'arret designe la fautive.

    python verif_triangulation.py <gpkg> <journal> <premier identifiant>
"""
import os
import sys

from qgis.core import QgsApplication, QgsFeatureRequest, QgsVectorLayer

try:
    from qgis.core import QgsTessellator
except ImportError:  # selon les versions de QGIS
    from qgis._3d import QgsTessellator

application = QgsApplication([], False)
application.initQgis()
couche = QgsVectorLayer(sys.argv[1], "surfaces", "ogr")
if not couche.isValid():
    os._exit(3)
depart = int(sys.argv[3])
emprise = couche.extent()
demande = QgsFeatureRequest().setFilterExpression(f"$id >= {depart}")
with open(sys.argv[2], "w") as journal:
    for entite in couche.getFeatures(demande):
        journal.seek(0)
        journal.write(f"{entite.id():12d}")
        journal.flush()
        geometrie = entite.geometry()
        # une couche de multipolygones : QGIS triangule chaque partie separement
        parties = geometrie.asGeometryCollection() if geometrie.isMultipart() else [geometrie]
        for partie in parties:
            triangulateur = QgsTessellator(emprise.xMinimum(), emprise.yMinimum(), True)
            triangulateur.addPolygon(partie.constGet(), 0)
os._exit(0)
