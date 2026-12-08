"""Visualisation 3D autonome : un fichier vue3d.html ouvert dans le navigateur."""
import base64
import json

from qgis.core import QgsVectorLayer

from . import chaine, cityjson
from .chaine import lancer

MODELE = "vue3d_modele.html"


def anneaux(geometrie):
    """Anneaux [[x, y, z], ...] de chaque polygone d'une geometrie QGIS."""
    parties = geometrie.asGeometryCollection() if geometrie.isMultipart() else [geometrie]
    for partie in parties:
        polygone = partie.constGet()
        courbes = [polygone.exteriorRing()] + [
            polygone.interiorRing(i) for i in range(polygone.numInteriorRings())]
        yield [[[p.x(), p.y(), p.z()] for p in c.points()] for c in courbes]


def lire_relief(dossier, env, feedback):
    """MNT reechantillonne au format grille texte."""
    grille = dossier / "relief.asc.tmp"
    lancer(["gdal_translate", "-q", "-of", "AAIGrid", "-r", "bilinear",
            "-outsize", "250", "0", dossier / "mnt.tif", grille], env, feedback)
    lignes = grille.read_text().split("\n")
    entete, i = {}, 0
    while lignes[i].split() and lignes[i].split()[0][0].isalpha():
        cle, valeur = lignes[i].split()[:2]
        entete[cle.lower()] = float(valeur)
        i += 1
    colonnes, rangs = int(entete["ncols"]), int(entete["nrows"])
    valeurs = [float(v) for v in " ".join(lignes[i:]).split()][:colonnes * rangs]
    for f in dossier.glob("relief.asc*"):
        f.unlink()
    for f in dossier.glob("relief.prj*"):
        f.unlink()
    dx = entete.get("dx", entete.get("cellsize"))
    dy = entete.get("dy", entete.get("cellsize"))
    xmin, ymin = entete["xllcorner"], entete["yllcorner"]
    vide = entete.get("nodata_value", -99999)
    sol = min((v for v in valeurs if v != vide and v > -1000), default=0)
    return {"colonnes": colonnes, "rangs": rangs,
            "emprise": [xmin, ymin, xmin + colonnes * dx, ymin + rangs * dy],
            "z": [round(v if v != vide and v > -1000 else sol, 2) for v in valeurs]}


def ecrire(dossier, env, feedback):
    """Cree dossier/vue3d.html a partir des fichiers du calcul."""
    # la vue est construite directement a partir du CityJSON, pas du GeoPackage
    chiffres = cityjson.controler(dossier, None, strict=False)  # deja annonce au calcul
    surfaces = [[1 if genre == "RoofSurface" else 0, polygone]
                for genre, polygone in cityjson.surfaces_3d(dossier)
                if genre in ("RoofSurface", "WallSurface")]
    if not surfaces:
        return None
    sommets = [p for _, polygone in surfaces for a in polygone for p in a]
    etendue = max(max(p[0] for p in sommets) - min(p[0] for p in sommets),
                  max(p[1] for p in sommets) - min(p[1] for p in sommets))
    if etendue > chaine.COTE_NAVIGATEUR:
        feedback.pushInfo(f"Zone de {etendue:.0f} m : trop vaste pour la vue du navigateur "
                          f"({chaine.COTE_NAVIGATEUR} m au plus). Utilisez la vue 3D de QGIS.")
        return None
    relief = ortho = None
    if (dossier / "mnt.tif").is_file():
        relief = lire_relief(dossier, env, feedback)
        xmin, ymin, xmax, ymax = relief["emprise"]
        origine = [(xmin + xmax) / 2, (ymin + ymax) / 2, min(relief["z"])]
    else:
        origine = [(min(p[0] for p in sommets) + max(p[0] for p in sommets)) / 2,
                   (min(p[1] for p in sommets) + max(p[1] for p in sommets)) / 2,
                   min(p[2] for p in sommets)]
    for p in sommets:
        p[:] = [round(p[i] - origine[i], 2) for i in range(3)]
    if (dossier / "ortho.tif").is_file():
        image = dossier / "ortho.jpg.tmp"
        lancer(["gdal_translate", "-q", "-of", "JPEG", "-co", "QUALITY=85",
                "-outsize", "4096", "0", "-r", "average", dossier / "ortho.tif", image],
               env, feedback)
        ortho = "data:image/jpeg;base64," + base64.b64encode(image.read_bytes()).decode()
        for f in dossier.glob("ortho.jpg*"):
            f.unlink()
    routes = []
    if (dossier / "routes.gpkg").is_file():
        couche = QgsVectorLayer(str(dossier / "routes.gpkg"), "r", "ogr")
        for f in couche.getFeatures():
            for polygone in anneaux(f.geometry()):
                routes.append([[[round(p[0] - origine[0], 1), round(p[1] - origine[1], 1)]
                                for p in a] for a in polygone])
    if relief:
        xmin, ymin, xmax, ymax = relief["emprise"]
        relief["emprise"] = [xmin - origine[0], ymin - origine[1],
                             xmax - origine[0], ymax - origine[1]]
        relief["z"] = [round(v - origine[2], 2) for v in relief["z"]]
    donnees = json.dumps({"titre": dossier.name, "surfaces": surfaces, "relief": relief,
                          "ortho": ortho, "routes": routes,
                          "stats": f"{chiffres['avec_3d']} bâtiments en 3D sur "
                                   f"{chiffres['zone']} dans la zone (CityJSON)"},
                         separators=(",", ":"))
    modele = (__import__("pathlib").Path(__file__).with_name(MODELE)
              .read_text(encoding="utf-8"))
    page = dossier / "vue3d.html"
    page.write_text(modele.replace("__DONNEES__", donnees.replace("</", "<\\/")),
                    encoding="utf-8")
    feedback.pushInfo(f"Vue 3D : {page}")
    return page
