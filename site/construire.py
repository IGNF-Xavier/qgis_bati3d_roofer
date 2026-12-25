"""Construit le site statique (GitHub Pages) a partir des textes du depot.

    python site/construire.py <dossier_de_sortie>

Sources : site/tutoriel.md, docs/DOCUMENTATION.md, les captures de site/img et docs/.
Aucune bibliotheque a installer. Le resultat est publie sur la branche gh-pages.
"""
import html
import json
import re
import shutil
import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
DEPOT = "https://github.com/IGNF-Xavier/qgis_bati3d_roofer"
PAGES = [("index.html", "Accueil"), ("tutoriel.html", "Tutoriel"), ("video.html", "Vidéo"),
         ("documentation.html", "Documentation"), ("captures.html", "Captures")]


def ancre(texte):
    """Meme regle que GitHub : les liens internes marchent dans le depot et sur le site."""
    t = re.sub(r"[^\w\- ]", "", texte.strip().lower())
    return t.replace(" ", "-")


def lien(cible):
    for a, b in (("../README.md#", DEPOT + "/blob/main/README.md#"),
                 ("../comparaison/LISEZ-MOI.txt", DEPOT + "/blob/main/comparaison/LISEZ-MOI.txt"),
                 ("../comparaison", DEPOT + "/tree/main/comparaison")):
        if cible.startswith(a):
            return b + cible[len(a):]
    return cible


def en_ligne(t):
    codes = []

    def garder(m):
        codes.append("<code>%s</code>" % html.escape(m.group(1)))
        return "\0%d\0" % (len(codes) - 1)

    t = re.sub(r"`([^`]+)`", garder, t)
    t = re.sub(r"<(https?://[^>]+)>", r"[\1](\1)", t)
    t = html.escape(t, quote=False)
    t = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", lambda m: '<a href="%s">%s</a>' % (lien(m.group(2)), m.group(1)), t)
    t = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", t)
    return re.sub("\0(\\d+)\0", lambda m: codes[int(m.group(1))], t)


def figure(alt, src, legende):
    if not src.startswith("img/"):
        src = "img/" + src
    return ('<figure><a class="zoom" href="%s"><img src="%s" alt="%s" loading="lazy"></a>'
            '<figcaption>%s</figcaption></figure>' % (src, src, html.escape(alt), html.escape(legende or alt)))


def convertir(md):
    """Sous-ensemble de Markdown utilise dans le depot. Renvoie (html, sommaire)."""
    L, out, sommaire, i = md.splitlines(), [], [], 0
    while i < len(L):
        l = L[i]
        if l.startswith("```"):
            bloc = []
            i += 1
            while not L[i].startswith("```"):
                bloc.append(L[i])
                i += 1
            out.append("<pre><code>%s</code></pre>" % html.escape("\n".join(bloc)))
        elif m := re.match(r"(#{1,3}) (.*)", l):
            n, titre = len(m.group(1)), m.group(2)
            ident = ancre(titre)
            if n == 2:
                sommaire.append((ident, titre))
            out.append('<h%d id="%s">%s</h%d>' % (n, ident, en_ligne(titre), n))
        elif m := re.match(r'!\[([^\]]*)\]\((\S+?)(?: "([^"]*)")?\)$', l):
            out.append(figure(*m.groups()))
        elif l.startswith("|"):
            rangs = []
            while i < len(L) and L[i].startswith("|"):
                rangs.append([c.strip() for c in L[i].strip("|").split("|")])
                i += 1
            i -= 1
            tete = "".join("<th>%s</th>" % en_ligne(c) for c in rangs[0])
            corps = "".join("<tr>%s</tr>" % "".join("<td>%s</td>" % en_ligne(c) for c in r) for r in rangs[2:])
            out.append('<div class="defile"><table><thead><tr>%s</tr></thead><tbody>%s</tbody></table></div>' % (tete, corps))
        elif re.match(r"(- |\d+\. )", l):
            balise = "ul" if l.startswith("- ") else "ol"
            points = []
            while i < len(L) and (re.match(r"(- |\d+\. )", L[i]) or (points and L[i].startswith("  ") and L[i].strip())):
                if m := re.match(r"(?:- |\d+\. )(.*)", L[i]):
                    points.append(m.group(1))
                else:
                    points[-1] += " " + L[i].strip()
                i += 1
            i -= 1
            out.append("<%s>%s</%s>" % (balise, "".join("<li>%s</li>" % en_ligne(p) for p in points), balise))
        elif l.startswith(">"):
            out.append("<blockquote>%s</blockquote>" % en_ligne(l.lstrip("> ")))
        elif l.strip():
            para = [l]
            while i + 1 < len(L) and L[i + 1].strip() and not re.match(r"(#|\||- |\d+\. |```|!\[|>)", L[i + 1]):
                i += 1
                para.append(L[i])
            out.append("<p>%s</p>" % en_ligne(" ".join(para)))
        i += 1
    return "\n".join(out), sommaire


def page(fichier, titre, corps, sommaire=()):
    nav = "".join('<a href="%s"%s>%s</a>' % (f, ' aria-current="page"' if f == fichier else "", n) for f, n in PAGES)
    cote = ""
    if sommaire:
        cote = '<aside><p>Sur cette page</p>%s</aside>' % "".join(
            '<a href="#%s">%s</a>' % (a, html.escape(t)) for a, t in sommaire)
    k = [f for f, _ in PAGES].index(fichier)
    suite = '<nav class="suite">%s%s</nav>' % (
        '<a href="%s">← %s</a>' % PAGES[k - 1] if k else "<span></span>",
        '<a href="%s">%s →</a>' % PAGES[k + 1] if k + 1 < len(PAGES) else "<span></span>")
    return f"""<!doctype html>
<html lang="fr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{titre} — Bâtiments 3D (roofer)</title>
<link rel="stylesheet" href="style.css">
</head>
<body>
<header>
<a class="marque" href="index.html">Bâtiments 3D <span>expérimental</span></a>
<nav>{nav}<a href="{DEPOT}">GitHub</a></nav>
</header>
<div class="cadre{' avec-sommaire' if sommaire else ''}">
{cote}
<main>
{corps}
{suite}
</main>
</div>
<footer>Extension expérimentale, non officielle — licence GPL v3. Données : IGN.
Reconstruction : <a href="https://github.com/3DBAG/roofer">roofer</a>.</footer>
<dialog id="loupe"><img alt=""></dialog>
<script>
const d = document.getElementById("loupe");
document.querySelectorAll("a.zoom").forEach(a => a.addEventListener("click", e => {{
  e.preventDefault(); d.querySelector("img").src = a.href;
  d.querySelector("img").alt = a.querySelector("img").alt; d.showModal(); }}));
d.addEventListener("click", () => d.close());
</script>
</body>
</html>
"""


ACCUEIL = f"""<section class="heros">
<h1>Les bâtiments d'une zone en 3D, depuis QGIS</h1>
<p>Une adresse suffit : l'extension télécharge la BD TOPO et le LiDAR HD de la Géoplateforme,
reconstruit les toits et les murs avec roofer, et affiche le résultat. Sous Windows, sans Docker.</p>
<p class="boutons"><a class="bouton" href="tutoriel.html">Commencer le tutoriel</a>
<a class="bouton second" href="{DEPOT}/releases">Télécharger</a></p>
<p class="note">Version expérimentale, non officielle. Testée sous Windows 11 avec QGIS 3.44.8 et 3.44.16.</p>
</section>
{figure("Vue 3D dans le navigateur", "navigateur.jpg", "Saint-Mandé : vue 3D produite par l'extension")}
<div class="cartes">
<a href="tutoriel.html"><h2>Tutoriel</h2><p>Votre premier quartier en six étapes.</p></a>
<a href="documentation.html"><h2>Documentation</h2><p>Installation, formats, 3D Tiles, traitements, paramètres, dépannage.</p></a>
<a href="video.html"><h2>Vidéo</h2><p>Le tutoriel filmé et sous-titré, en 2 min 20.</p></a>
<a href="captures.html"><h2>Captures</h2><p>Le panneau, la carte, les vues 3D.</p></a>
</div>
<h2>Ce que vous obtenez</h2>
<ul>
<li><strong>CityJSON</strong> : le modèle 3D complet, en LoD 2.2.</li>
<li><strong>GeoPackage</strong> et <strong>GeoJSON</strong> : pour les SIG et les outils web.</li>
<li><strong>3D Tiles</strong> : pour la diffusion et la visualisation 3D.</li>
</ul>
<p>Le réglage de la reconstruction reprend le dépôt
<a href="https://github.com/ignfab/roofer-with-ignf-datasets">ignfab/roofer-with-ignf-datasets</a>
— <a href="{DEPOT}#paramétrage-et-sources">tableau des réglages et de leurs sources</a>.</p>"""

CAPTURES = "<h1>Captures</h1>\n<p>Cliquez sur une image pour l'agrandir.</p>\n<div class='galerie'>%s</div>" % "".join(
    figure(*f) for f in (
        ("Panneau de l'extension", "panneau.png", "Le panneau « Bâtiments 3D »"),
        ("Carte 2D", "carte2d.jpg", "Résultat sur l'orthophoto (la zone pixellisée l'est à la source)"),
        ("Vue navigateur", "navigateur.jpg", "Vue 3D dans le navigateur, avec les routes"),
        ("Vue 3D de QGIS", "vue3d_qgis.png", "3D Tiles dans la vue 3D de QGIS")))


VIDEO = ('<figure><video controls preload="metadata" playsinline poster="video/affiche.jpg">'
         '<source src="video/batiments3d.mp4" type="video/mp4">'
         '<a href="video/batiments3d.mp4">Télécharger la vidéo</a></video>'
         '<figcaption>Tutoriel en vidéo (2 min 20, sous-titrée, sans son)</figcaption></figure>')


def page_video():
    chapitres = json.loads((RACINE / "site" / "video" / "chapitres.json").read_text(encoding="utf-8"))
    liste = "".join('<li><button type="button" data-t="%d">%d:%02d</button> <strong>%s</strong><br>%s</li>'
                    % (c["debut"], c["debut"] // 60, c["debut"] % 60, html.escape(c["titre"]),
                       html.escape(c["texte"], quote=False)) for c in chapitres)
    return ("<h1>Tutoriel en vidéo</h1>" + VIDEO
            + "<p class='note'>Filmé dans QGIS et Edge, sur un profil neuf ; les clics sont joués par "
              "un script et le curseur est redessiné. Les attentes sont accélérées au montage. Données : IGN.</p>"
            + "<h2 id='chapitres'>Chapitres</h2><ol class='chapitres'>" + liste + "</ol>"
            + "<p>La même démarche, à suivre pas à pas : <a href='tutoriel.html'>tutoriel écrit</a>.</p>"
            + "<script>document.querySelectorAll('[data-t]').forEach(b => b.addEventListener('click', () => {"
              "const v = document.querySelector('video'); v.currentTime = +b.dataset.t; v.play(); "
              "v.scrollIntoView({block: 'center'}); }));</script>")


def main(sortie):
    sortie.mkdir(parents=True, exist_ok=True)
    (sortie / "img").mkdir(exist_ok=True)
    for f in (RACINE / "site" / "img").iterdir():
        shutil.copy(f, sortie / "img" / f.name)
    shutil.copytree(RACINE / "site" / "video", sortie / "video", dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns("*.json"))
    shutil.copy(RACINE / "docs" / "vue3d_qgis.png", sortie / "img" / "vue3d_qgis.png")
    for nom in ("modele_dialogue.png", "modeleur.png"):
        shutil.copy(RACINE / "docs" / nom, sortie / "img" / nom)
    shutil.copy(RACINE / "site" / "style.css", sortie / "style.css")
    (sortie / ".nojekyll").write_text("")
    pages = {"index.html": page("index.html", "Accueil", ACCUEIL),
             "video.html": page("video.html", "Vidéo", page_video()),
             "captures.html": page("captures.html", "Captures", CAPTURES)}
    for fichier, titre, source in (("tutoriel.html", "Tutoriel", RACINE / "site" / "tutoriel.md"),
                                   ("documentation.html", "Documentation", RACINE / "docs" / "DOCUMENTATION.md")):
        md = source.read_text(encoding="utf-8")
        # le sommaire ecrit dans le Markdown fait double emploi avec la colonne du site
        md = re.sub(r"(?m)^- \[\d+\. [^\]]+\]\(#[^)]+\)\n", "", md)
        corps, sommaire = convertir(md)
        if fichier == "tutoriel.html":
            corps = corps.replace("</h1>", "</h1>" + VIDEO, 1)
        pages[fichier] = page(fichier, titre, corps, sommaire)
    for nom, contenu in pages.items():
        (sortie / nom).write_text(contenu, encoding="utf-8")
    # controle : chaque lien interne et chaque image existent
    erreurs = []
    ids = {n: set(re.findall(r' id="([^"]+)"', c)) for n, c in pages.items()}
    for nom, contenu in pages.items():
        for cible in re.findall(r'(?:href|src|poster)="([^"]+)"', contenu):
            if cible.startswith("http"):
                continue
            chemin, _, fragment = cible.partition("#")
            chemin = chemin or nom
            if not (sortie / chemin).is_file() or (fragment and fragment not in ids.get(chemin, ())):
                erreurs.append(f"{nom} -> {cible}")
    print(f"{len(pages)} pages ; liens casses : {erreurs or 'aucun'}")
    return 1 if erreurs else 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
