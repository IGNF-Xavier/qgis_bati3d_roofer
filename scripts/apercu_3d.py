"""Apercu PNG des surfaces 3D (matplotlib).

    python apercu_3d.py <batiments_3d.geojson> <image.png>
"""
import json
import sys
from math import cos, radians

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from mpl_toolkits.mplot3d.art3d import Poly3DCollection

entites = json.load(open(sys.argv[1], encoding="utf-8"))["features"]
lon0, lat0 = entites[0]["geometry"]["coordinates"][0][0][:2]
kx, ky = 111320 * cos(radians(lat0)), 111130
couleurs = {"RoofSurface": (0.78, 0.33, 0.24), "WallSurface": (0.85, 0.83, 0.78),
            "GroundSurface": (0.55, 0.55, 0.55)}
polys, teintes, tous = [], [], []
for e in entites:
    genre = e["properties"]["surface"]
    if genre == "GroundSurface":
        continue
    pts = [((p[0] - lon0) * kx, (p[1] - lat0) * ky, p[2])
           for p in e["geometry"]["coordinates"][0]]
    polys.append(pts)
    tous += pts
    # eclairage simple : normale de Newell
    n = [0.0, 0.0, 0.0]
    for (x1, y1, z1), (x2, y2, z2) in zip(pts, pts[1:]):
        n[0] += (y1 - y2) * (z1 + z2)
        n[1] += (z1 - z2) * (x1 + x2)
        n[2] += (x1 - x2) * (y1 + y2)
    norme = sum(v * v for v in n) ** 0.5 or 1
    lumiere = 0.65 + 0.35 * abs(0.5 * n[0] - 0.4 * n[1] + 0.77 * n[2]) / norme
    teintes.append(tuple(min(1, c * lumiere) for c in couleurs[genre]))

xs, ys, zs = zip(*tous)
fig = plt.figure(figsize=(14, 10), dpi=130)
ax = fig.add_subplot(projection="3d", computed_zorder=False)
ax.add_collection3d(Poly3DCollection(polys, facecolors=teintes, edgecolors=teintes,
                                     linewidths=0.2))
ax.set_xlim(min(xs), max(xs))
ax.set_ylim(min(ys), max(ys))
ax.set_zlim(min(zs), max(zs))
ax.set_box_aspect((max(xs) - min(xs), max(ys) - min(ys), max(zs) - min(zs)), zoom=1.2)
ax.view_init(elev=42, azim=-62)
ax.set_axis_off()
fig.subplots_adjust(0, 0, 1, 1)
fig.savefig(sys.argv[2])
print("image :", sys.argv[2], len(polys), "surfaces")
