"""Rapport exportable (page HTML autonome et PDF) de la comparaison avec batiment3d.ign.fr.

A lancer apres comparer_site.py et enquete_ecarts.py, avec les memes reglages :

    python rapport_html.py
    python rapport_html.py --resultat ..\\sorties\\mon_calcul

Ecrit dans le dossier des resultats : analyse_comparaison.html (images et graphiques inclus,
un seul fichier) et analyse_comparaison.pdf (a joindre dans Teams). Reglages dans la rubrique
[rapport] de parametres.toml. Bibliotheque standard uniquement ; le PDF utilise Edge ou Chrome.
"""
import base64
import csv
import datetime
import html
import json
import math
import statistics
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import comparer_site as cs  # noqa: E402


def f(x, n=2, signe=False):
    if x is None or x != x:
        return "n/d"
    t = f"{x:+.{n}f}" if signe else f"{x:.{n}f}"
    return t.replace(".", ",").replace("-", "−")


def jour(iso):
    return datetime.date.fromisoformat(iso[:10]).strftime("%d/%m/%Y")


def pct(x, n=0):
    return "n/d" if x is None or x != x else f(100 * x, n) + " %"


def histogramme(valeurs, bas, haut, pas, unite, mediane):
    """Histogramme en SVG ; les valeurs hors bornes sont regroupees dans les cases extremes."""
    n = int(round((haut - bas) / pas))
    cases = [0] * n
    for v in valeurs:
        i = min(max(int((v - bas) // pas), 0), n - 1)
        cases[i] += 1
    L, H, G, B = 540, 230, 40, 34
    pmax = max(cases) or 1
    larg = (L - G - 10) / n
    svg = [f'<svg viewBox="0 0 {L} {H}" role="img" class="graph" aria-label="Histogramme des écarts">']
    for k in range(5):
        y = 10 + (H - B - 10) * k / 4
        val = round(pmax * (4 - k) / 4)
        svg.append(f'<line x1="{G}" x2="{L - 10}" y1="{y:.1f}" y2="{y:.1f}" class="grille"/>'
                   f'<text x="{G - 6}" y="{y + 4:.1f}" text-anchor="end" class="axe">{val}</text>')
    for i, c in enumerate(cases):
        h = (H - B - 10) * c / pmax
        svg.append(f'<rect x="{G + i * larg + 1:.1f}" y="{H - B - h:.1f}" width="{larg - 2:.1f}" height="{h:.1f}" class="barre"/>')
    for k in range(0, n + 1, max(n // 8, 1)):
        x = G + k * larg
        v = bas + k * pas
        svg.append(f'<text x="{x:.1f}" y="{H - B + 16}" text-anchor="middle" class="axe">{f(v, 1 if pas < 1 else 0).replace("−0", "0") if abs(v) > 1e-9 else "0"}</text>')
    x0 = G + (0 - bas) / pas * larg
    svg.append(f'<line x1="{x0:.1f}" x2="{x0:.1f}" y1="10" y2="{H - B}" class="zero"/>')
    xm = G + (min(max(mediane, bas), haut) - bas) / pas * larg
    svg.append(f'<line x1="{xm:.1f}" x2="{xm:.1f}" y1="10" y2="{H - B}" class="mediane"/>')
    svg.append(f'<text x="{(G + L - 10) / 2:.0f}" y="{H - 4}" text-anchor="middle" class="axe">{html.escape(unite)} (site moins nous ; les extrémités regroupent les valeurs au-delà)</text>')
    svg.append("</svg>")
    return "".join(svg)


def image(chemin, legende):
    if not chemin.is_file():
        return ""
    b64 = base64.b64encode(chemin.read_bytes()).decode()
    return (f'<figure><img alt="{html.escape(legende)}" src="data:image/png;base64,{b64}">'
            f'<figcaption>{html.escape(legende)}</figcaption></figure>')


CSS = """
:root{--fond:#f6f7f9;--papier:#ffffff;--encre:#1b2430;--discret:#5b6675;--trait:#d9dee5;
--site:#3f6aa6;--nous:#c0502f;--bon:#2e7d4f;--alerte:#b26a00;--police:'Segoe UI',system-ui,-apple-system,Roboto,sans-serif;
--titre:Cambria,Georgia,'Times New Roman',serif}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){--fond:#12171e;--papier:#1a212b;--encre:#e6eaf0;--discret:#9aa6b6;--trait:#2b3542;--site:#7fa6e0;--nous:#e8825f;--bon:#5fbf88;--alerte:#e0a14a;color-scheme:dark}}
:root[data-theme="dark"]{--fond:#12171e;--papier:#1a212b;--encre:#e6eaf0;--discret:#9aa6b6;--trait:#2b3542;--site:#7fa6e0;--nous:#e8825f;--bon:#5fbf88;--alerte:#e0a14a;color-scheme:dark}
*{box-sizing:border-box}
html,body{margin:0;background:var(--fond);color:var(--encre);font:16px/1.55 var(--police)}
main{max-width:860px;margin:0 auto;padding:24px 16px 56px}
header{padding:8px 0 20px;border-bottom:2px solid var(--encre);margin-bottom:24px}
h1{font:700 30px/1.15 var(--titre);margin:0 0 8px;text-wrap:balance}
h2{font:700 21px/1.25 var(--titre);margin:36px 0 10px;text-wrap:balance}
h3{font:600 16px/1.3 var(--police);margin:22px 0 6px}
.meta{color:var(--discret);font-size:14px;margin:0}
p,li{max-width:70ch}
.cartes{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px;margin:18px 0}
.carte{background:var(--papier);border:1px solid var(--trait);border-radius:8px;padding:12px 14px}
.carte b{display:block;font:700 26px/1.1 var(--titre);font-variant-numeric:tabular-nums}
.carte span{color:var(--discret);font-size:13px}
.retenir{background:var(--papier);border:1px solid var(--trait);border-left:4px solid var(--site);padding:6px 18px 10px;border-radius:6px}
table{border-collapse:collapse;width:100%;margin:10px 0;font-size:14.5px;font-variant-numeric:tabular-nums}
.defil{overflow-x:auto}
th,td{padding:6px 10px;border-bottom:1px solid var(--trait);text-align:left;vertical-align:top}
th{font-weight:600;color:var(--discret);font-size:13px}
td.n,th.n{text-align:right}
.pastille{display:inline-block;padding:1px 8px;border-radius:99px;font-size:12px;border:1px solid var(--trait)}
.ok{color:var(--bon)}.att{color:var(--alerte)}
.graphes{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:16px}
.graphes h3{margin-top:0}
.graph{width:100%;height:auto}.grille{stroke:var(--trait);stroke-width:1}.axe{fill:var(--discret);font-size:11px}
.barre{fill:var(--site)}.zero{stroke:var(--encre);stroke-width:1;stroke-dasharray:3 3}.mediane{stroke:var(--nous);stroke-width:2}
figure{margin:14px 0}figure img{max-width:100%;height:auto;border:1px solid var(--trait);border-radius:6px;display:block}
figcaption{color:var(--discret);font-size:13px;margin-top:4px}
code,pre{font-family:Consolas,'Cascadia Mono',monospace;font-size:13px}
pre{background:var(--papier);border:1px solid var(--trait);border-radius:6px;padding:10px 12px;overflow-x:auto}
.legende span{display:inline-block;margin-right:14px;font-size:13px;color:var(--discret)}
.legende i{display:inline-block;width:11px;height:11px;border-radius:2px;margin-right:5px;vertical-align:-1px}
footer{margin-top:40px;padding-top:12px;border-top:1px solid var(--trait);color:var(--discret);font-size:13px}
@media print{
 :root{--fond:#fff;--papier:#fff;--encre:#111;--discret:#4a5360;--trait:#c9cfd8;--site:#3f6aa6;--nous:#c0502f;--bon:#2e7d4f;--alerte:#9a5a00}
 html,body{font-size:11.5px}main{max-width:none;padding:0}h2{break-after:avoid}figure,table,.carte,.graphes>div{break-inside:avoid}
 @page{size:A4;margin:16mm}}
"""


def main():
    c, _ = cs.lire_parametres(sys.argv[1:])
    rp = c.get("rapport", {})
    dossier = Path(c["notre_calcul"]["resultat"])
    sortie = c["sortie"]["dossier"] / dossier.name
    for nom in ("rapport.json", "enquete.json", "comparaison.csv"):
        if not (sortie / nom).is_file():
            sys.exit(f"Manquant : {sortie / nom}\nLancez d'abord comparer_site.py puis enquete_ecarts.py.")
    R = json.loads((sortie / "rapport.json").read_text(encoding="utf-8"))
    E = json.loads((sortie / "enquete.json").read_text(encoding="utf-8"))
    lignes = list(csv.DictReader(open(sortie / "comparaison.csv", encoding="utf-8-sig"), delimiter=";"))
    for l in lignes:
        for k in l:
            try:
                l[k] = float(l[k])
            except ValueError:
                pass
    cv, st = R["couverture"], R["statistiques"]
    zone = E["zone"]
    cote = max(zone[2] - zone[0], zone[3] - zone[1])
    titre = rp.get("titre", "Comparaison avec batiment3d.ign.fr")
    date = datetime.date.today().strftime("%d/%m/%Y")
    nb_recents = sum(1 for a in E["absents"] if a["recent"])
    nb_proches = sum(1 for s in E["seuls"] if s["dans_bd_actuelle"] is False and s["distance_m"] is not None and s["distance_m"] <= 15)
    hm = [l["d_hauteur_moyenne_m"] for l in lignes if l["d_hauteur_moyenne_m"] == l["d_hauteur_moyenne_m"]]
    tr = [100 * l["d_toit_rel"] for l in lignes if l["d_toit_rel"] == l["d_toit_rel"]]
    g = E["gros"]
    bg = E["bdtopo_global"]
    s_hm, s_toit, s_vol, s_mur = st["d_hauteur_moyenne_m"], st["d_toit_rel"], st["d_volume_rel"], st["d_murs_rel"]
    s_haut, s_bas = st["d_zmax_m"], st["d_zmin_m"]
    dans = lambda s, k: s["dans"][k]
    EM = R.get("emprises")

    P = []
    P.append(f"<!DOCTYPE html><html lang='fr'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width, initial-scale=1'>"
             f"<title>{html.escape(titre)}</title><style>{CSS}</style></head><body><main>")
    P.append(f"<header><h1>{html.escape(titre)}</h1><p class='meta'>Zone de {cote:.0f} m de côté à Saint-Mandé "
             f"(Lambert-93 : {zone[0]:.0f} ; {zone[1]:.0f} à {zone[2]:.0f} ; {zone[3]:.0f}) · analyse du {date} · "
             f"{cv['communs']} bâtiments comparés</p></header>")

    P.append("<section class='retenir'><h2 style='margin-top:12px'>À retenir</h2><ul>")
    P.append(f"<li><b>Les formes concordent pour l'essentiel.</b> Sur {cv['communs']} bâtiments communs, la hauteur moyenne du toit diffère de moins de 0,5 m "
             f"pour {pct(dans(s_hm, '0.5'))} d'entre eux, la surface de toit de moins de 5 % pour {pct(dans(s_toit, '0.05'))}, le volume de moins de 5 % pour "
             f"{pct(dans(s_vol, '0.05'))}. L'altitude du sol est identique (écart de {f(s_bas['mediane'], 2, True)} m).</li>")
    if EM:
        gl, cn, cs_ = EM["global"], EM["classes_nos_absents"], EM["classes_sites_seuls"]
        P.append(f"<li><b>Les emprises au sol se superposent à {pct(gl['iou'])}</b> (comparaison géométrique, sans passer par les identifiants : {gl['commune_m2']:.0f} m² communs sur "
                 f"{gl['site_m2']:.0f} m² pour le site et {gl['notre_m2']:.0f} m² chez nous). Parmi les bâtiments qui n'ont pas le même identifiant des deux côtés, une partie est le "
                 f"même objet re-identifié : {cs_['meme_emprise']} des {len(EM['sites_seuls'])} bâtiments « seulement sur le site » ont leur emprise couverte à 90 % ou plus par nos bâtiments, "
                 f"et {cn['meme_emprise']} de nos {len(EM['nos_absents'])} bâtiments « absents du site » sont dans le même cas. Les autres sont sans équivalent ou partiellement couverts "
                 f"({cn['aucun_equivalent']} de chez nous, {cs_['aucun_equivalent']} du site, la plupart petits).</li>")
        P.append(f"<li><b>L'écart d'identifiants a une cause datée, mais la date seule ne suffit pas à l'expliquer.</b> {nb_recents} de nos {len(E['absents'])} bâtiments absents du site ont été créés "
                 f"le 21 janvier 2026 alors que rien n'est créé après le {jour(E['date_max_site'])} dans les tuiles du site : le site repose sur une BD TOPO plus ancienne. "
                 "L'identifiant change, la géométrie souvent non (découpage ou fusion) ; seule l'emprise permet de le dire.</li>")
    else:
        P.append(f"<li><b>Écarts de couverture :</b> constatés par identifiant et par date de création seulement (comparaison d'emprises non faite).</li>")
    P.append(f"<li><b>Un bâtiment sur dix a un point haut qui diffère de plus de 1 m</b> ({E['n_gros']} sur {E['n_communs']}). Dans {g['site_plus_bas']} cas sur {E['n_gros']}, "
             f"notre toit est plus haut que celui du site. Cause non identifiée.</li>")
    P.append("<li><b>Ces chiffres décrivent des écarts, pas des erreurs :</b> la version de l'outil, ses réglages, le millésime du LiDAR et celui de la BD TOPO "
             "du site ne sont pas publiés.</li></ul></section>")

    P.append("<div class='cartes'>")
    for gros, lib in ((pct(dans(s_hm, "0.5")), "bâtiments à moins de 0,5 m de hauteur moyenne de toit"),
                      (pct(dans(s_toit, "0.05")), "à moins de 5 % de surface de toit"),
                      (pct(dans(s_haut, "1.0")), "à moins de 1 m de point haut"),
                      (f"{cv['communs']} / {cv['nos_batiments_en_3d']}", "nos bâtiments 3D retrouvés sur le site")):
        P.append(f"<div class='carte'><b>{gros}</b><span>{lib}</span></div>")
    P.append("</div>")

    P.append("<h2>1. Ce qui est comparé</h2>")
    P.append("<p>Le site batiment3d.ign.fr diffuse des maillages 3D (3D Tiles, compression meshopt). Nous les avons décodés pour la zone et mesurés, bâtiment par "
             "bâtiment, de la même façon que notre reconstruction locale (BD TOPO, LiDAR HD et roofer, selon la méthode du dépôt IGNfab). L'appariement se fait par "
             "l'identifiant <code>cleabs</code> de la BD TOPO, présent des deux côtés. Les deux modèles sont passés en Lambert-93.</p>")
    P.append("<p>Mesures : point haut et point bas (altitudes extrêmes) ; surface de toit (surface projetée des faces du toit) ; volume sous le toit ; hauteur moyenne "
             "du toit (volume divisé par surface, peu sensible aux pointes isolées) ; surface de murs.</p>")

    P.append("<h2>2. Couverture</h2><div class='defil'><table><thead><tr><th>Bâtiments</th><th class='n'>nombre</th></tr></thead><tbody>")
    for lib, k in (("Notre calcul : bâtiments BD TOPO dans la zone", "nos_batiments"), ("dont reconstruits en 3D", "nos_batiments_en_3d"),
                   ("dont sans 3D (emprise seule)", "nos_batiments_sans_3d"), ("Communs aux deux (3D des deux côtés)", "communs"),
                   ("Notre 3D absente du site", "nos_3d_absents_du_site"), ("Sans 3D chez nous, présents sur le site", "nos_sans_3d_presents_sur_le_site"),
                   ("Seulement sur le site, dans la zone", "seulement_sur_le_site_dans_la_zone")):
        P.append(f"<tr><td>{lib}</td><td class='n'>{cv[k]}</td></tr>")
    P.append("</tbody></table></div>")
    P.append(f"<p>Une tuile du site est illisible (réponse « interdit ») : ses bâtiments ne sont pas comparés. Un même bâtiment figure parfois dans plusieurs tuiles ; "
             f"la version la plus détaillée est gardée.</p>")

    P.append("<h2>3. Écarts sur les bâtiments communs</h2>")
    P.append("<div class='defil'><table><thead><tr><th>Mesure (site moins nous)</th><th class='n'>médiane</th><th class='n'>90 % des cas entre</th><th>proportion d'écarts</th></tr></thead><tbody>")

    def ligne(lib, s, relatif, seuils, unite):
        fm = (lambda v: f(100 * v, 1, True) + " %") if relatif else (lambda v: f(v, 2, True) + " m")
        lis = " · ".join(f"≤ {(f(float(k) * 100, 0) + ' %') if relatif else (f(float(k), 1) + ' m')} : {pct(v)}" for k, v in s["dans"].items())
        P.append(f"<tr><td>{lib}</td><td class='n'>{fm(s['mediane'])}</td><td class='n'>{fm(s['p05'])} à {fm(s['p95'])}</td><td>{lis}</td></tr>")
    ligne("Point bas", s_bas, False, None, "m")
    ligne("Point haut", s_haut, False, None, "m")
    ligne("Hauteur moyenne du toit", s_hm, False, None, "m")
    ligne("Surface de toit", s_toit, True, None, "")
    ligne("Volume sous le toit", s_vol, True, None, "")
    ligne("Surface de murs", s_mur, True, None, "")
    P.append("</tbody></table></div>")
    P.append("<div class='graphes'><div><h3>Hauteur moyenne du toit</h3>"
             + histogramme(hm, -3, 3, 0.25, "mètres", s_hm["mediane"]) + "</div><div><h3>Surface de toit</h3>"
             + histogramme(tr, -30, 30, 2.5, "pourcents", 100 * s_toit["mediane"]) + "</div></div>")
    P.append("<p class='legende'><span><i style='background:var(--site)'></i>nombre de bâtiments</span><span><i style='background:var(--nous)'></i>médiane</span></p>")
    P.append(image(sortie / "superposition.png", "Superposition : site en bleu transparent, notre reconstruction en rouge.") if rp.get("captures", True) else "")
    P.append("<div class='graphes'>" + (image(sortie / "site.png", "Maillages du site, dans la zone.") + image(sortie / "notre.png", "Notre reconstruction, même vue.")) + "</div>"
             if rp.get("captures", True) else "")

    P.append("<h2>4. Pourquoi des bâtiments sont absents d'un côté</h2>")
    P.append(f"<h3>Nos {len(E['absents'])} bâtiments 3D absents du site</h3>")
    P.append(f"<p>{nb_recents} ont été créés dans la BD TOPO le 21 janvier 2026 (identifiants <code>BATIMENT0000002498480…</code>, même horodatage : une mise à jour "
             f"en bloc). Le bâtiment le plus récent des tuiles du site date du {jour(E['date_max_site'])} : le site repose sur une BD TOPO plus ancienne. "
             f"Les {len(E['absents']) - nb_recents} autres, créés en 2010 et reconstruits en repli LoD 1 chez nous, ne figurent dans aucune des tuiles lues ni dans la tuile illisible : cause inconnue.</p>")
    P.append(f"<h3>Les {len(E['seuls'])} bâtiments présents seulement sur le site</h3>")
    P.append(f"<p>{len([s for s in E['seuls'] if s['dans_bd_actuelle'] is False])} n'existent plus dans la BD TOPO actuelle (interrogation du service WFS de la Géoplateforme) ; "
             f"{nb_proches} d'entre eux ont un objet de 2026 à moins de 15 m, de taille voisine : proximité d'un objet de 2026 (indice par distance seulement ; la comparaison des emprises, juste après, tranche). Trois existent encore mais leur emprise ne touche pas notre zone. Un seul "
             f"(<code>{html.escape(E['sans_3d_site'][0]['cleabs']) if E['sans_3d_site'] else '-'}</code>) existe et touche la zone : roofer n'y a produit aucune 3D chez nous, alors que le site a "
             f"un maillage de {f(E['sans_3d_site'][0]['hauteur_site_m'], 0) if E['sans_3d_site'] else '-'} m de haut.</p>")
    P.append("<div class='defil'><table><thead><tr><th>Bâtiment du site</th><th class='n'>hauteur (m)</th><th>dans la BD TOPO actuelle</th><th>objet 2026 le plus proche</th></tr></thead><tbody>")
    for s in E["seuls"]:
        ex = {True: "<span class='ok'>oui</span>", False: "<span class='att'>non</span>", None: "?"}[s["dans_bd_actuelle"]]
        voisin = (f"<code>{s['voisin_nouveau'][-10:]}</code> à {f(s['distance_m'], 0)} m" if s["voisin_nouveau"] and s["dans_bd_actuelle"] is False else "")
        P.append(f"<tr><td><code>{s['cleabs'][-10:]}</code></td><td class='n'>{f(s['hauteur_site_m'], 1)}</td><td>{ex}</td><td>{voisin}</td></tr>")
    P.append("</tbody></table></div>")

    if EM:
        gl, gr, pb = EM["global"], EM["groupes"], EM["par_batiment"]
        P.append("<h3>Comparaison géométrique des emprises</h3>")
        P.append(f"<p>Un bâtiment découpé en deux ou deux bâtiments fusionnés changent d'identifiant mais gardent la même emprise : on compare donc ce qui est couvert au sol "
                 f"(projection de tous les triangles, cellules de {EM['pas']:g} m), sans tenir compte des identifiants. Dans la zone : {gl['commune_m2']:.0f} m² sont couverts des deux côtés, "
                 f"{gl['seulement_site_m2']:.0f} m² seulement par le site, {gl['seulement_notre_m2']:.0f} m² seulement chez nous (recouvrement {pct(gl['iou'])}). "
                 f"Pour les {pb['n']} bâtiments communs, le recouvrement médian est de {pct(pb['iou_mediane'])} ; il atteint 90 % pour {pct(pb['part_iou_90'])} d'entre eux.</p>")
        def tab(titre_, lignes_, autre):
            P.append(f"<div class='defil'><table><thead><tr><th>{titre_}</th><th class='n'>emprise (m²)</th><th class='n'>couverte par {autre}</th><th>verdict</th><th>objet(s) en face</th></tr></thead><tbody>")
            nom = {"meme_emprise": "<span class='ok'>même emprise</span>", "partielle": "<span class='att'>en partie</span>", "aucun_equivalent": "aucun équivalent"}
            for l in sorted(lignes_, key=lambda l: -l["couvert_par_l_autre"]):
                v = ", ".join(f"<code>{x['cleabs'][-8:]}</code> ({pct(x['part_de_lui'])})" for x in l["voisins"][:3])
                P.append(f"<tr><td><code>{l['cleabs'][-8:]}</code></td><td class='n'>{l['surface_m2']:.0f}</td><td class='n'>{pct(l['couvert_par_l_autre'])}</td><td>{nom[l['classe']]}</td><td>{v}</td></tr>")
            P.append("</tbody></table></div>")
        tab("Notre 3D absente du site", EM["nos_absents"], "le site")
        tab("Seulement sur le site", EM["sites_seuls"], "nous")
        P.append(f"<p>En cumulé, les emprises de nos absents ({gr['nos_absents_m2']:.0f} m²) sont couvertes à {pct(gr['nos_absents_couverts_par_le_site'])} par le site, et celles des seulement-site "
                 f"({gr['sites_seuls_m2']:.0f} m²) à {pct(gr['sites_seuls_couverts_par_nous'])} par nous. Ce qui reste sans équivalent des deux côtés correspond à de vrais ajouts ou suppressions "
                 "(par exemple de grands bâtiments absents du site) et à de petits objets.</p>")

    P.append("<h2>5. Les écarts de hauteur de plus de 1 m</h2>")
    P.append(f"<p>{E['n_gros']} bâtiments sur {E['n_communs']} ont un point haut qui diffère de plus de 1 m : {g['site_plus_bas']} fois le site est plus bas que nous, "
             f"{g['site_plus_haut']} fois plus haut. Dans les {g['n_bas_avec_bdtopo']} cas où nous sommes plus hauts et où la BD TOPO donne une hauteur, notre reconstruction dépasse "
             f"cette hauteur de {f(g['notre_exces_bdtopo_m'], 1, True)} m en médiane, le site de {f(g['site_exces_bdtopo_m'], 1, True)} m.</p>")
    P.append(f"<p>Sur l'ensemble des {bg['n']} bâtiments comparables, les deux modèles sont pourtant aussi proches de la hauteur BD TOPO : écart absolu médian de "
             f"{f(bg['site_mediane_m'], 2)} m pour le site et {f(bg['notre_mediane_m'], 2)} m pour nous ; {pct(bg['site_moins_2m'])} et {pct(bg['notre_moins_2m'])} à moins de 2 m.</p>")
    ag = E["attributs_gros"]
    P.append("<p>Ce qui n'explique pas ces écarts :</p><ul>"
             f"<li>la densité de points chez nous (médiane {f(ag['rf_pt_density']['gros'], 1)} points/m² pour les gros écarts, {f(ag['rf_pt_density']['autres'], 1)} pour les autres) ;</li>"
             "<li>la dalle LiDAR : " + ", ".join(f"{d['gros_ecarts']} sur {d['batiments']} pour la dalle {d['dalle_km'][0]} ; {d['dalle_km'][1]} km" for d in E["par_dalle"] if d["batiments"] >= 10) + " (dalles de plus de 10 bâtiments) ;</li>"
             f"<li>le mode de reconstruction : le résidu de notre toit est à peine plus fort ({f(ag['rf_rmse_lod22']['gros'], 2)} m contre {f(ag['rf_rmse_lod22']['autres'], 2)} m).</li></ul>")
    P.append("<p>Pistes à tester : points du nuage retenus (classe 67 et objets sur les toits), version et réglages de roofer, millésime du LiDAR. "
             "Le champ « paramètres avancés » de l'extension et ce script permettent de comparer des variantes sur la même zone.</p>")

    P.append("<h2>6. Limites</h2><ul>"
             "<li>Une seule zone testée (Saint-Mandé, 500 m).</li><li>Emprises comparées par projection au sol sur une grille : les cellules de bord et les petits objets (moins de quelques m²) sont peu fiables ; l'appariement géométrique ne dit pas quelle version est exacte.</li>"
             "<li>Le site n'a pas de type de face (toit, mur) : son toit est déduit de l'orientation des faces ; chez nous, il vient de l'étiquette CityJSON.</li>"
             "<li>Les surfaces sont mesurées en Lambert-93 des deux côtés : même légère déformation.</li>"
             "<li>La date de création la plus récente vue dans les tuiles est un indice du millésime de la BD TOPO du site, pas sa date officielle.</li></ul>")

    P.append("<h2>7. Refaire l'analyse</h2><pre>python comparer_site.py\npython enquete_ecarts.py\npython rapport_html.py</pre>"
             "<p>Tous les réglages sont dans <code>parametres.toml</code> (zone, tuiles, seuils, navigateur, sortie). Un autre calcul : "
             "<code>--resultat &lt;dossier&gt;</code>.</p>")
    P.append(f"<footer>Données : IGN (BD TOPO, LiDAR HD, bâtiments 3D) via la Géoplateforme. Reconstruction locale avec roofer 1.0.0. Rapport produit le {date}.</footer></main></body></html>")
    page = sortie / "analyse_comparaison.html"
    page.write_text("".join(P), encoding="utf-8")
    print(f"Page : {page} ({page.stat().st_size / 1e6:.1f} Mo)")
    if rp.get("pdf", True):
        navigateur = cs.trouver_navigateur(c)
        pdf = sortie / "analyse_comparaison.pdf"
        pdf.unlink(missing_ok=True)
        profil = tempfile.mkdtemp(prefix="rapport_navigateur_")
        subprocess.run([navigateur, "--headless=new", f"--user-data-dir={profil}", "--no-first-run", "--disable-gpu",
                        "--no-pdf-header-footer", f"--print-to-pdf={pdf}", page.as_uri()],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120)
        if pdf.is_file():
            print(f"PDF  : {pdf} ({pdf.stat().st_size / 1e6:.1f} Mo)")
        else:
            print("PDF non produit (navigateur en erreur) : ouvrez la page et imprimez-la en PDF.")


if __name__ == "__main__":
    main()
