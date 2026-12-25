"""Controle du CityJSON produit pour une zone : est-il complet et coherent ?"""
import json
import sqlite3
from collections import Counter

from qgis.core import QgsProcessingException

from .chaine import surfaces


def indices(bornes):
    if isinstance(bornes, int):
        yield bornes
    else:
        for b in bornes:
            yield from indices(b)


def lire(dossier):
    chemin = dossier / "batiments.city.json"
    try:
        return json.loads(chemin.read_text(encoding="utf-8"))
    except (OSError, ValueError) as erreur:
        raise QgsProcessingException(f"CityJSON illisible ({chemin}) : {erreur}")


def controler(dossier, feedback=None, strict=True):
    """Compare le CityJSON aux batiments BD TOPO telecharges pour la zone.

    Leve une erreur (strict) si un batiment manque ou si le fichier est incoherent.
    Renvoie les chiffres et ecrit controle_cityjson.txt dans le dossier.
    """
    ville = lire(dossier)
    objets = ville["CityObjects"]
    nb_sommets = len(ville["vertices"])
    batiments = {k for k, o in objets.items() if o["type"] == "Building"}
    try:
        with sqlite3.connect(dossier / "buildings.gpkg") as con:
            zone = {r[0] for r in con.execute("select cleabs from buildings")}
    except sqlite3.Error as erreur:
        raise QgsProcessingException(f"buildings.gpkg illisible : {erreur}")

    hors_limites, non_etanches, solides = 0, 0, 0
    avec_3d = set()
    for ident, objet in objets.items():
        for geom in objet.get("geometry", []):
            ids = list(indices(geom["boundaries"]))
            if ids and (min(ids) < 0 or max(ids) >= nb_sommets):
                hors_limites += 1
            if geom["type"] == "Solid" and str(geom.get("lod")) == "2.2":
                solides += 1
                avec_3d.add((objet.get("parents") or [ident])[0])
                aretes = Counter()
                for coque in geom["boundaries"]:
                    for face in coque:
                        for anneau in face:
                            for i, a in enumerate(anneau):
                                aretes[frozenset((a, anneau[(i + 1) % len(anneau)]))] += 1
                if any(n != 2 for n in aretes.values()):
                    non_etanches += 1
    parents_ok = all(p in objets for o in objets.values() for p in o.get("parents", []))
    manquants, en_trop = zone - batiments, batiments - zone
    chiffres = {"zone": len(zone), "dans_cityjson": len(batiments & zone),
                "manquants": len(manquants), "en_trop": len(en_trop),
                "avec_3d": len(avec_3d & zone), "sans_3d": len(zone - avec_3d),
                "solides": solides, "non_etanches": non_etanches,
                "hors_limites": hors_limites, "parents_ok": parents_ok,
                "crs": (ville.get("metadata") or {}).get("referenceSystem"),
                "version": ville.get("version")}
    texte = (
        f"CityJSON {chiffres['version']} - {chiffres['crs']}\n"
        f"Bâtiments BD TOPO de la zone : {chiffres['zone']}\n"
        f"Présents dans le CityJSON : {chiffres['dans_cityjson']} "
        f"(manquants : {chiffres['manquants']}, en trop : {chiffres['en_trop']})\n"
        f"Avec un solide 3D (LoD 2.2) : {chiffres['avec_3d']} ({chiffres['solides']} solides)\n"
        f"Sans 3D (emprise seule) : {chiffres['sans_3d']}\n"
        f"Solides dont une arête n'est pas partagée par deux faces : {non_etanches}\n"
        f"Indices hors limites : {hors_limites} | filiations cohérentes : {parents_ok}\n"
        "Règle de zone : tout bâtiment BD TOPO qui touche la zone demandée est inclus en entier.\n")
    (dossier / "controle_cityjson.txt").write_text(texte, encoding="utf-8")
    if feedback:
        feedback.pushInfo(
            f"CityJSON : {chiffres['dans_cityjson']}/{chiffres['zone']} bâtiments de la zone, "
            f"{chiffres['avec_3d']} en 3D, {chiffres['sans_3d']} avec emprise seule.")
        if non_etanches:
            feedback.pushInfo(f"Attention : {non_etanches} solide(s) non parfaitement fermé(s) "
                              "(sans effet sur l'affichage).")
    if strict and (manquants or hors_limites or not parents_ok):
        raise QgsProcessingException(
            "Le CityJSON est incomplet ou incohérent :\n" + texte)
    return chiffres


def surfaces_3d(dossier):
    """Surfaces LoD 2.2 lues directement dans le CityJSON, dans la projection du fichier.

    Renvoie [(genre, [anneau, ...]), ...] ; les anneaux sont fermes.
    """
    ville = lire(dossier)
    echelle, origine = ville["transform"]["scale"], ville["transform"]["translate"]
    sommets = [[v[i] * echelle[i] + origine[i] for i in range(3)] for v in ville["vertices"]]
    resultat = []
    for objet in ville["CityObjects"].values():
        for geom in objet.get("geometry", []):
            if str(geom.get("lod")) != "2.2":
                continue
            for anneaux, genre in surfaces(geom):
                fermes = []
                for anneau in anneaux:
                    pts = [list(sommets[i]) for i in anneau]
                    fermes.append(pts + [list(pts[0])])  # copie : pas le meme objet
                resultat.append((genre, fermes))
    return resultat
