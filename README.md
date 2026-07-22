# 🔍 AlternanceBot

Bot de veille automatique pour la recherche d'alternance, avec dashboard web interactif.

## Fonctionnalités

- **Scraping multi-sources** — Indeed, LinkedIn, Google Jobs, Glassdoor via [JobSpy](https://github.com/speedyapply/JobSpy), et l'API gouvernementale [La Bonne Alternance](https://labonnealternance.apprentissage.beta.gouv.fr/)
- **Dashboard web** — Interface locale sur `http://localhost:5000` pour consulter toutes les offres
- **Configuration depuis le dashboard** — Mots-clés, sites, localisation, ancienneté, tout se règle sans toucher au code
- **Déduplication automatique** — Les offres déjà vues ne sont pas réinsérées (par URL, via SQLite)
- **Suivi des candidatures** — Chaque offre peut être marquée : Intéressé·e / Postulé·e / Ignoré
- **Filtres en temps réel** — Par texte (titre, entreprise) et par date de publication
- **Statistiques** — Compteurs par statut cliquables pour filtrer la vue

## Installation

```bash
pip install -r requirements.txt
```

## Lancement

```bash
# Dashboard (recommandé)
python alternance_bot.py

# Scraper seul (sans dashboard)
python alternance_bot.py --scrape
```

Ouvrir ensuite **http://localhost:5000** dans le navigateur.

## Configuration

Tout se configure directement depuis le dashboard (panneau ⚙️ Configurer) :

| Paramètre | Description |
|---|---|
| Mots-clés | Termes de recherche (ex: `alternance cybersécurité`) |
| Sites | Indeed, LinkedIn, Google Jobs, Glassdoor, HelloWork, LBA |
| Localisation | Ville cible (ex: `Paris, France`) |
| Résultats / mot-clé | Nombre max d'offres récupérées par recherche |
| Ancienneté max | Filtrer les offres publiées dans les N derniers jours |

Les valeurs par défaut sont définies dans `CONFIG` en haut du fichier `alternance_bot.py`.

## La Bonne Alternance (optionnel)

L'API LBA est gratuite mais nécessite une clé :
1. Inscription sur [api.apprentissage.beta.gouv.fr](https://api.apprentissage.beta.gouv.fr/compte/profil)
2. Renseigner la clé dans `CONFIG["lba_api_key"]`

## Stack technique

- **Backend** — Python, Flask, SQLite
- **Scraping** — [JobSpy](https://github.com/speedyapply/JobSpy), pandas
- **Frontend** — HTML/CSS/JS vanilla (embarqué dans Flask)

## Structure

```
alternance_bot.py   # Script principal (scraper + dashboard)
requirements.txt    # Dépendances Python
.gitignore          # Exclut la base de données locale
```
