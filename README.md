# 🔍 JobBot

Bot de veille pour la **recherche d'emploi et d'alternance**, avec dashboard web interactif.

Scrape plusieurs job boards en parallèle, déduplique les offres, et te laisse suivre tes candidatures depuis une interface simple.

## Fonctionnalités

- **Multi-sources** — Indeed, LinkedIn, Google Jobs, Glassdoor via [JobSpy](https://github.com/speedyapply/JobSpy)
- **Tous types de contrats** — CDI, CDD, alternance, stage, freelance — filtrable depuis le dashboard
- **Dashboard web** — Interface locale sur `http://localhost:5000`, aucune dépendance externe
- **100% configurable depuis l'interface** — Mots-clés, sites, localisation, type de contrat, ancienneté : tout se règle sans toucher au code
- **Déduplication automatique** — Une offre déjà vue ne remonte jamais deux fois (stockage SQLite par URL)
- **Suivi des candidatures** — Chaque offre est marquable : Intéressé·e / Postulé·e / Ignoré
- **Filtres en temps réel** — Par texte (titre, entreprise) et par date de publication
- **Autocomplétion des villes** — Suggestions en temps réel (API geo.api.gouv.fr) pour la localisation

## Installation

```bash
pip install -r requirements.txt
```

> **Note** : ne pas pinner `numpy` dans requirements.txt — JobSpy épingle `numpy==1.26.3`, et un pin incompatible fait résoudre pip vers une version antique de python-jobspy (1.1.13) qui casse le scraping (`hours_old` inconnu).

## Lancement

```bash
# Dashboard (recommandé)
python jobbot.py

# Scraper seul sans dashboard
python jobbot.py --scrape
```

Ouvrir ensuite **http://localhost:5000**.

## Utilisation

1. Clique sur **⚙️ Configurer** pour ouvrir le panneau de paramètres
2. Ajoute tes mots-clés (ex: `développeur Python`, `cybersécurité`, `chef de projet`)
3. Choisis tes sites, ton type de contrat et ta ville
4. Clique **Lancer la recherche**
5. Marque chaque offre comme **Intéressé·e**, **Postulé·e** ou **Ignoré**

## Paramètres disponibles

| Paramètre | Description |
|---|---|
| Mots-clés | Termes de recherche libres |
| Sites | Indeed, LinkedIn, Google Jobs, Glassdoor |
| Type de contrat | Tous / Alternance / Stage / CDI / CDD / Freelance |
| Localisation | Ville cible (ex: `Paris, France`) |
| Résultats / mot-clé | Nombre max d'offres par recherche |
| Ancienneté max | Offres publiées dans les N derniers jours |

## Stack

- **Backend** — Python, Flask, SQLite
- **Scraping** — [JobSpy](https://github.com/speedyapply/JobSpy), pandas
- **Frontend** — HTML/CSS/JS vanilla (embarqué dans Flask, aucune dépendance frontend)

## Structure

```
jobbot.py          # Script principal (scraper + dashboard)
requirements.txt   # Dépendances Python
.gitignore         # Exclut la base de données locale
```
