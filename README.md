# 🔍 JobBot

Bot de veille pour la **recherche d'emploi**, avec dashboard web local.

Scrape plusieurs job boards en une recherche, déduplique les offres, et te laisse suivre tes candidatures depuis une interface simple — le tout dans un seul fichier Python.

![Dashboard JobBot](docs/screenshot.png)

## Fonctionnalités

- **Multi-sources** — Indeed, LinkedIn, Google Jobs, Glassdoor via [JobSpy](https://github.com/speedyapply/JobSpy)
- **Tous types de contrats** — CDI, CDD, alternance, stage, freelance — filtrable depuis le dashboard
- **Dashboard web** — Interface locale sur `http://localhost:5000`, HTML/CSS/JS vanilla embarqué dans Flask
- **100 % configurable depuis l'interface** — Mots-clés, sites, localisation, type de contrat, rayon, ancienneté : tout se règle sans toucher au code
- **Déduplication automatique** — Une offre déjà vue ne remonte jamais deux fois (stockage SQLite, unicité par URL)
- **Suivi des candidatures** — Chaque offre est marquable : Intéressé·e / Postulé·e / Ignoré (avec rétablissement)
- **Filtres en temps réel** — Par statut (cartes statistiques cliquables), par texte (titre, entreprise) et par date de publication
- **Autocomplétion des villes** — Suggestions en temps réel via l'API geo.api.gouv.fr, sans clé

## Installation

Python 3.10+ requis.

```bash
pip install -r requirements.txt
```

> **Note** : ne pas pinner `numpy` dans requirements.txt — JobSpy épingle `numpy==1.26.3`, et un pin incompatible fait résoudre pip vers une version antique de python-jobspy qui casse le scraping (`hours_old` inconnu).

## Lancement

```bash
# Dashboard (recommandé)
python jobbot.py

# Scraper seul, sans dashboard (utilisable en tâche planifiée)
python jobbot.py --scrape
```

Ouvrir ensuite **http://localhost:5000** (port modifiable avec `--port`).

## Utilisation

1. Clique sur **Configurer** pour ouvrir le panneau de paramètres
2. Ajoute tes mots-clés (ex : `développeur Python`, `cybersécurité`)
3. Choisis tes sites, ton type de contrat et ta ville
4. Clique **Lancer la recherche** (compte 1 à 3 minutes)
5. Marque chaque offre : **⭐ Intéressé·e**, **✅ Postulé·e** ou **✗ Ignorer**

Les offres sont conservées dans `jobbot.db` (SQLite, exclu du repo) : tu peux relancer la même recherche sans créer de doublons ni perdre tes statuts.

## Paramètres

| Paramètre | Description |
|---|---|
| Mots-clés | Termes de recherche libres, cumulables |
| Sites | Indeed, LinkedIn, Google Jobs, Glassdoor |
| Type de contrat | Tous / CDI / CDD / Alternance / Stage / Freelance |
| Localisation | Ville cible avec autocomplétion (ex : `Marseille, France`) |
| Résultats / mot-clé | Nombre max d'offres par recherche et par mot-clé |
| Rayon | Distance de recherche autour de la ville (km) |
| Ancienneté | Offres publiées dans les N derniers jours |

## Stack

- **Backend** — Python, Flask, SQLite
- **Scraping** — [JobSpy](https://github.com/speedyapply/JobSpy), pandas
- **Frontend** — HTML/CSS/JS vanilla embarqué (Public Sans via Google Fonts), aucune dépendance frontend

## Structure

```
jobbot.py          # Tout : scraper + API Flask + dashboard
requirements.txt   # Dépendances Python
docs/              # Capture d'écran du README
```

## Crédits

Basé sur [JobBot](https://github.com/czM000/JobBot) de czM000, repris et retravaillé (refonte du dashboard, corrections du scraping, nettoyage).

## Licence

[MIT](LICENSE)
