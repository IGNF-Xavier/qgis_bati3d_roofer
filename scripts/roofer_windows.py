"""Reconstruction 3D des batiments (LoD 2.2) sous Windows, sans Docker.

Meme chaine que github.com/ignfab/roofer-with-ignf-datasets (BD TOPO + LiDAR HD
+ roofer), avec GDAL et PDAL fournis par QGIS et le binaire Windows de roofer.

    python roofer_windows.py --bbox xmin ymin xmax ymax [--nom NOM] [--buffer 10]

Les coordonnees sont en Lambert-93 (EPSG:2154). Les altitudes sont conservees.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from collections import Counter
from datetime import datetime
from pathlib import Path
from urllib.request import getproxies

RACINE = Path(__file__).resolve().parent.parent
ROOFER = RACINE / "outils" / "roofer"
DEPOT = RACINE / "depot" / "scripts"
WFS = "WFS:https://data.geopf.fr/wfs?SERVICE=WFS&VERSION=2.0.0&SRSNAME=EPSG:2154"


def trouver_qgis():
    """Installation QGIS 3.x la plus recente disposant de PDAL."""
    candidats = []
    for d in Path(r"C:\Program Files").glob("QGIS 3.*"):
        if (d / "bin" / "pdal.exe").exists():
            candidats.append((tuple(int(n) for n in d.name.split()[1].split(".")), d))
    if "QGIS_DIR" in os.environ:
        return Path(os.environ["QGIS_DIR"])
    if not candidats:
        sys.exit("QGIS avec PDAL introuvable : definir la variable QGIS_DIR.")
    return max(candidats)[1]


def environnement_qgis(q):
    env = dict(os.environ)
    env["PATH"] = os.pathsep.join(
        [str(q / "bin"), str(q / "apps" / "gdal" / "bin"), env["PATH"]])
    env["GDAL_DATA"] = str(q / "apps" / "gdal" / "share" / "gdal")
    env["PROJ_DATA"] = env["PROJ_LIB"] = str(q / "share" / "proj")
    env["GDAL_DRIVER_PATH"] = str(q / "apps" / "gdal" / "lib" / "gdalplugins")
    env["PDAL_DRIVER_PATH"] = str(q / "apps" / "pdal" / "plugins")
    env["OGR_WFS_PAGING_ALLOWED"] = "ON"
    env["OGR_WFS_PAGE_SIZE"] = "5000"
    # Certificats de PDAL (HTTPS, y compris derriere un proxy). CURL_CA_BUNDLE est
    # retire : PDAL le lit comme un dossier et la verification TLS echoue.
    env.pop("CURL_CA_BUNDLE", None)
    env["ARBITER_CA_INFO"] = str(q / "bin" / "curl-ca-bundle.crt")
    env["ARBITER_HTTP_TIMEOUT"] = "60"
    # Proxy : variable HTTPS_PROXY si elle existe, sinon reglage Windows.
    proxys = getproxies()
    proxy = proxys.get("https") or proxys.get("http")
    if proxy and not (env.get("HTTPS_PROXY") or env.get("https_proxy")):
        env["HTTPS_PROXY"] = proxy.replace("https://", "http://")
    return env


def environnement_roofer():
    env = dict(os.environ)
    env["GDAL_DATA"] = str(ROOFER / "share" / "gdal")
    env["PROJ_DATA"] = env["PROJ_LIB"] = str(ROOFER / "share" / "proj")
    return env


def lancer(cmd, env, capture=False):
    exe = shutil.which(str(cmd[0]), path=env["PATH"]) or str(cmd[0])
    r = subprocess.run([exe] + [str(c) for c in cmd[1:]], env=env,
                       capture_output=capture, text=True, encoding="utf-8",
                       errors="replace")
    if r.returncode:
        sys.exit(f"Echec ({r.returncode}) : {Path(exe).name}\n{r.stderr or ''}")
    return r.stdout


def info_couche(gpkg, couche, env):
    j = json.loads(lancer(["ogrinfo", "-ro", "-so", "-json", gpkg, couche], env, True))
    c = j["layers"][0]
    return c["featureCount"], c["geometryFields"][0].get("extent")


def completer_attributs(source, sortie, env):
    """Equivalent de set_building_attributes.sh : deduit les altitudes manquantes."""
    lancer(["ogr2ogr", "-f", "GPKG", "-nln", "buildings", sortie, source, "buildings"], env)
    smin, smax = "altitude_minimale_sol", "altitude_maximale_sol"
    tmin, tmax, h = "altitude_minimale_toit", "altitude_maximale_toit", "hauteur"
    regles = [
        (smax, smin, [smin]), (smin, smax, [smax]),
        (tmax, tmin, [tmin]), (tmin, tmax, [tmax]),
        (h, f"ROUND({tmax} - {smin}, 3)", [tmax, smin]),
        (tmax, f"ROUND({smax} + {h}, 3)", [smax, h]),
        (tmin, f"ROUND({smin} + {h}, 3)", [smin, h]),
        (smax, f"ROUND({tmax} - {h}, 3)", [tmax, h]),
        (smin, f"ROUND({tmin} - {h}, 3)", [tmin, h]),
    ]
    for cible, expr, requis in regles:
        cond = " AND ".join([f"{cible} IS NULL"] + [f"{c} IS NOT NULL" for c in requis])
        lancer(["ogrinfo", "-q", sortie, "-dialect", "SQLite", "-sql",
                f"UPDATE buildings SET {cible} = {expr} WHERE {cond}"], env, True)


def decaler(bornes, d):
    if isinstance(bornes, int):
        return bornes + d
    return [decaler(b, d) for b in bornes]


def surfaces(geom):
    """Itere (anneaux, type semantique) sur une geometrie CityJSON."""
    sem = geom.get("semantics") or {}
    types, valeurs = sem.get("surfaces", []), sem.get("values")

    def parcourir(b, v, profondeur):
        if profondeur == 0:
            yield b, (types[v]["type"] if isinstance(v, int) else None)
        else:
            for i, sb in enumerate(b):
                yield from parcourir(sb, v[i] if isinstance(v, list) else None, profondeur - 1)

    niveaux = {"MultiSurface": 1, "CompositeSurface": 1, "Solid": 2,
               "MultiSolid": 3, "CompositeSolid": 3}
    yield from parcourir(geom["boundaries"], valeurs, niveaux[geom["type"]])


def convertir(dossier_roofer, sortie):
    """CityJSONSeq -> un CityJSON unique + surfaces LoD 2.2 en GeoJSON (L93)."""
    fichiers = sorted(dossier_roofer.rglob("*.city.jsonl"))
    if not fichiers:
        sys.exit("roofer n'a produit aucun fichier CityJSONSeq.")
    cityjson, entites, bilan = None, [], Counter()
    for f in fichiers:
        lignes = f.read_text(encoding="utf-8").splitlines()
        entete = json.loads(lignes[0])
        tr = entete["transform"]
        if cityjson is None:
            cityjson = dict(entete, CityObjects={}, vertices=[])
        base = cityjson["transform"]
        for ligne in lignes[1:]:
            ft = json.loads(ligne)
            sommets = [[v[i] * tr["scale"][i] + tr["translate"][i] for i in range(3)]
                       for v in ft["vertices"]]
            decalage = len(cityjson["vertices"])
            cityjson["vertices"] += [
                [round((p[i] - base["translate"][i]) / base["scale"][i]) for i in range(3)]
                for p in sommets]
            objets = ft["CityObjects"]
            for ident, obj in objets.items():
                parent = objets.get((obj.get("parents") or [ident])[0], obj)
                attributs = parent.get("attributes", {})
                for geom in obj.get("geometry", []):
                    if str(geom.get("lod")) != "2.2":
                        continue
                    bilan["parties"] += 1
                    for anneaux, genre in surfaces(geom):
                        bilan[genre] += 1
                        coords = []
                        for anneau in anneaux:
                            pts = [[round(c, 3) for c in sommets[i]] for i in anneau]
                            coords.append(pts + pts[:1])
                        entites.append({
                            "type": "Feature",
                            "properties": {
                                "cleabs": parent_id(ident, obj),
                                "surface": genre,
                                "usage_1": attributs.get("usage_1"),
                                "hauteur": attributs.get("hauteur"),
                                "rf_success": attributs.get("rf_success"),
                                "rf_roof_type": attributs.get("rf_roof_type"),
                                "rf_rmse_lod22": attributs.get("rf_rmse_lod22"),
                            },
                            "geometry": {"type": "Polygon", "coordinates": coords}})
                for geom in obj.get("geometry", []):
                    geom["boundaries"] = decaler(geom["boundaries"], decalage)
                cityjson["CityObjects"][ident] = obj
    (sortie / "batiments.city.json").write_text(
        json.dumps(cityjson, separators=(",", ":")), encoding="utf-8")
    l93 = sortie / "surfaces_l93.geojson"
    l93.write_text(json.dumps({
        "type": "FeatureCollection",
        "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:EPSG::2154"}},
        "features": entites}), encoding="utf-8")
    bilan["batiments"] = len({e["properties"]["cleabs"] for e in entites})
    return l93, bilan


def parent_id(ident, obj):
    return (obj.get("parents") or [ident])[0]


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--bbox", nargs=4, type=float, required=True,
                   metavar=("XMIN", "YMIN", "XMAX", "YMAX"))
    p.add_argument("--nom", default="calcul")
    p.add_argument("--buffer", type=float, default=10)
    p.add_argument("--jobs", type=int, default=os.cpu_count())
    a = p.parse_args(argv)
    if not (a.bbox[0] < a.bbox[2] and a.bbox[1] < a.bbox[3]):
        sys.exit("--bbox doit verifier xmin < xmax et ymin < ymax")
    if max(a.bbox[2] - a.bbox[0], a.bbox[3] - a.bbox[1]) > 1000.5:
        sys.exit("Zone trop grande : 1000 m de cote au maximum.")
    if not 0 <= a.buffer <= 500:
        sys.exit("--buffer doit etre compris entre 0 et 500")

    env = environnement_qgis(trouver_qgis())
    sortie = RACINE / "sorties" / f"{a.nom}_{datetime.now():%Y%m%d-%H%M%S}"
    sortie.mkdir(parents=True)
    t0 = time.time()

    def etape(texte):
        print(f"[{time.time() - t0:6.1f} s] {texte}", flush=True)

    etape("Emprises BD TOPO")
    bati = sortie / "buildings.gpkg"
    lancer(["ogr2ogr", "-f", "GPKG", "-nomd", bati, WFS, "BDTOPO_V3:batiment",
            "-spat", *a.bbox, "-spat_srs", "EPSG:2154", "-t_srs", "EPSG:2154",
            "-dim", "2", "-nlt", "MULTIPOLYGON", "-nln", "buildings"], env)
    nb, etendue = info_couche(bati, "buildings", env)
    if not nb:
        sys.exit("Aucun batiment dans cette emprise.")
    b = a.buffer
    zone = [etendue[0] - b, etendue[1] - b, etendue[2] + b, etendue[3] + b]

    etape(f"{nb} batiments. Index des dalles LiDAR HD")
    index = sortie / "lidar_tile_index.gpkg"
    lancer(["ogr2ogr", "-f", "GPKG", "-nomd", index, WFS,
            "IGNF_LIDAR-HD_METADONNEE:metadata", "-spat", *zone,
            "-spat_srs", "EPSG:2154", "-t_srs", "EPSG:2154",
            "-select", "url_npl,coordonnees_nw", "-nln", "lidar_tiles"], env)
    if not info_couche(index, "lidar_tiles", env)[0]:
        sys.exit("Pas de LiDAR HD sur cette emprise.")

    pipeline, laz = sortie / "pdal_pipeline.json", sortie / "lidar_subset.laz"
    lancer([sys.executable, DEPOT / "build_pdal_pipeline.py", "--verbose",
            "--tiles", index, "--layer", "lidar_tiles", "--bbox", *zone,
            "--output-pipeline", pipeline, "--laz-output", laz], env)

    etape("Extraction des points LiDAR (PDAL)")
    lancer(["pdal", "pipeline", pipeline], env)

    etape(f"Nuage : {laz.stat().st_size / 1e6:.1f} Mo. Preparation des emprises")
    prets = sortie / "buildings_prepared.gpkg"
    completer_attributs(bati, prets, env)

    etape("Reconstruction (roofer)")
    dossier = sortie / "roofer_output"
    lancer([ROOFER / "bin" / "roofer.exe", "-j", a.jobs,
            "--polygon-source-layer", "buildings", "--srs", "EPSG:2154",
            "--h-terrain-strategy", "buffer_user",
            "--h-terrain-attribute", "altitude_minimale_sol",
            "--h-roof-attribute", "altitude_maximale_toit",
            "--id-attribute", "cleabs", laz, prets, dossier], environnement_roofer())

    etape("Conversion CityJSON, GeoJSON et GeoPackage")
    l93, bilan = convertir(dossier, sortie)
    lancer(["ogr2ogr", "-f", "GeoJSON", "-t_srs", "EPSG:4326",
            "-lco", "COORDINATE_PRECISION=8",
            sortie / "batiments_3d.geojson", l93], env)
    lancer(["ogr2ogr", "-f", "GPKG", "-nln", "surfaces_lod22", "-nlt", "POLYGONZ",
            sortie / "batiments_3d.gpkg", l93], env)
    l93.unlink()
    style = Path(__file__).with_name("batiments_3d.qml")
    if style.exists():  # couleurs et symbologie 3D chargees automatiquement par QGIS
        shutil.copy(style, sortie / style.name)
    etape(f"Termine : {bilan['batiments']} batiments reconstruits sur {nb}, "
          f"{bilan['RoofSurface']} pans de toit, {bilan['WallSurface']} murs")
    print("Resultats :", sortie)
    return sortie


if __name__ == "__main__":
    main()
