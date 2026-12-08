"""Controle les resultats 3D dans QGIS.

    python-qgis-ltr.bat controle_qgis.py <dossier de resultats>
"""
import sys
from collections import Counter
from pathlib import Path

from qgis.core import *

app = QgsApplication([], False)
app.initQgis()
dossier = Path(sys.argv[1])

for nom in ("batiments_3d.gpkg", "batiments_3d.geojson"):
    c = QgsVectorLayer(str(dossier / nom), nom, "ogr")
    zs, genres, ids = [], Counter(), set()
    for f in c.getFeatures():
        g = f.geometry()
        zs += [v.z() for v in g.vertices()]
        genres[f["surface"]] += 1
        ids.add(f["cleabs"])
    print(f"{nom}: valide={c.isValid()} {c.crs().authid()} 3D={QgsWkbTypes.hasZ(c.wkbType())} "
          f"entites={c.featureCount()} batiments={len(ids)} z={min(zs):.1f}..{max(zs):.1f} {dict(genres)}")

bati = QgsVectorLayer(str(dossier / "buildings_prepared.gpkg") + "|layername=buildings", "bd", "ogr")
absents = [f for f in bati.getFeatures() if f["cleabs"] not in ids]
for f in absents:
    print("non reconstruit:", f["cleabs"], f["nature"], f["usage_1"], f"{f.geometry().area():.1f} m2",
          "construction_legere:", f["construction_legere"])
app.exitQgis()
