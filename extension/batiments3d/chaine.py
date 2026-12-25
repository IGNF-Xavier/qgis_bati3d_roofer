"""Installation de roofer et chaine de calcul (BD TOPO + LiDAR HD + roofer).

Meme chaine que github.com/ignfab/roofer-with-ignf-datasets, avec GDAL et PDAL
fournis par QGIS. Aucune dependance a installer en dehors de roofer.
"""
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import unicodedata
import zipfile
from collections import Counter
from datetime import datetime
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import getproxies

from qgis.core import QgsApplication, QgsProcessingException, QgsProcessingFeedback

from . import build_pdal_pipeline as ignfab
from . import territoires

URL_ROOFER = ("https://github.com/3DBAG/roofer/releases/download/v1.0.0/"
              "roofer-windows-x86_64-v1.0.0.zip")
EMPREINTE = "143413f13f347138dae731b345b8bcdc70f66e3f8bf77da260068f577b40ae7f"
_WFS = "WFS:https://data.geopf.fr/wfs?SERVICE=WFS&VERSION=2.0.0&SRSNAME=EPSG:"


def wfs(epsg):
    return f"{_WFS}{epsg}"


GEOCODAGE = "https://data.geopf.fr/geocodage/search?"
SANS_FENETRE = getattr(subprocess, "CREATE_NO_WINDOW", 0)
COTE_3D = 1000           # m : cote du carre affiche dans la vue 3D de QGIS
COTE_CONFORT = 1000      # m : au-dela, le calcul est long (simple avertissement)
COTE_CALCUL_MAXI = 5000  # m : garde-fou (images limitees a 5000 px, memoire, duree)
COTE_NAVIGATEUR = 2500   # m : au-dela, pas de vue dans le navigateur (page trop lourde)


def estimer(largeur, hauteur):
    """Ordre de grandeur mesure a Saint-Mande (ville dense) : ~8,5 min et ~125 Mo/km2."""
    km2 = largeur * hauteur / 1e6
    return (f"≈ {km2:.1f} km² : comptez environ {max(1, round(km2 * 8.5))} min et "
            f"{round(km2 * 125)} Mo de LiDAR en ville dense.")


def dossier_outils():
    force = os.environ.get("BATIMENTS3D_OUTILS")
    return Path(force) if force else Path(QgsApplication.qgisSettingsDirPath()) / "batiments3d"


def racine_qgis():
    racine = os.environ.get("OSGEO4W_ROOT")
    if not racine:
        raise QgsProcessingException(
            "Cette extension fonctionne avec QGIS pour Windows.")
    return Path(racine)


def geocoder(adresse):
    reponse = json.loads(telecharger(GEOCODAGE + urlencode({"q": adresse, "limit": 1})))
    if not reponse.get("features"):
        raise QgsProcessingException(
            "Adresse introuvable : ajoutez la commune ou le code postal.")
    entite = reponse["features"][0]
    lon, lat = entite["geometry"]["coordinates"][:2]
    return entite["properties"]["label"], lon, lat


def territoire_de(lon, lat):
    t = territoires.a_la_position(lon, lat)
    if t is None:
        raise QgsProcessingException(
            f"Zone hors des territoires pris en charge ({territoires.PRIS_EN_CHARGE}).")
    return t


# --- outils externes ---------------------------------------------------------

def environnement_qgis():
    q = racine_qgis()
    env = dict(os.environ)
    env["PATH"] = os.pathsep.join(
        [str(q / "bin"), str(q / "apps" / "gdal" / "bin"), env.get("PATH", "")])
    env.setdefault("PDAL_DRIVER_PATH", str(q / "apps" / "pdal" / "plugins"))
    env["OGR_WFS_PAGING_ALLOWED"] = "ON"
    env["OGR_WFS_PAGE_SIZE"] = "5000"
    # PDAL lit CURL_CA_BUNDLE comme un dossier : on lui donne le fichier autrement
    env.pop("CURL_CA_BUNDLE", None)
    env["ARBITER_CA_INFO"] = str(q / "bin" / "curl-ca-bundle.crt")
    env["ARBITER_HTTP_TIMEOUT"] = "60"
    proxys = getproxies()
    proxy = proxys.get("https") or proxys.get("http")
    if proxy and not (env.get("HTTPS_PROXY") or env.get("https_proxy")):
        env["HTTPS_PROXY"] = proxy.replace("https://", "http://")
    return env


def environnement_roofer():
    env = dict(os.environ)
    partage = dossier_outils() / "roofer" / "share"
    env.pop("GDAL_DRIVER_PATH", None)
    env["GDAL_DATA"] = str(partage / "gdal")
    env["PROJ_DATA"] = env["PROJ_LIB"] = str(partage / "proj")
    return env


def lancer(cmd, env, feedback, cwd=None, delai=None):
    exe = shutil.which(str(cmd[0]), path=env["PATH"]) or str(cmd[0])
    with tempfile.TemporaryFile() as journal:
        try:
            # roofer ecrit son journal dans le dossier courant : il doit etre inscriptible
            p = subprocess.Popen([exe] + [str(c) for c in cmd[1:]], env=env,
                                 cwd=str(cwd or tempfile.gettempdir()),
                                 stdin=subprocess.DEVNULL, stdout=journal,
                                 stderr=subprocess.STDOUT, creationflags=SANS_FENETRE)
        except OSError as erreur:
            raise QgsProcessingException(f"Impossible de lancer {exe} : {erreur}")
        debut = time.monotonic()
        while p.poll() is None:
            if delai and time.monotonic() - debut > delai:
                p.kill()
                p.wait()
                break
            if feedback.isCanceled():
                p.kill()
                p.wait()
                raise QgsProcessingException("Calcul annulé.")
            time.sleep(0.2)
        journal.seek(0)
        texte = journal.read().decode("utf-8", errors="replace")
    if p.returncode:
        raise QgsProcessingException(
            f"Échec de {Path(exe).name} (code {p.returncode}) :\n{texte[-2000:]}")
    return texte


def telecharger(url, feedback=None):
    """Telechargement par curl, dans un processus a part : QGIS ne peut pas se figer.

    Le reseau interne de QGIS (QgsBlockingNetworkRequest) a bloque l'interface
    sur un poste derriere un proxy : il n'est plus utilise.
    """
    env = environnement_qgis()
    curl = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "curl.exe"
    options = []
    if not curl.exists():  # Windows ancien : curl fourni par QGIS
        curl = racine_qgis() / "bin" / "curl.exe"
        options = ["--cacert", racine_qgis() / "bin" / "curl-ca-bundle.crt"]
    with tempfile.TemporaryDirectory() as dossier:
        cible = Path(dossier) / "reponse"
        try:
            lancer([curl, "--fail", "--location", "--silent", "--show-error",
                    "--connect-timeout", "20", "--max-time", "180", "--retry", "2",
                    "--retry-delay", "3", *options, "--output", cible, url],
                   env, feedback or QgsProcessingFeedback(), delai=600)
        except QgsProcessingException as erreur:
            raise QgsProcessingException(f"Erreur réseau : {erreur}")
        contenu = cible.read_bytes() if cible.exists() else b""
    if not contenu:
        raise QgsProcessingException(
            "Erreur réseau : réponse vide. Vérifiez la connexion et le proxy.")
    return contenu


def installer(feedback):
    env = environnement_qgis()
    for outil in ("ogr2ogr", "ogrinfo", "pdal"):
        if not shutil.which(outil, path=env["PATH"]):
            raise QgsProcessingException(
                f"{outil} est absent de ce QGIS : réinstallez QGIS depuis qgis.org.")
    if "readers.copc" not in lancer(["pdal", "--drivers"], env, feedback):
        raise QgsProcessingException("Le PDAL de ce QGIS ne lit pas le format COPC.")
    dossier = dossier_outils()
    exe = dossier / "roofer" / "bin" / "roofer.exe"
    if not exe.exists():
        archive = dossier / "telechargement" / URL_ROOFER.rsplit("/", 1)[1]
        if not archive.exists():
            feedback.pushInfo("Téléchargement de roofer (13 Mo, github.com)...")
            archive.parent.mkdir(parents=True, exist_ok=True)
            archive.write_bytes(telecharger(URL_ROOFER, feedback))
        if hashlib.sha256(archive.read_bytes()).hexdigest() != EMPREINTE:
            archive.unlink()
            raise QgsProcessingException(
                "Le fichier téléchargé n'est pas le bon : il a été supprimé.")
        with zipfile.ZipFile(archive) as z:
            z.extractall(dossier / "roofer")
    try:
        version = lancer([exe, "--version"], environnement_roofer() | {"PATH": env["PATH"]},
                         feedback)
    except QgsProcessingException as erreur:
        raise QgsProcessingException(
            f"{erreur}\nInstallez « Microsoft Visual C++ Redistributable x64 » : "
            "https://aka.ms/vs/17/release/vc_redist.x64.exe")
    feedback.pushInfo(f"PDAL, GDAL et {version.strip()} disponibles.")


# --- chaine de calcul --------------------------------------------------------

def info_couche(gpkg, couche, env, feedback):
    texte = lancer(["ogrinfo", "-ro", "-so", "-json", gpkg, couche], env, feedback)
    c = json.loads(texte[texte.index("{"):])["layers"][0]
    return c["featureCount"], c["geometryFields"][0].get("extent")


def completer_attributs(source, sortie, env, feedback):
    """Equivalent de set_building_attributes.sh : deduit les altitudes manquantes."""
    lancer(["ogr2ogr", "-f", "GPKG", "-nln", "buildings", sortie, source, "buildings"],
           env, feedback)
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
                f"UPDATE buildings SET {cible} = {expr} WHERE {cond}"], env, feedback)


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
                yield from parcourir(sb, v[i] if isinstance(v, list) else None,
                                     profondeur - 1)

    niveaux = {"MultiSurface": 1, "CompositeSurface": 1, "Solid": 2,
               "MultiSolid": 3, "CompositeSolid": 3}
    yield from parcourir(geom["boundaries"], valeurs, niveaux[geom["type"]])


def convertir(dossier_roofer, sortie, epsg=2154):
    """CityJSONSeq -> un CityJSON unique + surfaces LoD 2.2 en GeoJSON."""
    fichiers = sorted(dossier_roofer.rglob("*.city.jsonl"))
    if not fichiers:
        raise QgsProcessingException("roofer n'a produit aucun fichier CityJSONSeq.")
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
                id_parent = (obj.get("parents") or [ident])[0]
                attributs = objets.get(id_parent, obj).get("attributes", {})
                for geom in obj.get("geometry", []):
                    if str(geom.get("lod")) != "2.2":
                        continue
                    for anneaux, genre in surfaces(geom):
                        bilan[genre] += 1
                        coords = []
                        for anneau in anneaux:
                            pts = [[round(c, 3) for c in sommets[i]] for i in anneau]
                            coords.append(pts + pts[:1])
                        props = {k: attributs.get(k) for k in (
                            "usage_1", "hauteur", "rf_success", "rf_roof_type",
                            "rf_rmse_lod22")}
                        entites.append({
                            "type": "Feature",
                            "properties": {"cleabs": id_parent, "surface": genre, **props},
                            "geometry": {"type": "Polygon", "coordinates": coords}})
                for geom in obj.get("geometry", []):
                    geom["boundaries"] = decaler(geom["boundaries"], decalage)
                cityjson["CityObjects"][ident] = obj
    if not entites:
        raise QgsProcessingException("Aucun bâtiment n'a pu être reconstruit en 3D.")
    (sortie / "batiments.city.json").write_text(
        json.dumps(cityjson, separators=(",", ":")), encoding="utf-8")
    plan = sortie / "surfaces.geojson.tmp"
    plan.write_text(json.dumps({
        "type": "FeatureCollection",
        "crs": {"type": "name", "properties": {"name": f"urn:ogc:def:crs:EPSG::{epsg}"}},
        "features": entites}), encoding="utf-8")
    bilan["batiments"] = len({e["properties"]["cleabs"] for e in entites})
    return plan, bilan


def surfaces_fautives(gpkg, env, feedback):
    """Identifiants (fid) des surfaces du GeoPackage qui feraient fermer QGIS en 3D."""
    python = Path(sys.exec_prefix) / "python.exe"
    env_python = dict(env)
    env_python["PYTHONHOME"] = sys.exec_prefix
    env_python["PYTHONPATH"] = os.pathsep.join(p for p in sys.path if p)
    env_python["QGIS_PREFIX_PATH"] = QgsApplication.prefixPath()
    script = Path(__file__).with_name("verif_triangulation.py")
    journal = gpkg.with_name("triangulation.log")
    depart, fautives = 0, []
    while len(fautives) <= 30:
        journal.unlink(missing_ok=True)
        try:
            lancer([python, script, gpkg, journal, depart], env_python, feedback,
                   delai=180)
            break
        except QgsProcessingException as erreur:
            texte = journal.read_text().strip() if journal.exists() else ""
            if feedback.isCanceled() or not texte.isdigit():
                raise QgsProcessingException(f"Contrôle 3D impossible : {erreur}")
            fautives.append(int(texte))
            depart = fautives[-1] + 1
    else:
        raise QgsProcessingException("Trop de surfaces incompatibles avec la vue 3D.")
    journal.unlink(missing_ok=True)
    return fautives


def ecarter_surfaces_fautives(gpkg, env, feedback):
    """Retire du GeoPackage les surfaces qui feraient fermer QGIS en vue 3D."""
    fautives = surfaces_fautives(gpkg, env, feedback)
    if fautives:
        liste = ",".join(map(str, fautives))
        lancer(["ogrinfo", "-q", gpkg, "-dialect", "SQLite", "-sql",
                f"DELETE FROM surfaces_lod22 WHERE fid IN ({liste})"], env, feedback)
        feedback.pushInfo(
            f"{len(fautives)} surface(s) retirée(s) : elles auraient fait fermer QGIS "
            "en vue 3D.")
    return fautives


_AIDE = "cette option affiche l'aide de roofer puis s'arrête (utilisez « Voir les options »)"
OPTIONS_REFUSEES = {
    "-h": _AIDE, "--help": _AIDE, "-H": _AIDE, "--help-all": _AIDE,
    "-a": "cette option liste les attributs puis s'arrête",
    "--attributes": "cette option liste les attributs puis s'arrête",
    "-v": "cette option affiche la version puis s'arrête",
    "--version": "cette option affiche la version puis s'arrête",
    "--no-lod22": "l'extension a besoin de la géométrie LoD 2.2",
}


def options_supplementaires(texte, config):
    """Arguments de roofer ajoutes par l'utilisateur, controles avant tout telechargement."""
    args = []
    if config:
        chemin = Path(config)
        if not chemin.is_file():
            raise QgsProcessingException(f"Fichier de configuration introuvable : {chemin}")
        args += ["-c", chemin]
    if texte and texte.strip():
        try:
            jetons = shlex.split(texte.strip())
        except ValueError as erreur:
            raise QgsProcessingException(f"Options de roofer illisibles : {erreur}")
        for jeton in jetons:
            if jeton in OPTIONS_REFUSEES:
                raise QgsProcessingException(
                    f"Option « {jeton} » refusée : {OPTIONS_REFUSEES[jeton]}.")
        args += jetons
    return args


def noter_parametres(sortie, commande, options, config, env, feedback):
    """Garde la trace du reglage utilise : version de roofer, options, commande."""
    try:
        version = lancer([commande[0], "--version"], env, feedback).strip()
    except QgsProcessingException:
        version = "inconnue"
    copie = ""
    if config:
        shutil.copy(config, sortie / "roofer_config.toml")
        copie = "  (copie : roofer_config.toml)"
    (sortie / "parametres_roofer.txt").write_text(
        f"Reconstruction : {version}\n"
        f"Date : {datetime.now():%Y-%m-%d %H:%M:%S}\n"
        "Réglage de base : celui du dépôt ignfab/roofer-with-ignf-datasets\n"
        f"Options ajoutées : {options.strip() if options and options.strip() else '(aucune)'}\n"
        f"Fichier de configuration : {config if config else '(aucun)'}{copie}\n\n"
        f"Commande :\n{subprocess.list2cmdline([str(c) for c in commande])}\n",
        encoding="utf-8")


def calculer(bbox, dossier, nom, feedback, avec_ortho=False, avec_routes=False,
             avec_tuiles=False, options_roofer="", config_roofer=None, epsg=2154):
    """bbox dans la projection EPSG:epsg (voir territoires). Renvoie (GeoPackage, GeoJSON)."""
    from . import fond  # importe ici : fond utilise les fonctions de ce module
    supplementaires = options_supplementaires(options_roofer, config_roofer)  # tot : echec rapide
    largeur, hauteur = bbox[2] - bbox[0], bbox[3] - bbox[1]
    if max(largeur, hauteur) > COTE_CALCUL_MAXI + 0.5:  # tolerance d'arrondi
        raise QgsProcessingException(
            f"Zone démesurée ({largeur:.0f} x {hauteur:.0f} m) : garde-fou à "
            f"{COTE_CALCUL_MAXI} m de côté. Rien n'a été téléchargé.")
    if max(largeur, hauteur) > COTE_CONFORT:
        feedback.pushInfo(estimer(largeur, hauteur))
    env = environnement_qgis()
    nom = unicodedata.normalize("NFKD", nom).encode("ascii", "ignore").decode()
    nom = re.sub(r"[^a-z0-9]+", "-", nom.lower()).strip("-")[:40] or "zone"
    sortie = dossier / f"{nom}_{datetime.now():%Y%m%d-%H%M%S}"
    sortie.mkdir(parents=True)
    (sortie / "zone.json").write_text(json.dumps(  # zone demandee, utile pour comparer
        {("bbox_l93" if epsg == 2154 else "bbox"): [round(v, 3) for v in bbox],
         "epsg": epsg, "cote_m": round(max(largeur, hauteur), 1),
         "date": datetime.now().isoformat(timespec="seconds")}), encoding="utf-8")

    def etape(pourcent, texte):
        if feedback.isCanceled():
            raise QgsProcessingException("Calcul annulé.")
        feedback.setProgress(pourcent)
        feedback.pushInfo(texte)

    scr = f"EPSG:{epsg}"
    if epsg != 2154:
        feedback.pushInfo(f"{territoires.par_epsg(epsg).nom} : calcul en {scr}.")
    etape(2, "Téléchargement des emprises BD TOPO...")
    bati = sortie / "buildings.gpkg"
    lancer(["ogr2ogr", "-f", "GPKG", "-nomd", bati, wfs(epsg), "BDTOPO_V3:batiment",
            "-spat", *bbox, "-spat_srs", scr, "-t_srs", scr,
            "-dim", "2", "-nlt", "MULTIPOLYGON", "-nln", "buildings"], env, feedback)
    nb, etendue = info_couche(bati, "buildings", env, feedback)
    if not nb:
        raise QgsProcessingException("Aucun bâtiment dans cette zone.")
    zone = [etendue[0] - 10, etendue[1] - 10, etendue[2] + 10, etendue[3] + 10]

    etape(18, f"{nb} bâtiments. Recherche des dalles LiDAR HD...")
    index = sortie / "lidar_tile_index.gpkg"
    lancer(["ogr2ogr", "-f", "GPKG", "-nomd", index, wfs(epsg),
            "IGNF_LIDAR-HD_METADONNEE:metadata", "-spat", *zone,
            "-spat_srs", scr, "-t_srs", scr,
            "-select", "url_npl,coordonnees_nw", "-nln", "lidar_tiles"], env, feedback)
    if not info_couche(index, "lidar_tiles", env, feedback)[0]:
        raise QgsProcessingException("Pas de LiDAR HD sur cette zone.")
    texte = lancer(["ogrinfo", "-ro", "-geom=NO", "-q", "-json", "-features",
                    index, "lidar_tiles"], env, feedback)
    dalles = ignfab.extract_features(json.loads(texte[texte.index("{"):]))
    try:
        urls = ignfab.collect_copc_urls(dalles)
    except RuntimeError as erreur:
        raise QgsProcessingException(str(erreur))
    laz = sortie / "lidar_subset.laz"
    pipeline = sortie / "pdal_pipeline.json"
    pipeline.write_text(json.dumps(ignfab.build_pipeline(
        urls, ignfab.build_bounds_string(zone), str(laz)), indent=2), encoding="utf-8")

    etape(35, f"Téléchargement des points LiDAR ({len(urls)} dalle(s))...")
    lancer(["pdal", "pipeline", pipeline], env, feedback)

    etape(65, f"Nuage de {laz.stat().st_size / 1e6:.1f} Mo. Préparation...")
    prets = sortie / "buildings_prepared.gpkg"
    completer_attributs(bati, prets, env, feedback)

    etape(70, "Reconstruction 3D (roofer)...")
    roofer = dossier_outils() / "roofer" / "bin" / "roofer.exe"
    dossier_roofer = sortie / "roofer_output"
    env_roofer = environnement_roofer() | {"PATH": env["PATH"]}
    # options de l'utilisateur apres celles du depot IGNfab : elles les remplacent
    commande = [roofer, "-j", os.cpu_count() or 2,
                "--polygon-source-layer", "buildings", "--srs", scr,
                "--h-terrain-strategy", "buffer_user",
                "--h-terrain-attribute", "altitude_minimale_sol",
                "--h-roof-attribute", "altitude_maximale_toit",
                "--id-attribute", "cleabs", *supplementaires, laz, prets, dossier_roofer]
    lancer(commande, env_roofer, feedback, cwd=sortie)
    noter_parametres(sortie, commande, options_roofer, config_roofer, env_roofer, feedback)

    etape(93, "Écriture des résultats...")
    plan, bilan = convertir(dossier_roofer, sortie, epsg)
    from . import cityjson
    cityjson.controler(sortie, feedback)  # leve une erreur si un batiment manque
    gpkg, geojson = sortie / "batiments_3d.gpkg", sortie / "batiments_3d.geojson"
    lancer(["ogr2ogr", "-f", "GPKG", "-nln", "surfaces_lod22", "-nlt", "POLYGONZ",
            gpkg, f"GeoJSON:{plan}"], env, feedback)
    plan.unlink()
    etape(94, "Contrôle de compatibilité avec la vue 3D...")
    ecarter_surfaces_fautives(gpkg, env, feedback)
    # le GeoJSON est tire du GeoPackage controle
    lancer(["ogr2ogr", "-f", "GeoJSON", "-t_srs", "EPSG:4326",
            "-lco", "COORDINATE_PRECISION=8", geojson, gpkg, "surfaces_lod22"],
           env, feedback)
    shutil.copy(Path(__file__).with_name("batiments_3d.qml"), sortie)
    if avec_ortho or avec_routes:
        # zone demandee, elargie aux batiments qui la depassent
        sol = [min(bbox[0], zone[0]), min(bbox[1], zone[1]),
               max(bbox[2], zone[2]), max(bbox[3], zone[3])]
        # un fond en echec ne doit pas faire perdre les batiments deja calcules
        for demande, pourcent, titre, fonction in (
                (True, 95, "Relief du sol (MNT LiDAR HD)", fond.mnt),
                (avec_ortho, 96, "Orthophoto", fond.ortho),
                (avec_routes, 98, "Routes (BD TOPO)", fond.routes)):
            if not demande:
                continue
            etape(pourcent, titre + "...")
            try:
                fonction(sol, sortie, env, feedback, epsg)
            except QgsProcessingException as erreur:
                feedback.reportError(f"{titre} non disponible : {erreur}")
    if avec_tuiles:
        from . import tuiles3d
        etape(99, "3D Tiles...")
        try:
            nt = tuiles3d.convertir(sortie / "batiments.city.json", sortie / "tuiles3d")
            feedback.pushInfo(f"3D Tiles : {nt} tuiles dans {sortie / 'tuiles3d'} (ouvrir tileset.json)")
        except Exception as erreur:  # ne pas perdre les resultats deja calcules
            feedback.reportError(f"3D Tiles non écrits : {erreur}")
    etape(100, f"{bilan['batiments']} bâtiments reconstruits sur {nb}.")
    feedback.pushInfo(f"Résultats : {sortie}")
    return gpkg, geojson
