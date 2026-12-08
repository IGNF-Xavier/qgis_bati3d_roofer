"""Compare les batiments 3D de batiment3d.ign.fr avec ceux de notre calcul.

    python comparer_site.py                      # tout, avec parametres.toml
    python comparer_site.py --resultat ..\\sorties\\mon_calcul
    python comparer_site.py --etapes comparer    # refait seulement le rapport

Etapes (dans l'ordre) :
  telecharger  tuiles du site autour de la zone de notre calcul (copie locale)
  indexer      identifiant (cleabs) de chaque batiment des tuiles
  decoder      Edge/Chrome sans fenetre : decode les maillages (meshopt), mesure chaque
               batiment du site et de notre calcul de la meme facon, fait les captures
  comparer     jointure par cleabs, ecarts, rapport (rapport.md, comparaison.csv, ...)

Tous les reglages sont dans parametres.toml ; chaque reglage important peut etre remplace en
ligne de commande. Uniquement la bibliotheque standard de Python 3.11 ou plus.
"""
import argparse
import csv
import datetime
import functools
import http.server
import json
import mimetypes
import shutil
import statistics
import struct
import subprocess
import sys
import tempfile
import threading
import tomllib
import urllib.error
import urllib.parse
import urllib.request
from math import atan, atan2, cos, copysign, degrees, exp, hypot, log, pi, radians, sin, sqrt, tan
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ICI = Path(__file__).resolve().parent
ETAPES = ["telecharger", "indexer", "decoder", "comparer"]
PROJ_L93 = ("+proj=lcc +lat_1=49 +lat_2=44 +lat_0=46.5 +lon_0=3 +x_0=700000 +y_0=6600000 "
            "+ellps=GRS80 +units=m +no_defs")


# --- parametres -----------------------------------------------------------------------

def lire_parametres(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--config", default=str(ICI / "parametres.toml"), help="fichier de parametres")
    p.add_argument("--resultat", help="dossier de notre calcul (contient batiments.city.json)")
    p.add_argument("--point", nargs=2, type=float, metavar=("LAT", "LON"), help="centre de la zone, WGS84")
    p.add_argument("--etapes", help="liste separee par des virgules parmi : " + ", ".join(ETAPES))
    p.add_argument("--retelecharger", action="store_true", help="retelecharge les tuiles du site")
    p.add_argument("--mode-vertical", choices=["auto", "decalage", "aucun"])
    p.add_argument("--decalage", type=float, help="decalage vertical fixe (m) ajoute au site, avec --mode-vertical decalage")
    p.add_argument("--sortie", help="dossier des resultats")
    p.add_argument("--navigateur", help="chemin de msedge.exe ou chrome.exe")
    p.add_argument("--delai", type=int, help="delai maximal du decodage (s)")
    p.add_argument("--sans-captures", action="store_true", help="pas d'images")
    a = p.parse_args(argv)
    chemin = Path(a.config).resolve()
    with open(chemin, "rb") as f:
        c = tomllib.load(f)
    base = chemin.parent

    def dossier(valeur):
        d = Path(valeur)
        return d if d.is_absolute() else (base / d).resolve()

    c["_base"] = base
    c["notre_calcul"]["resultat"] = dossier(a.resultat or c["notre_calcul"]["resultat"])
    c["site"]["dossier_tuiles"] = dossier(c["site"]["dossier_tuiles"])
    c["sortie"]["dossier"] = dossier(a.sortie or c["sortie"]["dossier"])
    if a.point:
        c["site"]["point"] = list(a.point)
    if a.retelecharger:
        c["site"]["retelecharger"] = True
    if a.mode_vertical:
        c["alignement"]["mode_vertical"] = a.mode_vertical
    if a.decalage is not None:
        c["alignement"]["decalage_m"] = a.decalage
    if a.navigateur:
        c["navigateur"]["chemin"] = a.navigateur
    if a.delai:
        c["navigateur"]["delai_max_s"] = a.delai
    if a.sans_captures:
        c["sortie"]["captures"] = False
    etapes = [e.strip() for e in a.etapes.split(",")] if a.etapes else list(ETAPES)
    inconnues = [e for e in etapes if e not in ETAPES]
    if inconnues:
        p.error("etapes inconnues : " + ", ".join(inconnues))
    return c, etapes


# --- geographie (bibliotheque standard seulement) ------------------------------------------

def l93_vers_wgs84(x, y):
    """Lambert-93 -> (latitude, longitude) en degres (GRS80)."""
    a, f = 6378137.0, 1 / 298.257222101
    e = sqrt(2 * f - f * f)
    phi0, phi1, phi2, lam0 = radians(46.5), radians(44.0), radians(49.0), radians(3.0)
    m = lambda ph: cos(ph) / sqrt(1 - e * e * sin(ph) ** 2)
    t = lambda ph: tan(pi / 4 - ph / 2) / (((1 - e * sin(ph)) / (1 + e * sin(ph))) ** (e / 2))
    n = (log(m(phi1)) - log(m(phi2))) / (log(t(phi1)) - log(t(phi2)))
    F = m(phi1) / (n * t(phi1) ** n)
    rho0 = a * F * t(phi0) ** n
    dx, dy = x - 700000.0, rho0 - (y - 6600000.0)
    rho = hypot(dx, dy)
    lam = atan2(dx, dy) / n + lam0
    tp = (rho / (a * F)) ** (1 / n)
    phi = pi / 2 - 2 * atan(tp)
    for _ in range(12):
        phi = pi / 2 - 2 * atan(tp * ((1 - e * sin(phi)) / (1 + e * sin(phi))) ** (e / 2))
    return degrees(phi), degrees(lam)


def ecef(lat, lon):
    a, e2 = 6378137.0, 6.69437999014e-3
    n = a / sqrt(1 - e2 * sin(radians(lat)) ** 2)
    return (n * cos(radians(lat)) * cos(radians(lon)), n * cos(radians(lat)) * sin(radians(lon)),
            n * (1 - e2) * sin(radians(lat)))


# --- notre CityJSON ---------------------------------------------------------------------

def parcourir(bornes, valeurs, profondeur, types):
    if profondeur == 0:
        yield bornes, (types[valeurs]["type"] if isinstance(valeurs, int) else None)
    else:
        for i, sous in enumerate(bornes):
            yield from parcourir(sous, valeurs[i] if isinstance(valeurs, list) else None,
                                 profondeur - 1, types)


NIVEAUX = {"MultiSurface": 1, "CompositeSurface": 1, "Solid": 2, "MultiSolid": 3, "CompositeSolid": 3}


def lire_notre(dossier):
    """Surfaces LoD 2.2 de notre CityJSON (L93, altitudes IGN69) et liste des batiments."""
    chemin = Path(dossier) / "batiments.city.json"
    if not chemin.is_file():
        sys.exit(f"Introuvable : {chemin}\nIndiquez le dossier d'un calcul de l'extension (--resultat).")
    ville = json.loads(chemin.read_text(encoding="utf-8"))
    ech, org = ville["transform"]["scale"], ville["transform"]["translate"]
    sommets = [[v[i] * ech[i] + org[i] for i in range(3)] for v in ville["vertices"]]
    surfaces, avec_3d, tous, attributs = [], set(), set(), {}
    for ident, obj in ville["CityObjects"].items():
        if obj["type"] == "Building":
            tous.add(ident)
            attributs[ident] = {k: v for k, v in (obj.get("attributes") or {}).items() if k.startswith("rf_")}
        parent = (obj.get("parents") or [ident])[0]
        for g in obj.get("geometry", []):
            if str(g.get("lod")) != "2.2":
                continue
            avec_3d.add(parent)
            sem = g.get("semantics") or {}
            for anneaux, genre in parcourir(g["boundaries"], sem.get("values"), NIVEAUX[g["type"]],
                                            sem.get("surfaces", [])):
                fermes = []
                for a in anneaux:
                    pts = [list(sommets[i]) for i in a]
                    fermes.append(pts + [list(pts[0])])
                surfaces.append({"cleabs": parent, "genre": genre, "anneaux": fermes})
    xs = [p[0] for s in surfaces for a in s["anneaux"] for p in a]
    ys = [p[1] for s in surfaces for a in s["anneaux"] for p in a]
    emprise = [min(xs), min(ys), max(xs), max(ys)]
    return {"surfaces": surfaces, "avec_3d": avec_3d, "tous": tous, "attributs": attributs,
            "emprise": emprise, "version": ville.get("version"),
            "crs": (ville.get("metadata") or {}).get("referenceSystem")}


# --- etape 1 : telechargement -------------------------------------------------------------

def telecharger(c, centre_wgs84):
    sortie = c["site"]["dossier_tuiles"]
    url_racine = c["site"]["url_tileset"]
    base = url_racine.rsplit("/", 1)[0] + "/"
    point = ecef(*centre_wgs84)
    marge = float(c["site"]["marge_m"])
    manifeste = {"point": centre_wgs84, "marge_m": marge, "url": url_racine, "tuiles": [], "illisibles": []}

    def proche(bv):
        if "box" not in bv:
            return True
        b = bv["box"]
        rayon = sqrt(sum(v * v for v in b[3:]))
        return sqrt(sum((b[i] - point[i]) ** 2 for i in range(3))) < rayon + marge

    def lire(url):
        with urllib.request.urlopen(url, timeout=60) as r:
            return r.read()

    def enregistrer(url, contenu):
        chemin = sortie / url[len(base):]
        chemin.parent.mkdir(parents=True, exist_ok=True)
        chemin.write_bytes(contenu)

    def charger(url):
        chemin = sortie / url[len(base):]
        if chemin.is_file() and not c["site"]["retelecharger"]:
            return chemin.read_bytes()
        contenu = lire(url)
        enregistrer(url, contenu)
        return contenu

    def descendre(noeud, url, profondeur):
        if not proche(noeud.get("boundingVolume", {})):
            return
        uri = (noeud.get("content") or {}).get("uri")
        if uri:
            complet = urllib.parse.urljoin(url, uri)
            if uri.split("?")[0].endswith(".json"):
                descendre(json.loads(charger(complet))["root"], complet, profondeur + 1)
            else:
                try:
                    charger(complet)
                    manifeste["tuiles"].append({
                        "chemin": complet[len(base):], "geometricError": noeud.get("geometricError"),
                        "refine": noeud.get("refine"), "enfants": len(noeud.get("children", []))})
                except urllib.error.HTTPError as e:
                    manifeste["illisibles"].append({"chemin": complet[len(base):], "http": e.code})
        for enfant in noeud.get("children", []):
            descendre(enfant, url, profondeur)

    descendre(json.loads(charger(url_racine))["root"], url_racine, 0)
    (sortie / "manifeste.json").write_text(json.dumps(manifeste, indent=1), encoding="utf-8")
    octets = sum(f.stat().st_size for f in sortie.rglob("*") if f.is_file())
    print(f"  tuiles : {len(manifeste['tuiles'])} lisibles, {len(manifeste['illisibles'])} illisibles, "
          f"{octets / 1e6:.1f} Mo dans {sortie}")
    if not manifeste["tuiles"]:
        sys.exit("Aucune tuile du site pres de cette zone (hors couverture ?).")
    return manifeste


# --- etape 2 : identifiants des batiments des tuiles ----------------------------------------

def indexer(c):
    sortie = c["site"]["dossier_tuiles"]
    manifeste = json.loads((sortie / "manifeste.json").read_text(encoding="utf-8"))
    index = {}
    for t in manifeste["tuiles"]:
        d = (sortie / t["chemin"]).read_bytes()
        lj = struct.unpack_from("<I", d, 12)[0]
        g = json.loads(d[20:20 + lj])
        debut = 20 + lj + 8
        meta = g["extensions"]["EXT_structural_metadata"]
        table = meta["propertyTables"][0]
        n = table["count"]
        p = table["properties"]["cleabs"]

        def vue(i):
            v = g["bufferViews"][i]
            o = debut + v.get("byteOffset", 0)
            return d[o:o + v["byteLength"]]

        offs = struct.unpack("<%dI" % (n + 1), vue(p["stringOffsets"])[:4 * (n + 1)])
        brut = vue(p["values"])
        index[t["chemin"]] = [brut[offs[i]:offs[i + 1]].decode() for i in range(n)]
    total = sum(len(v) for v in index.values())
    print(f"  index : {len(index)} tuiles, {total} entites (avec doublons eventuels)")
    return manifeste, index


# --- etape 4 : decodage dans un navigateur sans fenetre -------------------------------------

def trouver_navigateur(c):
    if c["navigateur"]["chemin"]:
        return c["navigateur"]["chemin"]
    import os
    candidats = [
        Path(os.environ.get("ProgramFiles(x86)", "")) / "Microsoft/Edge/Application/msedge.exe",
        Path(os.environ.get("ProgramFiles", "")) / "Microsoft/Edge/Application/msedge.exe",
        Path(os.environ.get("ProgramFiles", "")) / "Google/Chrome/Application/chrome.exe",
        Path(os.environ.get("ProgramFiles(x86)", "")) / "Google/Chrome/Application/chrome.exe"]
    for ch in candidats:
        if ch.is_file():
            return str(ch)
    sys.exit("Edge ou Chrome introuvable : indiquez-le avec --navigateur ou dans parametres.toml.")


class Serveur(http.server.ThreadingHTTPServer):
    def __init__(self, cartes, dossier_sortie):
        super().__init__(("127.0.0.1", 0), Gestionnaire)
        self.cartes = cartes          # prefixe d'URL -> dossier ou fichier
        self.dossier_sortie = dossier_sortie
        self.fini = threading.Event()
        self.etat = ""


class Gestionnaire(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        chemin = urllib.parse.unquote(self.path.split("?")[0])
        fichier = None
        for prefixe, cible in self.server.cartes.items():
            if chemin == prefixe and Path(cible).is_file():
                fichier = Path(cible)
            elif prefixe.endswith("/") and chemin.startswith(prefixe):
                candidat = (Path(cible) / chemin[len(prefixe):]).resolve()
                if Path(cible).resolve() in candidat.parents and candidat.is_file():
                    fichier = candidat
        if fichier is None:
            self.send_error(404)
            return
        donnees = fichier.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", mimetypes.guess_type(fichier.name)[0] or "application/octet-stream")
        self.send_header("Content-Length", str(len(donnees)))
        self.end_headers()
        self.wfile.write(donnees)

    def do_POST(self):
        nom = urllib.parse.unquote(self.path).rsplit("/", 1)[-1]
        corps = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        if nom == "fini":
            self.server.etat = corps.decode()
            self.server.fini.set()
        elif nom == "journal.txt":
            with open(self.server.dossier_sortie / "journal_navigateur.txt", "ab") as f:
                f.write(corps + b"\n")
        elif "/" not in nom and "\\" not in nom:
            (self.server.dossier_sortie / nom).write_bytes(corps)
        self.send_response(200)
        self.send_header("Content-Length", "0")
        self.end_headers()


def decoder(c, manifeste, index, notre, sortie, centre_l93):
    navigateur = trouver_navigateur(c)
    zone = notre["zone"]
    parametres = {
        "proj_l93": PROJ_L93,
        "tuiles": [{"chemin": t["chemin"], "url": "/tuiles/" + t["chemin"]} for t in manifeste["tuiles"]],
        "cleabs_par_tuile": index,
        "captures": bool(c["sortie"]["captures"]),
        "mode_vertical": c["alignement"]["mode_vertical"],
        "decalage_m": float(c["alignement"]["decalage_m"]),
        "centre_l93": centre_l93,
        "zone_l93": zone,
        "trame_m": float(c.get("analyse", {}).get("trame_m", 1.0)),
        "marge_zone_m": float(c["site"]["marge_zone_m"]),
        "distance_camera": max(zone[2] - zone[0], zone[3] - zone[1]) * 1.2,
        "largeur": int(c["navigateur"]["largeur"]), "hauteur": int(c["navigateur"]["hauteur"]),
    }
    (sortie / "parametres_page.json").write_text(json.dumps(parametres), encoding="utf-8")
    (sortie / "notre_surfaces.json").write_text(
        json.dumps({"surfaces": notre["surfaces"]}, separators=(",", ":")), encoding="utf-8")
    for ancien in ("site_mesures.json", "notre_mesures.json", "site_trame.json", "notre_trame.json", "journal_navigateur.txt", "erreur.txt"):
        (sortie / ancien).unlink(missing_ok=True)
    serveur = Serveur({"/decodeur_site.html": ICI / "decodeur_site.html",
                       "/parametres_page.json": sortie / "parametres_page.json",
                       "/notre_surfaces.json": sortie / "notre_surfaces.json",
                       "/tuiles/": c["site"]["dossier_tuiles"]}, sortie)
    fil = threading.Thread(target=serveur.serve_forever, daemon=True)
    fil.start()
    profil = tempfile.mkdtemp(prefix="comparaison_navigateur_")
    commande = [navigateur, "--headless=new", f"--user-data-dir={profil}", "--no-first-run",
                "--no-default-browser-check", "--use-angle=swiftshader", "--enable-unsafe-swiftshader",
                f"--window-size={parametres['largeur']},{parametres['hauteur']}",
                f"http://127.0.0.1:{serveur.server_address[1]}/decodeur_site.html"]
    print(f"  navigateur : {Path(navigateur).name} (decodage de {len(manifeste['tuiles'])} tuiles, "
          f"delai maximal {c['navigateur']['delai_max_s']} s)")
    processus = subprocess.Popen(commande, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        termine = serveur.fini.wait(timeout=float(c["navigateur"]["delai_max_s"]))
    finally:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(processus.pid)],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        serveur.shutdown()
        shutil.rmtree(profil, ignore_errors=True)
    if not termine:
        sys.exit("Delai depasse : le navigateur n'a pas termine. Voir journal_navigateur.txt dans " + str(sortie))
    if serveur.etat != "ok":
        erreur = (sortie / "erreur.txt").read_text(encoding="utf-8") if (sortie / "erreur.txt").exists() else "?"
        sys.exit("Le decodage a echoue dans le navigateur :\n" + erreur[:1500])
    print("  decodage termine")


# --- etape 5 : comparaison ---------------------------------------------------------------------

def mediane(valeurs):
    return statistics.median(valeurs) if valeurs else float("nan")


def quantile(valeurs, q):
    if not valeurs:
        return float("nan")
    v = sorted(valeurs)
    k = (len(v) - 1) * q
    i = int(k)
    return v[i] + (v[min(i + 1, len(v) - 1)] - v[i]) * (k - i)


def resume(valeurs, seuils, signe_absolu=True):
    absolus = [abs(x) for x in valeurs]
    return {"n": len(valeurs), "mediane": mediane(valeurs), "moyenne": statistics.fmean(valeurs) if valeurs else float("nan"),
            "p05": quantile(valeurs, 0.05), "p95": quantile(valeurs, 0.95),
            "abs_mediane": mediane(absolus), "abs_p95": quantile(absolus, 0.95),
            "rmse": sqrt(statistics.fmean([x * x for x in valeurs])) if valeurs else float("nan"),
            "dans": {str(s): (sum(1 for a in absolus if a <= s) / len(absolus) if absolus else float("nan"))
                     for s in seuils}}


def emprises(c, notre, sortie, site, nous, seulement_site):
    """Compare les emprises au sol (projection de tous les triangles) sans passer par les identifiants.

    Une emprise decoupee en deux ou deux emprises fusionnees changent d'identifiant mais pas de
    geometrie : ici on regarde ce qui est couvert, pas comment c'est nomme.
    """
    fichier_site, fichier_notre = sortie / "site_trame.json", sortie / "notre_trame.json"
    if not (fichier_site.is_file() and fichier_notre.is_file()):
        return None
    S = json.loads(fichier_site.read_text(encoding="utf-8"))
    N = json.loads(fichier_notre.read_text(encoding="utf-8"))
    W, pas, (ox, oy) = S["largeur"], S["pas"], S["origine"]
    zx0, zy0, zx1, zy1 = notre["zone"]
    surf = pas * pas
    a = c.get("analyse", {})
    seuil_meme, seuil_part = float(a.get("seuil_meme_emprise", 0.9)), float(a.get("seuil_partielle", 0.2))

    def dans_zone(i):
        x, y = ox + (i % W + 0.5) * pas, oy + (i // W + 0.5) * pas
        return zx0 <= x <= zx1 and zy0 <= y <= zy1

    cell_site = {k: set(v) for k, v in S["batiments"].items()}
    cell_nous = {k: set(v) for k, v in N["batiments"].items()}
    union_site = set().union(*cell_site.values()) if cell_site else set()
    union_nous = set().union(*cell_nous.values()) if cell_nous else set()
    zs, zn = {i for i in union_site if dans_zone(i)}, {i for i in union_nous if dans_zone(i)}
    commune = zs & zn
    glob = {"site_m2": len(zs) * surf, "notre_m2": len(zn) * surf, "commune_m2": len(commune) * surf,
            "seulement_site_m2": len(zs - zn) * surf, "seulement_notre_m2": len(zn - zs) * surf,
            "iou": len(commune) / len(zs | zn) if (zs | zn) else float("nan")}
    communs = sorted(set(cell_site) & set(cell_nous))
    ious = sorted(((len(cell_site[k] & cell_nous[k]) / len(cell_site[k] | cell_nous[k]), k) for k in communs
                   if cell_site[k] | cell_nous[k]))
    par_batiment = {"n": len(ious), "iou_mediane": mediane([v for v, _ in ious]),
                    "part_iou_90": sum(1 for v, _ in ious if v >= 0.9) / len(ious) if ious else float("nan"),
                    "part_iou_80": sum(1 for v, _ in ious if v >= 0.8) / len(ious) if ious else float("nan"),
                    "plus_faibles": [{"cleabs": k, "iou": v} for v, k in ious[:10]]}

    def etudier(cles, propres, autres, union_autres):
        sortie_l = []
        for k in cles:
            A = propres.get(k, set())
            if not A:
                continue
            couvert = len(A & union_autres) / len(A)
            voisins = []
            for j, B in autres.items():
                inter = len(A & B)
                if inter and inter / len(A) >= 0.05:
                    voisins.append((j, inter / len(A), inter / len(B)))
            voisins.sort(key=lambda v: -v[1])
            classe = "meme_emprise" if couvert >= seuil_meme else ("partielle" if couvert >= seuil_part else "aucun_equivalent")
            sortie_l.append({"cleabs": k, "surface_m2": len(A) * surf, "couvert_par_l_autre": couvert, "classe": classe,
                             "voisins": [{"cleabs": j, "part_de_lui": p1, "part_de_l_autre": p2} for j, p1, p2 in voisins[:4]]})
        return sortie_l

    absents = sorted(set(nous) - set(site))
    nos_absents = etudier(absents, cell_nous, cell_site, union_site)
    sites_seuls = etudier(seulement_site, cell_site, cell_nous, union_nous)
    ga = set().union(*(cell_nous[k] for k in absents if k in cell_nous)) if absents else set()
    gs = set().union(*(cell_site[k] for k in seulement_site if k in cell_site)) if seulement_site else set()
    ga, gs = {i for i in ga if dans_zone(i)}, {i for i in gs if dans_zone(i)}
    groupes = {"nos_absents_m2": len(ga) * surf, "sites_seuls_m2": len(gs) * surf,
               "recouvrement_iou": len(ga & gs) / len(ga | gs) if (ga | gs) else float("nan"),
               "nos_absents_couverts_par_le_site": len(ga & union_site) / len(ga) if ga else float("nan"),
               "sites_seuls_couverts_par_nous": len(gs & union_nous) / len(gs) if gs else float("nan")}
    def compte(lignes_):
        return {k: sum(1 for l in lignes_ if l["classe"] == k) for k in ("meme_emprise", "partielle", "aucun_equivalent")}
    return {"pas": pas, "global": glob, "par_batiment": par_batiment, "groupes": groupes,
            "nos_absents": nos_absents, "sites_seuls": sites_seuls,
            "classes_nos_absents": compte(nos_absents), "classes_sites_seuls": compte(sites_seuls)}


def comparer(c, notre, manifeste, sortie, nb_doublons):
    site = {b["cleabs"]: b for b in json.loads((sortie / "site_mesures.json").read_text(encoding="utf-8"))["batiments"]}
    nous = {b["cleabs"]: b for b in json.loads((sortie / "notre_mesures.json").read_text(encoding="utf-8"))["batiments"]}
    communs = sorted(set(site) & set(nous))
    mode = c["alignement"]["mode_vertical"]
    if mode == "auto":
        decalage = mediane([site[k]["zmin"] - nous[k]["zmin"] for k in communs])
    elif mode == "decalage":
        decalage = float(c["alignement"]["decalage_m"])
    else:
        decalage = 0.0
    ecarts_m = c["seuils"]["ecarts_m"]
    ecarts_rel = c["seuils"]["ecarts_relatifs"]
    lignes = []
    for k in communs:
        s, n = site[k], nous[k]
        rel = lambda a, b: (a - b) / b if b else float("nan")
        lignes.append({
            "cleabs": k,
            "d_zmax_m": (s["zmax"] - decalage) - n["zmax"],
            "d_zmin_m": (s["zmin"] - decalage) - n["zmin"],
            "hauteur_site_m": s["zmax"] - s["zmin"], "hauteur_notre_m": n["zmax"] - n["zmin"],
            "toit_site_m2": s["toit_m2"], "toit_notre_m2": n["toit_m2"], "d_toit_rel": rel(s["toit_m2"], n["toit_m2"]),
            "volume_site_m3": s["volume_m3"], "volume_notre_m3": n["volume_m3"], "d_volume_rel": rel(s["volume_m3"], n["volume_m3"]),
            "murs_site_m2": s["murs_m2"], "murs_notre_m2": n["murs_m2"], "d_murs_rel": rel(s["murs_m2"], n["murs_m2"]),
            "triangles_site": s["triangles"], "triangles_notre": n["triangles"],
            "cx_l93": n["cx"], "cy_l93": n["cy"]})
        for cle in ("rf_roof_type", "rf_extrusion_mode", "rf_rmse_lod22", "rf_pointcloud_unusable", "rf_pt_density"):
            v = notre["attributs"].get(k, {}).get(cle)
            lignes[-1][cle] = "" if v is None else (round(v, 3) if isinstance(v, float) else v)
    for l in lignes:
        l["d_hauteur_m"] = l["hauteur_site_m"] - l["hauteur_notre_m"]
        hs = l["volume_site_m3"] / l["toit_site_m2"] if l["toit_site_m2"] else float("nan")
        hn = l["volume_notre_m3"] / l["toit_notre_m2"] if l["toit_notre_m2"] else float("nan")
        l["hauteur_moyenne_site_m"], l["hauteur_moyenne_notre_m"] = hs, hn
        l["d_hauteur_moyenne_m"] = hs - hn
    xmin, ymin, xmax, ymax = notre["zone"]
    tol = float(c["seuils"]["tolerance_zone_m"])
    seulement_site = [k for k, s in site.items()
                      if k not in nous and xmin - tol <= s["cx"] <= xmax + tol and ymin - tol <= s["cy"] <= ymax + tol]
    sans_3d = notre["tous"] - notre["avec_3d"]
    stats = {
        "d_zmax_m": resume([l["d_zmax_m"] for l in lignes], ecarts_m),
        "d_zmin_m": resume([l["d_zmin_m"] for l in lignes], ecarts_m),
        "d_hauteur_m": resume([l["d_hauteur_m"] for l in lignes], ecarts_m),
        "d_hauteur_moyenne_m": resume([l["d_hauteur_moyenne_m"] for l in lignes if l["d_hauteur_moyenne_m"] == l["d_hauteur_moyenne_m"]], ecarts_m),
        "d_toit_rel": resume([l["d_toit_rel"] for l in lignes if l["d_toit_rel"] == l["d_toit_rel"]], ecarts_rel),
        "d_volume_rel": resume([l["d_volume_rel"] for l in lignes if l["d_volume_rel"] == l["d_volume_rel"]], ecarts_rel),
        "d_murs_rel": resume([l["d_murs_rel"] for l in lignes if l["d_murs_rel"] == l["d_murs_rel"]], ecarts_rel),
    }
    couverture = {
        "nos_batiments": len(notre["tous"]), "nos_batiments_en_3d": len(notre["avec_3d"]),
        "nos_batiments_sans_3d": len(sans_3d),
        "communs": len(communs),
        "nos_3d_absents_du_site": len(set(nous) - set(site)),
        "nos_sans_3d_presents_sur_le_site": len(sans_3d & set(site)),
        "seulement_sur_le_site_dans_la_zone": len(seulement_site),
        "batiments_du_site_lus": len(site), "doublons_entre_tuiles": nb_doublons,
        "tuiles_illisibles": len(manifeste["illisibles"])}
    par_mode = {}
    for l in lignes:
        par_mode.setdefault(str(l.get("rf_extrusion_mode") or "(inconnu)"), []).append(abs(l["d_zmax_m"]))
    par_mode = {m: {"n": len(v), "abs_mediane_m": mediane(v), "part_a_moins_de_1m": sum(1 for x in v if x <= 1.0) / len(v)}
                for m, v in sorted(par_mode.items())}
    cle_tri = {"point_haut": "d_zmax_m", "hauteur_moyenne": "d_hauteur_moyenne_m"}[c["seuils"]["classement_pires"]]
    pires = sorted((l for l in lignes if l[cle_tri] == l[cle_tri]), key=lambda l: abs(l[cle_tri]),
                   reverse=True)[:int(c["seuils"]["nombre_pires"])]
    resultats = {"decalage_vertical_m": decalage, "mode_vertical": mode, "couverture": couverture, "emprises": emprises(c, notre, sortie, site, nous, seulement_site),
                 "classement_pires": c["seuils"]["classement_pires"], "statistiques": stats, "selon_mode_notre_reconstruction": par_mode, "pires": pires, "seulement_site": sorted(seulement_site)[:200]}
    (sortie / "rapport.json").write_text(json.dumps(resultats, indent=1, ensure_ascii=False), encoding="utf-8")
    with open(sortie / "comparaison.csv", "w", newline="", encoding="utf-8-sig") as f:
        if lignes:
            w = csv.DictWriter(f, fieldnames=list(lignes[0]), delimiter=";")
            w.writeheader()
            for l in lignes:
                w.writerow({k: (f"{v:.4f}" if isinstance(v, float) else v) for k, v in l.items()})
    return resultats, lignes


def pct(x):
    return "n/d" if x != x else f"{100 * x:.0f} %"


def ligne_stat(nom, s, unite, seuils, relatif=False):
    f = (lambda v: f"{100 * v:+.1f} %") if relatif else (lambda v: f"{v:+.2f} {unite}")
    dans = " ; ".join(f"≤ {(str(int(float(k) * 100)) + ' %') if relatif else (k + ' m')} : {pct(v)}" for k, v in s["dans"].items())
    return f"| {nom} | {s['n']} | {f(s['mediane'])} | {f(s['p05'])} à {f(s['p95'])} | {dans} |"


def rapport(c, resultats, lignes, notre, sortie, centre_wgs84, etapes_duree):
    cv, st = resultats["couverture"], resultats["statistiques"]
    r = []
    r.append("# Comparaison : batiment3d.ign.fr et notre reconstruction\n")
    r.append(f"- Date : {datetime.datetime.now():%Y-%m-%d %H:%M}")
    r.append(f"- Notre calcul : `{c['notre_calcul']['resultat']}`")
    r.append(f"- Zone de comparaison : {[round(v) for v in notre['zone']]} (Lambert-93), origine : {notre['origine_zone']}")
    r.append(f"- Centre de la zone (WGS84) : {centre_wgs84[0]:.5f}, {centre_wgs84[1]:.5f}, tuiles du site dans un rayon de {c['site']['marge_m']} m")
    r.append(f"- Altitudes : mode « {resultats['mode_vertical']} », decalage applique au site : {resultats['decalage_vertical_m']:+.2f} m "
             "(la mediane des ecarts de point bas ; proche de 0 : le site utilise les memes altitudes que nous)\n")
    r.append("## 1. Couverture\n")
    r.append("| | nombre |\n|---|---|")
    for libelle, cle in [("Nos batiments BD TOPO dans le CityJSON", "nos_batiments"), ("dont reconstruits en 3D", "nos_batiments_en_3d"),
                         ("dont sans 3D (emprise seule)", "nos_batiments_sans_3d"), ("Batiments communs aux deux (3D des deux cotes)", "communs"),
                         ("Notre 3D absente du site", "nos_3d_absents_du_site"),
                         ("Chez nous sans 3D, mais present sur le site", "nos_sans_3d_presents_sur_le_site"),
                         ("Seulement sur le site, dans notre zone", "seulement_sur_le_site_dans_la_zone"),
                         ("Batiments lus dans les tuiles du site", "batiments_du_site_lus"),
                         ("Batiments presents dans plusieurs tuiles du site", "doublons_entre_tuiles"),
                         ("Tuiles du site illisibles (erreur HTTP)", "tuiles_illisibles")]:
        r.append(f"| {libelle} | {cv[cle]} |")
    r.append("\n## 2. Ecarts sur les batiments communs (site moins nous)\n")
    r.append("| mesure | batiments | mediane | 90 % des cas entre | proportion d'ecarts |\n|---|---|---|---|---|")
    r.append(ligne_stat("point haut (m)", st["d_zmax_m"], "m", c["seuils"]["ecarts_m"]))
    r.append(ligne_stat("point bas (m)", st["d_zmin_m"], "m", c["seuils"]["ecarts_m"]))
    r.append(ligne_stat("hauteur totale (m)", st["d_hauteur_m"], "m", c["seuils"]["ecarts_m"]))
    r.append(ligne_stat("hauteur moyenne du toit = volume / surface (m)", st["d_hauteur_moyenne_m"], "m", c["seuils"]["ecarts_m"]))
    r.append(ligne_stat("surface de toit projetee", st["d_toit_rel"], "", c["seuils"]["ecarts_relatifs"], True))
    r.append(ligne_stat("volume sous le toit", st["d_volume_rel"], "", c["seuils"]["ecarts_relatifs"], True))
    r.append(ligne_stat("surface de murs", st["d_murs_rel"], "", c["seuils"]["ecarts_relatifs"], True))
    r.append("\nDefinitions (identiques des deux cotes) : point haut / bas = altitude maximale / minimale du batiment ; surface de toit = somme des "
             "surfaces projetees des faces du toit (chez nous : faces etiquetees « toit » ; sur le site, sans etiquette : faces tournees vers le haut, le jeu le plus haut) ; volume = somme(surface projetee x (altitude moyenne de la face - point bas)) sur le toit ; "
             "murs = surface des faces presque verticales. Les ecarts relatifs sont (site - nous) / nous.\n")
    r.append("\n### Ecart de point haut selon le mode de reconstruction chez nous (attribut rf_extrusion_mode de roofer)\n")
    r.append("| mode | batiments | ecart absolu median (m) | part a moins de 1 m |\n|---|---|---|---|")
    for mode, v in resultats["selon_mode_notre_reconstruction"].items():
        r.append(f"| {mode} | {v['n']} | {v['abs_mediane_m']:.2f} | {pct(v['part_a_moins_de_1m'])} |")
    r.append(f"\n## 3. Les {len(resultats['pires'])} batiments les plus eloignes ({ {'point_haut': 'ecart de point haut', 'hauteur_moyenne': 'ecart de hauteur moyenne du toit'}[resultats['classement_pires']] })\n")
    r.append("| cleabs | ecart point haut (m) / hauteur moyenne (m) | toit site / notre (m²) | volume site / notre (m³) | chez nous : mode / type de toit |\n|---|---|---|---|---|")
    for l in resultats["pires"]:
        r.append(f"| {l['cleabs']} | {l['d_zmax_m']:+.2f} / {l['d_hauteur_moyenne_m']:+.2f} | {l['toit_site_m2']:.0f} / {l['toit_notre_m2']:.0f} | {l['volume_site_m3']:.0f} / {l['volume_notre_m3']:.0f} | {l.get('rf_extrusion_mode') or '?'} / {l.get('rf_roof_type') or '?'} |")
    emp = resultats.get("emprises")
    if emp:
        g, gr, pb = emp["global"], emp["groupes"], emp["par_batiment"]
        r.append("\n## 3b. Emprises au sol (comparaison geometrique, sans les identifiants)\n")
        r.append(f"- Surface couverte dans la zone (cellules de {emp['pas']:g} m) : site {g['site_m2']:.0f} m², nous {g['notre_m2']:.0f} m², commune aux deux "
                 f"{g['commune_m2']:.0f} m² (recouvrement {pct(g['iou'])}) ; seulement sur le site {g['seulement_site_m2']:.0f} m², seulement chez nous {g['seulement_notre_m2']:.0f} m².")
        r.append(f"- Batiments communs par identifiant : recouvrement median {pct(pb['iou_mediane'])}, au moins 90 % pour {pct(pb['part_iou_90'])}, au moins 80 % pour {pct(pb['part_iou_80'])}.")
        r.append(f"- Nos batiments 3D absents du site (par identifiant) : {emp['classes_nos_absents']['meme_emprise']} ont leur emprise couverte a 90 % ou plus par le site, "
                 f"{emp['classes_nos_absents']['partielle']} en partie, {emp['classes_nos_absents']['aucun_equivalent']} sans equivalent.")
        r.append(f"- Batiments seulement sur le site : {emp['classes_sites_seuls']['meme_emprise']} couverts a 90 % ou plus par nos batiments, "
                 f"{emp['classes_sites_seuls']['partielle']} en partie, {emp['classes_sites_seuls']['aucun_equivalent']} sans equivalent.")
        r.append(f"- Les deux groupes superposes : recouvrement {pct(gr['recouvrement_iou'])} ({gr['nos_absents_m2']:.0f} m² d'un cote, {gr['sites_seuls_m2']:.0f} m² de l'autre).")
    r.append("\n## 4. Pour lire ces chiffres\n")
    r.append("- Un ecart n'est pas une erreur de l'un ou de l'autre : la version de l'outil, ses reglages, le millesime du LiDAR et celui de la BD TOPO "
             "peuvent differer, et ceux du site ne sont pas publies.")
    r.append("- Verifier d'abord la couverture (section 1), puis le decalage vertical : un decalage de plusieurs dizaines de metres signalerait des altitudes "
             "ellipsoidales d'un cote et IGN69 de l'autre, a expliquer avant d'interpreter les hauteurs.")
    r.append("- Le point haut est sensible aux pointes isolees (une seule face tres haute) ; la hauteur moyenne du toit (volume / surface) ne l'est pas : "
             "comparer les deux avant de conclure a une vraie difference de forme.")
    r.append("- Les surfaces et volumes sont calcules en Lambert-93 sur les deux modeles ; les murs et les volumes des maillages du site dependent de la facon "
             "dont ils sont fermes.")
    r.append("- Fichiers : `comparaison.csv` (un batiment par ligne, pour QGIS ou un tableur), `rapport.json`, et les captures `site.png`, `notre.png`, "
             "`superposition.png` (site en bleu transparent, notre calcul en rouge).")
    (sortie / "rapport.md").write_text("\n".join(r) + "\n", encoding="utf-8")


# --- orchestration -----------------------------------------------------------------------

def zone_demandee(c, notre):
    """Zone de la demande : parametre zone_l93, sinon zone.json du calcul, sinon emprise du CityJSON."""
    if c["notre_calcul"].get("zone_l93"):
        return [float(v) for v in c["notre_calcul"]["zone_l93"]], "parametres.toml"
    fichier = Path(c["notre_calcul"]["resultat"]) / "zone.json"
    if fichier.is_file():
        return json.loads(fichier.read_text(encoding="utf-8"))["bbox_l93"], "zone.json du calcul"
    return notre["emprise"], "emprise du CityJSON (les batiments a cheval depassent la zone demandee)"


def main(argv=None):
    c, etapes = lire_parametres(argv)
    notre = lire_notre(c["notre_calcul"]["resultat"])
    notre["zone"], notre["origine_zone"] = zone_demandee(c, notre)
    x0, y0, x1, y1 = notre["zone"]
    centre_l93 = [(x0 + x1) / 2, (y0 + y1) / 2]
    centre_wgs84 = list(c["site"]["point"]) if c["site"]["point"] else list(l93_vers_wgs84(*centre_l93))
    nom = Path(c["notre_calcul"]["resultat"]).name
    sortie = c["sortie"]["dossier"] / nom
    sortie.mkdir(parents=True, exist_ok=True)
    print(f"Notre calcul : {nom} ({len(notre['avec_3d'])} batiments en 3D) | centre WGS84 {centre_wgs84[0]:.5f}, {centre_wgs84[1]:.5f}")
    print(f"Resultats dans : {sortie}")
    manifeste = index = None
    if "telecharger" in etapes:
        print("[1] telechargement des tuiles du site")
        manifeste = telecharger(c, centre_wgs84)
    if "indexer" in etapes or "decoder" in etapes or "comparer" in etapes:
        manifeste_chemin = c["site"]["dossier_tuiles"] / "manifeste.json"
        if not manifeste_chemin.is_file():
            sys.exit("Pas de tuiles locales : lancez d'abord l'etape « telecharger ».")
        print("[2] identifiants des batiments des tuiles")
        manifeste, index = indexer(c)
    if "decoder" in etapes:
        print("[4] decodage et mesures (navigateur sans fenetre)")
        decoder(c, manifeste, index, notre, sortie, centre_l93)
    if "comparer" in etapes:
        print("[5] comparaison et rapport")
        mesures_site = json.loads((sortie / "site_mesures.json").read_text(encoding="utf-8"))
        resultats, lignes = comparer(c, notre, manifeste, sortie, len(mesures_site.get("doublons", [])))
        rapport(c, resultats, lignes, notre, sortie, centre_wgs84, None)
        cv = resultats["couverture"]
        print(f"  communs : {cv['communs']} | decalage vertical : {resultats['decalage_vertical_m']:+.2f} m | rapport : {sortie / 'rapport.md'}")


if __name__ == "__main__":
    main()
