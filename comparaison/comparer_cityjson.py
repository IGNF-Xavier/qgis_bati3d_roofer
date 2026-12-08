"""Compare deux CityJSON produits par roofer (extension Batiments 3D ou outil equivalent), batiment par batiment.
Usage : python-qgis.bat comparer_cityjson.py <reference.city.json> <notre.city.json> <sortie_dossier> [xmin ymin xmax ymax]
 - reference : CityJSON a comparer ; notre : calcul rejoue par l'extension.
 - la zone (facultative) restreint la comparaison aux batiments dont le centre y est.
"""
import json, sys, math, statistics as S
from pathlib import Path
from collections import Counter

def charger(chemin):
    d = json.load(open(chemin, encoding="utf-8"))
    sc, tr = d["transform"]["scale"], d["transform"]["translate"]
    V = [(v[0]*sc[0]+tr[0], v[1]*sc[1]+tr[1], v[2]*sc[2]+tr[2]) for v in d["vertices"]]
    return d, V

def aire_xy(pts):
    return 0.5*sum(pts[i][0]*pts[(i+1) % len(pts)][1]-pts[(i+1) % len(pts)][0]*pts[i][1] for i in range(len(pts)))

def trianguler_aire(rings):
    """aire projetee signee exterieur - trous (suffisant pour les mesures)."""
    a = abs(aire_xy(rings[0]))
    return a - sum(abs(aire_xy(r)) for r in rings[1:])

def mesurer(d, V):
    co = d["CityObjects"]
    res = {}
    for k, o in co.items():
        if o["type"] != "Building":
            continue
        m = {"attr": o.get("attributes", {}), "zmin": 1e9, "zmax": -1e9, "toit": 0.0, "sol": 0.0, "vol": 0.0, "murs": 0.0,
             "lod22": False, "cx": 0, "cy": 0, "n": 0, "emprise": []}
        for ck in o.get("children", []):
            c = co.get(ck)
            if not c:
                continue
            for g in c.get("geometry", []):
                if str(g["lod"]) != "2.2":
                    continue
                m["lod22"] = True
                shells = g["boundaries"] if g["type"] == "Solid" else [g["boundaries"]]
                sem = g.get("semantics", {})
                surf = sem.get("surfaces", [])
                vals = sem.get("values", [])
                for si, shell in enumerate(shells):
                    for fi, face in enumerate(shell):
                        rings = [[V[i] for i in r] for r in face]
                        t = surf[vals[si][fi]]["type"] if vals and vals[si][fi] is not None else ""
                        a = trianguler_aire(rings)
                        zs = [p[2] for r in rings for p in r]
                        for p in rings[0]:
                            m["zmin"] = min(m["zmin"], p[2]); m["zmax"] = max(m["zmax"], p[2])
                        if t == "RoofSurface":
                            m["toit"] += a
                            m["vol_pre"] = m.get("vol_pre", 0.0) + a*(sum(p[2] for p in rings[0])/len(rings[0]))
                        elif t == "GroundSurface":
                            m["sol"] += a
                            m["emprise"].append([[(p[0], p[1]) for p in r] for r in rings])
                        elif t == "WallSurface":
                            m["murs"] += a
        if m["lod22"]:
            m["hmoy"] = (m.get("vol_pre", 0.0)/m["toit"] - m["zmin"]) if m["toit"] > 0 else float("nan")
            if m["emprise"]:
                pts = [p for f in m["emprise"] for p in f[0]]
                m["cx"] = sum(p[0] for p in pts)/len(pts); m["cy"] = sum(p[1] for p in pts)/len(pts)
        res[k] = m
    return res

def q(vals, p):
    vals = sorted(v for v in vals if v == v)
    return vals[min(len(vals)-1, int(p*(len(vals)-1)+0.5))] if vals else float("nan")

def resume(vals, seuils, rel=False):
    vals = [v for v in vals if v == v]
    if not vals:
        return {}
    return {"n": len(vals), "mediane": S.median(vals), "p05": q(vals, .05), "p95": q(vals, .95), "max_abs": max(abs(v) for v in vals),
            "dans": {str(s): sum(1 for v in vals if abs(v) <= s)/len(vals) for s in seuils}}

def main():
    ref_p, nous_p, sortie = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
    zone = list(map(float, sys.argv[4:8])) if len(sys.argv) >= 8 else None
    sortie.mkdir(parents=True, exist_ok=True)
    dr, Vr = charger(ref_p); dn, Vn = charger(nous_p)
    R, N = mesurer(dr, Vr), mesurer(dn, Vn)
    def dedans(m):
        return zone is None or (zone[0] <= m["cx"] <= zone[2] and zone[1] <= m["cy"] <= zone[3])
    R = {k: m for k, m in R.items() if m["lod22"] and dedans(m)}
    N = {k: m for k, m in N.items() if m["lod22"] and dedans(m)}
    communs = sorted(set(R) & set(N))
    rows = []
    for k in communs:
        r, n = R[k], N[k]
        rows.append({"cleabs": k, "d_zmin": n["zmin"]-r["zmin"], "d_zmax": n["zmax"]-r["zmax"],
                     "d_hmoy": n["hmoy"]-r["hmoy"], "d_toit_rel": (n["toit"]-r["toit"])/r["toit"] if r["toit"] else float("nan"),
                     "d_sol_rel": (n["sol"]-r["sol"])/r["sol"] if r["sol"] else float("nan"),
                     "d_murs_rel": (n["murs"]-r["murs"])/r["murs"] if r["murs"] else float("nan"),
                     "mode_ref": r["attr"].get("rf_extrusion_mode"), "mode_nous": n["attr"].get("rf_extrusion_mode"),
                     "type_ref": r["attr"].get("rf_roof_type"), "type_nous": n["attr"].get("rf_roof_type"),
                     "annee_ref": r["attr"].get("rf_pc_year"), "annee_nous": n["attr"].get("rf_pc_year"),
                     "dens_ref": r["attr"].get("rf_pt_density"), "dens_nous": n["attr"].get("rf_pt_density"),
                     "plans_ref": r["attr"].get("rf_roof_planes"), "plans_nous": n["attr"].get("rf_roof_planes"),
                     "toit_ref": r["toit"], "toit_nous": n["toit"], "zmax_ref": r["zmax"], "zmax_nous": n["zmax"], "hmoy_ref": r["hmoy"]})
    out = {"zone": zone, "ref": len(R), "nous": len(N), "communs": len(communs),
           "seulement_ref": sorted(set(R)-set(N)), "seulement_nous": sorted(set(N)-set(R)),
           "zmin": resume([x["d_zmin"] for x in rows], [.05, .5, 1]), "zmax": resume([x["d_zmax"] for x in rows], [.5, 1, 2]),
           "hmoy": resume([x["d_hmoy"] for x in rows], [.1, .5, 1]), "toit": resume([x["d_toit_rel"] for x in rows], [.01, .05, .25]),
           "sol": resume([x["d_sol_rel"] for x in rows], [.01, .05, .25]), "murs": resume([x["d_murs_rel"] for x in rows], [.05, .1, .25])}
    def cmp(a, b): return Counter((x[a], x[b]) for x in rows)
    out["modes"] = {f"{a}->{b}": c for (a, b), c in cmp("mode_ref", "mode_nous").items()}
    out["types_toit_identiques"] = sum(1 for x in rows if x["type_ref"] == x["type_nous"]) / max(1, len(rows))
    out["plans_identiques"] = sum(1 for x in rows if x["plans_ref"] == x["plans_nous"]) / max(1, len(rows))
    out["annees"] = {f"{a}->{b}": c for (a, b), c in cmp("annee_ref", "annee_nous").items()}
    out["identiques_a_1cm"] = sum(1 for x in rows if abs(x["d_zmax"]) < .01 and abs(x["d_zmin"]) < .01 and abs(x["d_toit_rel"]) < .001) / max(1, len(rows))
    out["pires_zmax"] = sorted(rows, key=lambda x: -abs(x["d_zmax"]))[:15]
    for k in ("d_toit_rel", "d_hmoy"):
        pass
    (sortie/"comparaison_cityjson.json").write_text(json.dumps(out, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
    import csv
    with open(sortie/"comparaison_cityjson.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, rows[0].keys(), delimiter=";"); w.writeheader(); w.writerows(rows)
    print(json.dumps({k: v for k, v in out.items() if k not in ("seulement_ref", "seulement_nous", "pires_zmax")}, indent=1, ensure_ascii=False, default=str))
    print("seulement ref:", len(out["seulement_ref"]), " seulement nous:", len(out["seulement_nous"]))
main()
