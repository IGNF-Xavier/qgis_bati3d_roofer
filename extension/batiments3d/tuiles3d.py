"""CityJSON (roofer) -> 3D Tiles 1.1 (glTF 2.0 non compresse), sans dependance externe.

Principe : les coordonnees sont gardees en metres locaux autour du centre de la zone ; la
transformation de la racine du tileset les place sur le globe (repere ECEF, EPSG:4978).
Projection -> longitude/latitude : conique conforme pour le Lambert-93, UTM pour l'outre-mer (voir territoires).
Deux niveaux : tuiles larges en LoD 1 (blocs) qui sont remplacees par les tuiles detaillees LoD 2.2 en
s'approchant. Attributs par batiment (cleabs) : extensions EXT_mesh_features / EXT_structural_metadata.
Pas de compression. Altitudes du referentiel local (IGN69 en metropole) gardees telles quelles (comme le site
batiment3d.ign.fr) ; parametre decalage_z (m) pour les convertir en altitudes ellipsoidales si besoin.
"""
import json
import math
import struct
import zlib
from pathlib import Path

try:
    from . import territoires
except ImportError:  # module lance seul, hors de l'extension
    import territoires

A, F = 6378137.0, 1 / 298.257222101          # GRS80
E2 = F * (2 - F)
E = math.sqrt(E2)
PHI0, PHI1, PHI2, LAM0 = map(math.radians, (46.5, 44.0, 49.0, 3.0))
X0, Y0 = 700000.0, 6600000.0


def _m(phi):
    return math.cos(phi) / math.sqrt(1 - E2 * math.sin(phi) ** 2)


def _t(phi):
    s = E * math.sin(phi)
    return math.tan(math.pi / 4 - phi / 2) / ((1 - s) / (1 + s)) ** (E / 2)


_N = (math.log(_m(PHI1)) - math.log(_m(PHI2))) / (math.log(_t(PHI1)) - math.log(_t(PHI2)))
_G = _m(PHI1) / (_N * _t(PHI1) ** _N)
_R0 = A * _G * _t(PHI0) ** _N


def l93_vers_geo(x, y):
    """Lambert-93 -> (longitude, latitude) en radians, plus convergence et facteur d'echelle."""
    dx, dy = x - X0, _R0 - (y - Y0)
    rho = math.copysign(math.hypot(dx, dy), _N)
    theta = math.atan2(dx, dy)
    t = (rho / (A * _G)) ** (1 / _N)
    phi = math.pi / 2 - 2 * math.atan(t)
    for _ in range(12):
        s = E * math.sin(phi)
        phi = math.pi / 2 - 2 * math.atan(t * ((1 - s) / (1 + s)) ** (E / 2))
    k = rho * _N / (A * _m(phi))
    return theta / _N + LAM0, phi, theta, k


def geo_vers_ecef(lon, lat, h=0.0):
    n = A / math.sqrt(1 - E2 * math.sin(lat) ** 2)
    return ((n + h) * math.cos(lat) * math.cos(lon), (n + h) * math.cos(lat) * math.sin(lon),
            (n * (1 - E2) + h) * math.sin(lat))


def _normale(pts):
    nx = ny = nz = 0.0
    for i in range(len(pts)):
        a, b = pts[i], pts[(i + 1) % len(pts)]
        nx += (a[1] - b[1]) * (a[2] + b[2]); ny += (a[2] - b[2]) * (a[0] + b[0]); nz += (a[0] - b[0]) * (a[1] + b[1])
    return nx, ny, nz


def _aire2(p):
    return sum(p[i][0] * p[(i + 1) % len(p)][1] - p[(i + 1) % len(p)][0] * p[i][1] for i in range(len(p))) / 2


def _dans(p, a, b, c):
    def s(u, v, w): return (u[0] - w[0]) * (v[1] - w[1]) - (v[0] - w[0]) * (u[1] - w[1])
    d1, d2, d3 = s(p, a, b), s(p, b, c), s(p, c, a)
    return not ((d1 < 0 or d2 < 0 or d3 < 0) and (d1 > 0 or d2 > 0 or d3 > 0))


def trianguler(anneaux):
    """anneaux : liste d'anneaux 3D (le premier est l'exterieur). Renvoie (points, triangles d'indices)."""
    n = _normale(anneaux[0])
    axe = max(range(3), key=lambda i: abs(n[i]))
    u, v = [i for i in range(3) if i != axe]
    sens = 1 if n[axe] > 0 else -1
    if axe == 1:
        sens = -sens  # orientation de la projection (u,v) = (z,x)
    P2 = lambda p: (p[u], p[v])
    ext = anneaux[0]
    ext2 = [P2(p) for p in ext]
    if _aire2(ext2) * sens < 0:
        ext, ext2 = ext[::-1], ext2[::-1]
    pts, p2 = list(ext), list(ext2)
    idx = list(range(len(pts)))
    for h in sorted(anneaux[1:], key=lambda r: -max(P2(p)[0] for p in r)):
        h2 = [P2(p) for p in h]
        if _aire2(h2) * sens > 0:
            h, h2 = h[::-1], h2[::-1]
        j = max(range(len(h2)), key=lambda i: h2[i][0])
        k = min(range(len(idx)), key=lambda i: (p2[idx[i]][0] - h2[j][0]) ** 2 + (p2[idx[i]][1] - h2[j][1]) ** 2)
        base = len(pts)
        pts += h; p2 += h2
        boucle = [base + (j + i) % len(h) for i in range(len(h) + 1)]
        idx = idx[:k + 1] + boucle + [idx[k]] + idx[k + 1:]
    tri, restant = [], idx[:]
    garde = 0
    while len(restant) > 3 and garde < 10 * len(idx) ** 2:
        garde += 1
        coupe = False
        m = len(restant)
        for i in range(m):
            a, b, c = restant[i - 1], restant[i], restant[(i + 1) % m]
            A_, B_, C_ = p2[a], p2[b], p2[c]
            if ((B_[0] - A_[0]) * (C_[1] - A_[1]) - (B_[1] - A_[1]) * (C_[0] - A_[0])) * sens <= 1e-12:
                continue
            if any(q not in (a, b, c) and p2[q] not in (A_, B_, C_) and _dans(p2[q], A_, B_, C_) for q in restant):
                continue
            tri.append((a, b, c)); del restant[i]; coupe = True
            break
        if not coupe:
            break
    if len(restant) >= 3:  # repli : eventail
        tri += [(restant[0], restant[i], restant[i + 1]) for i in range(1, len(restant) - 1)]
    return pts, tri


# Palette (une ligne de pixels) : les couleurs sont dans une texture, que QGIS affiche telle quelle
# (sans son eclairage, qui assombrit fortement les murs). Un leger ombrage est calcule ici.
PALETTE = [(228, 228, 228), (214, 214, 214), (200, 200, 200), (188, 188, 188),   # murs : gris clair
           (196, 112, 92), (178, 100, 83), (158, 89, 75),                        # toits
           (180, 180, 180)]                                                      # autre
SOLEIL = (-0.40, -0.50, 0.77)   # direction de la lumiere (Est, Nord, Haut) : sud-ouest


def _teinte(genre, n):
    l = sum(a * b for a, b in zip(n, SOLEIL))
    if genre == "WallSurface":
        return 0 if l > 0.45 else 1 if l > 0.1 else 2 if l > -0.3 else 3
    if genre == "RoofSurface":
        return 4 if l > 0.85 else 5 if l > 0.65 else 6
    return 7


def _png(pixels):
    def bloc(nom, d):
        return struct.pack(">I", len(d)) + nom + d + struct.pack(">I", zlib.crc32(nom + d) & 0xFFFFFFFF)
    ligne = bytes(1) + bytes(c for p in pixels for c in p)   # octet de filtre nul, puis RVB
    signature = bytes([137, 80, 78, 71, 13, 10, 26, 10])
    return (signature + bloc(b"IHDR", struct.pack(">IIBBBBB", len(pixels), 1, 8, 2, 0, 0, 0))
            + bloc(b"IDAT", zlib.compress(ligne)) + bloc(b"IEND", b""))


def _glb(prims, ids):
    """prims : {nom: (positions, coordonnees de texture, indices, identifiants)}, ids : liste de cleabs -> octets GLB."""
    binaire = bytearray()
    vues, acces, meshprims = [], [], []

    def vue(octets, cible=None):
        while len(binaire) % 4:
            binaire.append(0)
        deb = len(binaire)
        binaire.extend(octets)
        v = {"buffer": 0, "byteOffset": deb, "byteLength": len(octets)}
        if cible:
            v["target"] = cible
        vues.append(v)
        return len(vues) - 1

    def acc(donnees, fmt, cible, comp, typ, extr=None):
        a = {"bufferView": vue(struct.pack(f"<{len(donnees)}{fmt}", *donnees), cible), "componentType": comp,
             "count": len(donnees) // {"SCALAR": 1, "VEC2": 2, "VEC3": 3}[typ], "type": typ}
        if extr:
            a["min"], a["max"] = extr
        acces.append(a)
        return len(acces) - 1

    for nom, (pos, uv, ind, fid) in prims.items():
        if not ind:
            continue
        xs = [pos[i::3] for i in range(3)]
        att = {"POSITION": acc(pos, "f", 34962, 5126, "VEC3", ([min(c) for c in xs], [max(c) for c in xs])),
               "TEXCOORD_0": acc(uv, "f", 34962, 5126, "VEC2"), "_FEATURE_ID_0": acc(fid, "f", 34962, 5126, "SCALAR")}
        meshprims.append({"attributes": att, "indices": acc(ind, "I", 34963, 5125, "SCALAR"), "material": 0, "mode": 4,
                          "extensions": {"EXT_mesh_features": {"featureIds": [{"featureCount": len(ids), "attribute": 0, "propertyTable": 0}]}}})
    if not meshprims:
        return None
    textes = [s.encode("utf-8") for s in ids]
    offs, o = [], 0
    for s in textes:
        offs.append(o); o += len(s)
    offs.append(o)
    v_img = vue(_png(PALETTE))
    v_val = vue(b"".join(textes))
    v_off = vue(struct.pack(f"<{len(offs)}I", *offs))
    while len(binaire) % 4:
        binaire.append(0)
    gltf = {"asset": {"version": "2.0", "generator": "Batiments 3D (extension QGIS)"}, "scene": 0, "scenes": [{"nodes": [0]}],
            "extensionsUsed": ["EXT_mesh_features", "EXT_structural_metadata", "KHR_materials_unlit"],
            "images": [{"bufferView": v_img, "mimeType": "image/png"}], "textures": [{"source": 0, "sampler": 0}],
            "samplers": [{"magFilter": 9728, "minFilter": 9728, "wrapS": 33071, "wrapT": 33071}],
            "nodes": [{"mesh": 0}], "meshes": [{"primitives": meshprims}], "materials": [{"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}, "metallicFactor": 0.0, "roughnessFactor": 1.0},
                           "doubleSided": True, "extensions": {"KHR_materials_unlit": {}}}], "accessors": acces,
            "bufferViews": vues, "buffers": [{"byteLength": len(binaire)}],
            "extensions": {"EXT_structural_metadata": {
                "schema": {"id": "batiments", "classes": {"batiment": {"properties": {"cleabs": {"type": "STRING"}}}}},
                "propertyTables": [{"class": "batiment", "count": len(ids),
                                    "properties": {"cleabs": {"values": v_val, "stringOffsetType": "UINT32", "stringOffsets": v_off}}}]}}}
    js = json.dumps(gltf, separators=(",", ":")).encode()
    js += b" " * (-len(js) % 4)
    total = 12 + 8 + len(js) + 8 + len(binaire)
    return struct.pack("<III", 0x46546C67, 2, total) + struct.pack("<II", len(js), 0x4E4F534A) + js + struct.pack("<II", len(binaire), 0x004E4942) + bytes(binaire)


def _ajouter(prims, fid, t, pts, tri, centre=None):
    pos, uv, ind, ids = prims.setdefault(t if t in ("RoofSurface", "WallSurface") else "autre", ([], [], [], []))
    for a, b, cc in tri:
        A_, B_, C_ = pts[a], pts[b], pts[cc]
        ux, uy, uz = B_[0] - A_[0], B_[1] - A_[1], B_[2] - A_[2]
        wx, wy, wz = C_[0] - A_[0], C_[1] - A_[1], C_[2] - A_[2]
        n = (uy * wz - uz * wy, uz * wx - ux * wz, ux * wy - uy * wx)
        if t == "RoofSurface" and n[2] < 0:
            B_, C_ = C_, B_; n = (-n[0], -n[1], -n[2])
        elif t != "RoofSurface" and centre is not None:  # murs : normale vers l'exterieur du batiment
            mx, my = (A_[0] + B_[0] + C_[0]) / 3 - centre[0], (A_[1] + B_[1] + C_[1]) / 3 - centre[1]
            if n[0] * mx + n[1] * my < 0:
                B_, C_ = C_, B_; n = (-n[0], -n[1], -n[2])
        ln = math.sqrt(sum(q * q for q in n)) or 1.0
        n = tuple(q / ln for q in n)
        base = len(pos) // 3
        for P in (A_, B_, C_):  # glTF Y haut : (E, U, -N)
            pos += [P[0], P[2], -P[1]]; uv += [(_teinte(t, n) + 0.5) / len(PALETTE), 0.5]; ids.append(float(fid))
        ind += [base, base + 1, base + 2]


def _boite(prims):
    P = [p for pr in prims.values() for p in zip(pr[0][0::3], pr[0][1::3], pr[0][2::3])]  # (E, U, -N)
    return (min(p[0] for p in P), max(p[0] for p in P), min(-p[2] for p in P), max(-p[2] for p in P),
            min(p[1] for p in P), max(p[1] for p in P))


def _box(b):
    return [(b[0] + b[1]) / 2, (b[2] + b[3]) / 2, (b[4] + b[5]) / 2, (b[1] - b[0]) / 2, 0, 0, 0, (b[3] - b[2]) / 2, 0, 0, 0, (b[5] - b[4]) / 2]


def convertir(cityjson, dossier, taille_tuile=500.0, avec_sol=False, decalage_z=0.0, facteur_parent=4, feedback=None):
    """Ecrit dossier/tileset.json et dossier/tuiles/*.glb. Renvoie le nombre de tuiles detaillees."""
    with open(cityjson, encoding="utf-8") as f:
        d = json.load(f)
    sc, tr = d["transform"]["scale"], d["transform"]["translate"]
    V = [(v[0] * sc[0] + tr[0], v[1] * sc[1] + tr[1], v[2] * sc[2] + tr[2] + decalage_z) for v in d["vertices"]]
    co = d["CityObjects"]
    xs, ys = [v[0] for v in V], [v[1] for v in V]
    cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    zmin = min(v[2] for v in V)
    t = territoires.par_epsg(territoires.epsg_du_cityjson(d))
    lon, lat, theta, k = l93_vers_geo(cx, cy) if t.utm is None else territoires.utm_vers_geo(cx, cy, *t.utm)
    ct, st = math.cos(theta), math.sin(theta)

    def local(p):  # projection locale (x,y,z) -> ENU local (E,N,U) en metres, centre = (cx,cy,zmin)
        dx, dy = p[0] - cx, p[1] - cy
        return ((dx * ct + dy * st) / k, (-dx * st + dy * ct) / k, p[2] - zmin)

    detail, grossier, ident = {}, {}, {}   # cellule -> prims ; cellule -> cleabs de la tuile
    for kb, o in co.items():
        if o["type"] != "BuildingPart" and not (o["type"] == "Building" and not o.get("children")):
            continue
        cleabs = (o.get("parents") or [kb])[0]
        for g in o.get("geometry", []):
            if str(g["lod"]) != "2.2":
                continue
            shells = g["boundaries"] if g["type"] == "Solid" else [g["boundaries"]]
            sem = g.get("semantics", {})
            surf, vals = sem.get("surfaces", []), sem.get("values", [])
            zmax_b, sol_b, cle = -1e9, None, None
            tous = [local(V[i]) for sh in shells for f in sh for r in f for i in r]
            ctr = (sum(q[0] for q in tous) / len(tous), sum(q[1] for q in tous) / len(tous))
            for si, shell in enumerate(shells):
                for fi, face in enumerate(shell):
                    tt = surf[vals[si][fi]]["type"] if vals and vals[si][fi] is not None else "autre"
                    anneaux = [[local(V[i]) for i in r] for r in face]
                    if cle is None:
                        cle = (int((V[face[0][0]][0] - cx) // taille_tuile), int((V[face[0][0]][1] - cy) // taille_tuile))
                    zmax_b = max(zmax_b, max(p[2] for p in anneaux[0]))
                    if tt == "GroundSurface":
                        sol_b = anneaux[0] if sol_b is None else sol_b
                        if not avec_sol:
                            continue
                    pts, tri = trianguler(anneaux)
                    liste = ident.setdefault(cle, [])
                    if cleabs not in liste:
                        liste.append(cleabs)
                    _ajouter(detail.setdefault(cle, {}), liste.index(cleabs), tt, pts, tri, ctr)
            if cle is None or sol_b is None:
                continue
            # LoD 1 : le contour du sol, extrude jusqu'au point haut
            cg = (cle[0] // facteur_parent, cle[1] // facteur_parent)
            liste = ident.setdefault(("g",) + cg, [])
            if cleabs not in liste:
                liste.append(cleabs)
            fid = liste.index(cleabs)
            ring = sol_b if _aire2([(p[0], p[1]) for p in sol_b]) > 0 else sol_b[::-1]
            z0 = min(p[2] for p in ring)
            haut = [(p[0], p[1], zmax_b) for p in ring]
            pts, tri = trianguler([haut])
            _ajouter(grossier.setdefault(cg, {}), fid, "RoofSurface", pts, tri)
            for i in range(len(ring)):
                a, b = ring[i], ring[(i + 1) % len(ring)]
                q = [(a[0], a[1], z0), (b[0], b[1], z0), (b[0], b[1], zmax_b), (a[0], a[1], zmax_b)]
                _ajouter(grossier[cg], fid, "WallSurface", q, [(0, 1, 2), (0, 2, 3)])
    dossier = Path(dossier)
    (dossier / "tuiles").mkdir(parents=True, exist_ok=True)
    parents = {}
    for cle, prims in sorted(detail.items()):
        glb = _glb(prims, ident[cle])
        if not glb:
            continue
        nom = f"tuiles/t_{cle[0]}_{cle[1]}.glb"
        (dossier / nom).write_bytes(glb)
        b = _boite(prims)
        cg = (cle[0] // facteur_parent, cle[1] // facteur_parent)
        parents.setdefault(cg, []).append({"boundingVolume": {"box": _box(b)}, "geometricError": 0, "refine": "REPLACE", "content": {"uri": nom}, "_b": b})
    if not parents:
        raise ValueError("Aucun batiment en LoD 2.2 a convertir.")
    racine_enfants, toutes = [], []
    for cg, enfants in sorted(parents.items()):
        b = (min(e["_b"][0] for e in enfants), max(e["_b"][1] for e in enfants), min(e["_b"][2] for e in enfants),
             max(e["_b"][3] for e in enfants), min(e["_b"][4] for e in enfants), max(e["_b"][5] for e in enfants))
        for e in enfants:
            del e["_b"]
        noeud = {"boundingVolume": {"box": _box(b)}, "geometricError": taille_tuile / 4, "refine": "REPLACE", "children": enfants}
        glb = _glb(grossier.get(cg, {}), ident.get(("g",) + cg, [])) if cg in grossier else None
        if glb:
            nom = f"tuiles/g_{cg[0]}_{cg[1]}.glb"
            (dossier / nom).write_bytes(glb)
            noeud["content"] = {"uri": nom}
        racine_enfants.append(noeud); toutes.append(b)
    e0, e1 = min(b[0] for b in toutes), max(b[1] for b in toutes)
    n0, n1 = min(b[2] for b in toutes), max(b[3] for b in toutes)
    u0, u1 = min(b[4] for b in toutes), max(b[5] for b in toutes)
    se, ce, sl, cl = math.sin(lon), math.cos(lon), math.sin(lat), math.cos(lat)
    est, nord, haut_ = (-se, ce, 0.0), (-sl * ce, -sl * se, cl), (cl * ce, cl * se, sl)
    matrice = [*est, 0, *nord, 0, *haut_, 0, *geo_vers_ecef(lon, lat, zmin), 1]
    err = max(e1 - e0, n1 - n0)
    tileset = {"asset": {"version": "1.1", "tilesetVersion": "1", "generator": "Batiments 3D (extension QGIS)"},
               "extensionsUsed": ["EXT_mesh_features", "EXT_structural_metadata"], "geometricError": err,
               "root": {"transform": matrice, "refine": "ADD", "geometricError": err,
                        "boundingVolume": {"box": _box((e0, e1, n0, n1, u0, u1))}, "children": racine_enfants}}
    (dossier / "tileset.json").write_text(json.dumps(tileset, separators=(",", ":")), encoding="utf-8")
    return sum(len(v) for v in parents.values())


if __name__ == "__main__":
    import sys
    print(convertir(sys.argv[1], sys.argv[2], float(sys.argv[3]) if len(sys.argv) > 3 else 500.0), "tuiles detaillees")
