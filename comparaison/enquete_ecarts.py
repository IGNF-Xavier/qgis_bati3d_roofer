"""Cherche les causes des ecarts entre batiment3d.ign.fr et notre calcul.

A lancer apres comparer_site.py, avec les memes reglages (parametres.toml, memes options) :

    python enquete_ecarts.py
    python enquete_ecarts.py --resultat ..\\sorties\\mon_calcul

Il examine :
  1. nos batiments 3D absents du site : date de creation (BD TOPO plus recente que le site ?),
     position (dans la tuile illisible ?), presence dans les tuiles hors zone ;
  2. les batiments presents seulement sur le site : existent-ils dans la BD TOPO actuelle
     (service WFS), sont-ils dans la zone demandee ?
  3. les gros ecarts de hauteur : hauteur de la BD TOPO, comparee aux deux modeles, et
     qualite de notre reconstruction (densite de points, residu, mode de reconstruction).
Ecrit enquete.md dans le dossier des resultats. Bibliotheque standard uniquement.
"""
import csv
import json
import sqlite3
import statistics
import struct
import sys
import urllib.parse
import urllib.request
from math import cos, radians, sin, sqrt
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import comparer_site as cs  # noqa: E402

WFS = "https://data.geopf.fr/wfs"


def ecef_h(lat, lon, h):
    a, e2 = 6378137.0, 6.69437999014e-3
    n = a / sqrt(1 - e2 * sin(radians(lat)) ** 2)
    return ((n + h) * cos(radians(lat)) * cos(radians(lon)), (n + h) * cos(radians(lat)) * sin(radians(lon)),
            (n * (1 - e2) + h) * sin(radians(lat)))


def proprietes_tuile(c, chemin, noms):
    """Proprietes BD TOPO (chaines ou nombres) de chaque batiment d'une tuile glb."""
    d = (c["site"]["dossier_tuiles"] / chemin).read_bytes()
    lj = struct.unpack_from("<I", d, 12)[0]
    g = json.loads(d[20:20 + lj])
    debut = 20 + lj + 8
    meta = g["extensions"]["EXT_structural_metadata"]
    classe = next(iter(meta["schema"]["classes"].values()))["properties"]
    table = meta["propertyTables"][0]
    n = table["count"]

    def vue(i):
        v = g["bufferViews"][i]
        o = debut + v.get("byteOffset", 0)
        return d[o:o + v["byteLength"]]

    sortie = {}
    for nom in noms:
        p = table["properties"].get(nom)
        if p is None:
            continue
        if classe[nom]["type"] == "STRING":
            offs = struct.unpack("<%dI" % (n + 1), vue(p["stringOffsets"])[:4 * (n + 1)])
            brut = vue(p["values"])
            sortie[nom] = [brut[offs[i]:offs[i + 1]].decode() for i in range(n)]
        else:
            fmt = {"FLOAT32": "f", "FLOAT64": "d", "INT32": "i", "UINT32": "I", "INT16": "h", "UINT16": "H"}.get(
                classe[nom].get("componentType", "FLOAT32"))
            if fmt:
                sortie[nom] = list(struct.unpack("<%d%s" % (n, fmt), vue(p["values"])[:n * struct.calcsize(fmt)]))
    return sortie


def enveloppe_gpkg(blob):
    if blob[:2] != b"GP":
        return None
    flags = blob[3]
    if (flags >> 1) & 7 != 1 or len(blob) < 40:
        return None
    xmin, xmax, ymin, ymax = struct.unpack("<4d" if flags & 1 else ">4d", blob[8:40])
    return xmin, ymin, xmax, ymax


def bdtopo_nous(dossier):
    """Attributs BD TOPO des batiments de notre calcul (buildings.gpkg) et leur emprise."""
    con = sqlite3.connect(Path(dossier) / "buildings.gpkg")
    con.row_factory = sqlite3.Row
    colonne_geom = con.execute("select column_name from gpkg_geometry_columns where table_name='buildings'").fetchone()[0]
    sortie = {}
    for r in con.execute("select * from buildings"):
        d = dict(r)
        d["_bbox"] = enveloppe_gpkg(d.pop(colonne_geom))
        sortie[d["cleabs"]] = d
    return sortie


def tuile_illisible(c, manifeste):
    """Volume englobant (boite 3D Tiles) de chaque tuile illisible, lu dans les index locaux."""
    racine = c["site"]["dossier_tuiles"]
    cherchees = {i["chemin"]: i for i in manifeste["illisibles"]}
    trouvees = {}
    for index in racine.rglob("tileset.json"):
        j = json.loads(index.read_text(encoding="utf-8"))

        def parcours(n):
            uri = (n.get("content") or {}).get("uri", "")
            if uri and not uri.endswith(".json"):
                chemin = (index.parent / uri).resolve().relative_to(racine.resolve()).as_posix()
                if chemin in cherchees and "box" in n.get("boundingVolume", {}):
                    trouvees[chemin] = n["boundingVolume"]["box"]
            for e in n.get("children", []):
                parcours(e)
        parcours(j["root"])
    return trouvees


def dans_boite(boite, p):
    centre, axes = boite[:3], [boite[3:6], boite[6:9], boite[9:12]]
    d = [p[i] - centre[i] for i in range(3)]
    for a in axes:
        t = sum(d[i] * a[i] for i in range(3)) / sum(v * v for v in a)
        if abs(t) > 1:
            return False
    return True


def interroger_wfs(cles):
    """Batiments de la BD TOPO actuelle (service Geoplateforme) pour une liste de cleabs."""
    if not cles:
        return {}
    filtre = "cleabs IN (" + ",".join("'%s'" % k for k in cles) + ")"
    url = WFS + "?" + urllib.parse.urlencode({
        "SERVICE": "WFS", "VERSION": "2.0.0", "REQUEST": "GetFeature", "TYPENAMES": "BDTOPO_V3:batiment",
        "OUTPUTFORMAT": "application/json", "SRSNAME": "EPSG:2154", "CQL_FILTER": filtre})
    with urllib.request.urlopen(url, timeout=90) as r:
        j = json.load(r)
    sortie = {}
    for f in j.get("features", []):
        pts = []

        def aplatir(x):
            if x and isinstance(x[0], (int, float)):
                pts.append(x)
            else:
                for s in x:
                    aplatir(s)
        aplatir(f["geometry"]["coordinates"])
        sortie[f["properties"]["cleabs"]] = {
            "proprietes": f["properties"],
            "bbox": (min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts))}
    return sortie


def intersecte(b, zone):
    return b[0] <= zone[2] and b[2] >= zone[0] and b[1] <= zone[3] and b[3] >= zone[1]


def med(v):
    return statistics.median(v) if v else float("nan")


def main():
    c, _ = cs.lire_parametres(sys.argv[1:])
    dossier = Path(c["notre_calcul"]["resultat"])
    notre = cs.lire_notre(dossier)
    notre["zone"], origine = cs.zone_demandee(c, notre)
    zone = notre["zone"]
    sortie = c["sortie"]["dossier"] / dossier.name
    for f in ("site_mesures.json", "notre_mesures.json", "comparaison.csv", "rapport.json"):
        if not (sortie / f).is_file():
            sys.exit(f"Manquant : {sortie / f}\nLancez d'abord comparer_site.py.")
    site = {b["cleabs"]: b for b in json.loads((sortie / "site_mesures.json").read_text(encoding="utf-8"))["batiments"]}
    nous = {b["cleabs"]: b for b in json.loads((sortie / "notre_mesures.json").read_text(encoding="utf-8"))["batiments"]}
    lignes = list(csv.DictReader(open(sortie / "comparaison.csv", encoding="utf-8-sig"), delimiter=";"))
    manifeste, index = cs.indexer(c)
    bd = bdtopo_nous(dossier)
    # --- dates de la BD TOPO du site : les plus recentes vues dans ses tuiles
    emplacement, dates_site = {}, []
    for chemin, cles in index.items():
        props = proprietes_tuile(c, chemin, ["date_creation", "date_modification"])
        for i, k in enumerate(cles):
            emplacement.setdefault(k, (chemin, i))
        dates_site += [d for d in props.get("date_creation", []) if d]
    date_max_site = max(dates_site) if dates_site else "?"
    tous_site = set(emplacement)
    R = []
    R.append("# Enquete sur les ecarts\n")
    R.append(f"- Calcul : `{dossier.name}` ; zone : {[round(v) for v in zone]} (origine : {origine})")
    R.append(f"- Date de creation la plus recente des batiments des tuiles du site : **{date_max_site}**\n")

    # --- 1. nos batiments 3D absents du site
    absents = sorted(set(nous) - set(site))
    boites = tuile_illisible(c, manifeste)
    R.append(f"## 1. Nos {len(absents)} batiments 3D absents du site\n")
    R.append("| cleabs | nature / usage | cree le | etat | dans les tuiles hors zone ? | dans une tuile illisible ? | notre mode |\n|---|---|---|---|---|---|---|")
    n_recents = n_illisible = n_hors = 0
    for k in absents:
        b = bd.get(k, {})
        lat, lon = cs.l93_vers_wgs84(nous[k]["cx"], nous[k]["cy"])
        p = ecef_h(lat, lon, (nous[k]["zmin"] + nous[k]["zmax"]) / 2)
        dans = [ch for ch, bx in boites.items() if dans_boite(bx, p)]
        recent = (b.get("date_creation") or "") > date_max_site
        n_recents += recent
        n_illisible += bool(dans)
        n_hors += k in tous_site
        mode = notre["attributs"].get(k, {}).get("rf_extrusion_mode", "?")
        R.append(f"| {k} | {b.get('nature', '?')} / {b.get('usage_1', '?')} | {b.get('date_creation', '?')}{' (plus recent que le site)' if recent else ''} | "
                 f"{b.get('etat_de_l_objet', '?')} | {'oui' if k in tous_site else 'non'} | {'oui' if dans else 'non'} | {mode} |")
    R.append(f"\nBilan : {n_recents} plus recents que la BD TOPO du site, {n_illisible} dans une tuile illisible, {n_hors} presents dans les tuiles du site "
             f"mais hors de la zone de mesure.\n")

    # --- 2. batiments presents seulement sur le site
    seuls = sorted(k for k, s in site.items() if k not in nous
                   and zone[0] - 5 <= s["cx"] <= zone[2] + 5 and zone[1] - 5 <= s["cy"] <= zone[3] + 5)
    props_site = {}
    for k in seuls:
        chemin, i = emplacement[k]
        pr = proprietes_tuile(c, chemin, ["nature", "usage_1", "date_creation", "etat_de_l_objet", "hauteur"])
        props_site[k] = {n: v[i] for n, v in pr.items()}
    try:
        wfs = interroger_wfs(seuls)
        wfs_ok = True
    except Exception as erreur:  # reseau : l'enquete continue sans cette partie
        wfs, wfs_ok = {}, False
        R.append(f"(Service WFS injoignable : {erreur})\n")
    R.append(f"## 2. Les {len(seuls)} batiments presents seulement sur le site, dans notre zone\n")
    R.append("| cleabs | nature / usage (site) | hauteur du site (m) | dans la BD TOPO actuelle ? | emprise coupe la zone demandee ? | cree le |\n|---|---|---|---|---|---|")
    n_coupe = n_absent_wfs = 0
    for k in seuls:
        s, w, ps = site[k], wfs.get(k), props_site[k]
        coupe = intersecte(w["bbox"], zone) if w else None
        n_coupe += bool(coupe)
        n_absent_wfs += (w is None and wfs_ok)
        R.append(f"| {k} | {ps.get('nature', '?')} / {ps.get('usage_1', '?')} | {s['zmax'] - s['zmin']:.1f} | "
                 f"{'oui' if w else ('non' if wfs_ok else '?')} | {'oui' if coupe else ('non' if w else '?')} | "
                 f"{(w['proprietes'].get('date_creation') if w else ps.get('date_creation')) or '?'} |")
    R.append(f"\nBilan : {len(seuls) - n_absent_wfs} existent dans la BD TOPO actuelle, dont {n_coupe} dont l'emprise coupe la zone demandee ; "
             f"{n_absent_wfs} n'existent plus dans la BD TOPO actuelle.\n")
    # --- 2b. chez nous sans 3D, present sur le site
    sans_3d = sorted((notre["tous"] - notre["avec_3d"]) & set(site))
    if sans_3d:
        R.append(f"### Chez nous sans 3D, avec un maillage sur le site ({len(sans_3d)})\n")
        for k in sans_3d:
            a = notre["attributs"].get(k, {})
            R.append(f"- {k} : hauteur du maillage du site {site[k]['zmax'] - site[k]['zmin']:.1f} m ; chez nous : mode {a.get('rf_extrusion_mode', '?')}, "
                     f"nuage inutilisable : {a.get('rf_pointcloud_unusable', '?')}, densite de points {a.get('rf_pt_density', '?')}")
        R.append("")

    # --- 3. gros ecarts de hauteur
    for l in lignes:
        for cle in l:
            if cle not in ("cleabs", "rf_roof_type", "rf_extrusion_mode", "rf_pointcloud_unusable"):
                try:
                    l[cle] = float(l[cle])
                except ValueError:
                    pass
    gros = [l for l in lignes if abs(l["d_zmax_m"]) > 1.0]
    reste = [l for l in lignes if abs(l["d_zmax_m"]) <= 1.0]
    R.append(f"## 3. Les {len(gros)} batiments dont le point haut differe de plus de 1 m (sur {len(lignes)} communs)\n")
    R.append("| | ecart > 1 m | autres |\n|---|---|---|")

    def attr(l, cle):
        v = notre["attributs"].get(l["cleabs"], {}).get(cle)
        return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None
    for cle, libelle in (("rf_pt_density", "densite de points chez nous (pts/m²)"), ("rf_rmse_lod22", "residu de notre toit LoD 2.2 (m)"),
                         ("rf_nodata_frac", "part sans donnee dans notre nuage")):
        a = [attr(l, cle) for l in gros if attr(l, cle) is not None]
        b = [attr(l, cle) for l in reste if attr(l, cle) is not None]
        R.append(f"| {libelle} (mediane) | {med(a):.3f} | {med(b):.3f} |")
    R.append(f"| surface de toit mediane (m²) | {med([l['toit_notre_m2'] for l in gros]):.0f} | {med([l['toit_notre_m2'] for l in reste]):.0f} |")
    R.append(f"| nombre de triangles chez nous (mediane) | {med([l['triangles_notre'] for l in gros]):.0f} | {med([l['triangles_notre'] for l in reste]):.0f} |")
    R.append(f"| signe : site plus haut / plus bas que nous | {sum(1 for l in gros if l['d_zmax_m'] > 0)} / {sum(1 for l in gros if l['d_zmax_m'] < 0)} | |\n")
    R.append("Hauteur de la BD TOPO (attribut `hauteur`) comparee aux deux modeles, pour les 15 plus gros ecarts de point haut :\n")
    R.append("| cleabs | BD TOPO (m) | site (m) | nous (m) | le plus proche de la BD TOPO |\n|---|---|---|---|---|")
    # --- donnees structurees, relues par rapport_html.py
    import math
    from collections import Counter
    E = {"zone": zone, "date_max_site": date_max_site, "n_communs": len(lignes), "n_gros": len(gros),
         "tuiles_illisibles": len(manifeste["illisibles"]), "wfs_ok": wfs_ok}
    E["absents"] = []
    for k in absents:
        b = bd.get(k, {})
        E["absents"].append({"cleabs": k, "nature": b.get("nature"), "usage": b.get("usage_1"),
                             "date_creation": b.get("date_creation"),
                             "recent": (b.get("date_creation") or "") > date_max_site,
                             "mode": notre["attributs"].get(k, {}).get("rf_extrusion_mode")})
    E["seuls"] = []
    for k in seuls:
        s, w = site[k], wfs.get(k)
        voisin = min(absents, key=lambda a: math.hypot(nous[a]["cx"] - s["cx"], nous[a]["cy"] - s["cy"])) if absents else None
        E["seuls"].append({
            "cleabs": k, "hauteur_site_m": s["zmax"] - s["zmin"],
            "dans_bd_actuelle": (w is not None) if wfs_ok else None,
            "coupe_zone": intersecte(w["bbox"], zone) if w else None, "voisin_nouveau": voisin,
            "distance_m": math.hypot(nous[voisin]["cx"] - s["cx"], nous[voisin]["cy"] - s["cy"]) if voisin else None,
            "etendue_site_m": s["etendue"], "etendue_voisin_m": nous[voisin]["etendue"] if voisin else None})
    E["sans_3d_site"] = [{"cleabs": k, "hauteur_site_m": site[k]["zmax"] - site[k]["zmin"],
                          "densite": notre["attributs"].get(k, {}).get("rf_pt_density")} for k in sans_3d]
    E["gros"] = {"site_plus_haut": sum(1 for l in gros if l["d_zmax_m"] > 0),
                 "site_plus_bas": sum(1 for l in gros if l["d_zmax_m"] < 0)}
    bas = [l for l in gros if l["d_zmax_m"] < 0 and (bd.get(l["cleabs"]) or {}).get("hauteur") is not None]
    E["gros"]["notre_exces_bdtopo_m"] = med([l["hauteur_notre_m"] - bd[l["cleabs"]]["hauteur"] for l in bas])
    E["gros"]["site_exces_bdtopo_m"] = med([l["hauteur_site_m"] - bd[l["cleabs"]]["hauteur"] for l in bas])
    E["gros"]["n_bas_avec_bdtopo"] = len(bas)
    ds, dn = [], []
    for l in lignes:
        h = (bd.get(l["cleabs"]) or {}).get("hauteur")
        if h is not None:
            ds.append(abs(l["hauteur_site_m"] - h))
            dn.append(abs(l["hauteur_notre_m"] - h))
    E["bdtopo_global"] = {"n": len(ds), "site_mediane_m": med(ds), "notre_mediane_m": med(dn),
                          "site_moins_2m": sum(x <= 2 for x in ds) / len(ds) if ds else None,
                          "notre_moins_2m": sum(x <= 2 for x in dn) / len(dn) if dn else None}
    dalle = lambda l: (int(l["cx_l93"] // 1000), int(math.ceil(l["cy_l93"] / 1000)))
    tout, g = Counter(dalle(l) for l in lignes), Counter(dalle(l) for l in gros)
    E["par_dalle"] = [{"dalle_km": list(d), "batiments": n, "gros_ecarts": g.get(d, 0)} for d, n in sorted(tout.items())]
    E["attributs_gros"] = {}
    for cle in ("rf_pt_density", "rf_rmse_lod22", "rf_nodata_frac"):
        a = [attr(l, cle) for l in gros if attr(l, cle) is not None]
        b2 = [attr(l, cle) for l in reste if attr(l, cle) is not None]
        E["attributs_gros"][cle] = {"gros": med(a), "autres": med(b2)}
    (sortie / "enquete.json").write_text(json.dumps(E, indent=1, ensure_ascii=False), encoding="utf-8")
    proches = {"site": 0, "nous": 0}
    for l in sorted(gros, key=lambda x: abs(x["d_zmax_m"]), reverse=True)[:15]:
        h = (bd.get(l["cleabs"]) or {}).get("hauteur")
        if h is None:
            continue
        ds, dn = abs(l["hauteur_site_m"] - h), abs(l["hauteur_notre_m"] - h)
        gagnant = "site" if ds < dn else "nous"
        proches[gagnant] += 1
        R.append(f"| {l['cleabs']} | {h:.1f} | {l['hauteur_site_m']:.1f} | {l['hauteur_notre_m']:.1f} | {gagnant} |")
    R.append(f"\nBilan : sur ces 15 cas, le site est plus proche de la hauteur BD TOPO {proches['site']} fois, nous {proches['nous']} fois.\n")
    (sortie / "enquete.md").write_text("\n".join(R) + "\n", encoding="utf-8")
    print("\n".join(R))
    print(f"\nEcrit : {sortie / 'enquete.md'}")


if __name__ == "__main__":
    main()
