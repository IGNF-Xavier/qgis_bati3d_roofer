"""Fond de la scene : orthophoto, relief (MNT) et emprise des routes."""
import json
import math
from urllib.parse import urlencode

from qgis.core import Qgis, QgsGeometry, QgsProcessingException, QgsVectorLayer

from .chaine import lancer, telecharger, wfs
from .territoires import par_epsg

WMS = "https://data.geopf.fr/wms-r/wms?"
ORTHO = "HR.ORTHOIMAGERY.ORTHOPHOTOS"
MAXI = 5000  # pixels par cote et par requete


def image_wms(couche, zone, resolution, format_image, fichier, env, feedback, options,
              epsg):
    """Une requete GetMap sur la zone (projection EPSG:epsg), enregistree en GeoTIFF georeference."""
    xmin, ymin, xmax, ymax = zone
    resolution = max(resolution, (xmax - xmin) / MAXI, (ymax - ymin) / MAXI)
    largeur = math.ceil((xmax - xmin) / resolution)
    hauteur = math.ceil((ymax - ymin) / resolution)
    xmax = xmin + largeur * resolution
    ymax = ymin + hauteur * resolution
    contenu = telecharger(WMS + urlencode({
        "SERVICE": "WMS", "VERSION": "1.3.0", "REQUEST": "GetMap", "LAYERS": couche,
        "STYLES": "", "CRS": f"EPSG:{epsg}", "BBOX": f"{xmin},{ymin},{xmax},{ymax}",
        "WIDTH": largeur, "HEIGHT": hauteur, "FORMAT": format_image}))
    if contenu[:1] == b"<":
        raise QgsProcessingException(
            f"La Géoplateforme a refusé l'image {couche} :\n"
            + contenu[:500].decode("utf-8", errors="replace"))
    brut = fichier.with_suffix(".brut")
    brut.write_bytes(contenu)
    lancer(["gdal_translate", "-q", "-a_srs", f"EPSG:{epsg}", "-a_ullr",
            xmin, ymax, xmax, ymin, *options, brut, fichier], env, feedback)
    brut.unlink()


def ortho(zone, sortie, env, feedback, epsg=2154):
    fichier = sortie / "ortho.tif"
    image_wms(ORTHO, zone, 0.2, "image/jpeg", fichier, env, feedback,
              ["-co", "COMPRESS=JPEG", "-co", "PHOTOMETRIC=YCBCR", "-co", "TILED=YES"], epsg)
    lancer(["gdaladdo", "-q", "-r", "average", fichier, "2", "4", "8"], env, feedback)


def mnt(zone, sortie, env, feedback, epsg=2154):
    t = par_epsg(epsg)
    image_wms(t.mnt, zone, 1.0, "image/geotiff", sortie / "mnt.tif", env, feedback,
              ["-a_nodata", str(t.nodata), "-co", "COMPRESS=DEFLATE"], epsg)


def routes(zone, sortie, env, feedback, epsg=2154):
    """Emprise au sol : axes BD TOPO elargis a la largeur de chaussee."""
    axes = sortie / "routes_axes.gpkg"
    lancer(["ogr2ogr", "-f", "GPKG", "-nomd", axes, wfs(epsg), "BDTOPO_V3:troncon_de_route",
            "-spat", *zone, "-spat_srs", f"EPSG:{epsg}", "-t_srs", f"EPSG:{epsg}",
            "-clipsrc", *zone, "-dim", "2", "-nln", "axes"], env, feedback)
    couche = QgsVectorLayer(f"{axes}|layername=axes", "axes", "ogr")
    entites = []
    for f in couche.getFeatures():
        position = str(f["position_par_rapport_au_sol"])
        if position.startswith("-") or str(f["fictif"]).lower() in ("true", "1"):
            continue  # tunnels et troncons fictifs
        try:
            largeur = float(f["largeur_de_chaussee"])
        except (TypeError, ValueError):
            largeur = 0.0
        estimee = largeur <= 0
        if estimee:
            largeur = 2.0
        emprise = QgsGeometry(f.geometry()).buffer(largeur / 2, 8)
        entites.append({
            "type": "Feature",
            "properties": {"cleabs": str(f["cleabs"]), "nature": str(f["nature"]),
                           "largeur": largeur, "largeur_estimee": estimee},
            "geometry": json.loads(emprise.asJson(3))})
    if not entites:
        feedback.pushInfo("Aucune route dans cette zone.")
        return
    temp = sortie / "routes.geojson.tmp"
    temp.write_text(json.dumps({
        "type": "FeatureCollection",
        "crs": {"type": "name", "properties": {"name": f"urn:ogc:def:crs:EPSG::{epsg}"}},
        "features": entites}), encoding="utf-8")
    lancer(["ogr2ogr", "-f", "GPKG", "-nln", "emprise_routes", "-nlt",
            "PROMOTE_TO_MULTI", sortie / "routes.gpkg", f"GeoJSON:{temp}"], env, feedback)
    temp.unlink()
