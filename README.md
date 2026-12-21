# MCP Recherche d’entreprises — Liminalab

Interroger l’API publique Recherche d’entreprises depuis un assistant compatible MCP : recherche, qualification, prospection, analyse et exports CSV, Excel, ODS et Parquet.

Version **1.2.0**, préparée le 23 octobre 2026 à partir du package du 15 octobre. Ajouts : reprise HTTP 429 avec délai partagé, bilan des collectes et exports personnalisables. Cette archive ne déploie aucune modification sur le Raspberry.

Archive GitLab préparée le 21 décembre 2026 à partir de la version 1.2.0 conservée. Le code métier reste inchangé ; la copie n’a pas été comparée au système de fichiers du Raspberry en service.

Voir [la notice de mise à jour](docs/MISE_A_JOUR_1.2.md).

## Ce que permet le MCP

| Outil | Usage |
|---|---|
| `capacites` | Décrire les possibilités et limites |
| `rechercher_identifiant` | Rechercher un SIREN ou SIRET |
| `rechercher_entreprises` | Recherche multicritère, une page |
| `rechercher_autour` | Recherche géographique autour de coordonnées |
| `prospecter` | Collecte sur plusieurs pages, maximum 500 résultats |
| `analyser_prospection` | Synthèse d’une population, plafond configurable |
| `exporter_prospection` | CSV, XLSX, ODS, Parquet ; choix et ordre des colonnes |
| `colonnes_export_disponibles` | Liste des colonnes sélectionnables |
| `exporter_prospection_csv` | Compatibilité avec les anciens appels CSV |

L’activité filtrée est celle de l’unité légale. Les critères géographiques peuvent correspondre à ses établissements. Pas d’historique ni de situation à date passée. Les données disponibles dépendent de l’API amont ; un SIRET recherché ne constitue pas nécessairement une fiche établissement exhaustive.

## Démarrage rapide — Linux / macOS

Python 3.11 ou supérieur est conseillé. Dans le dossier du projet :

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
python server.py
```

Tester `http://127.0.0.1:8011/health`. Le point d’accès MCP est `http://127.0.0.1:8011/mcp` en Streamable HTTP. Ce serveur ne propose pas de lancement stdio dans cette version. Un assistant distant ne peut pas joindre votre localhost.

Windows PowerShell :

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
.\.venv\Scripts\python.exe server.py
```

## Documentation

- [Installation et configuration](docs/INSTALLATION.md)
- [Utilisation et exemples](docs/UTILISATION.md)
- [Déployer sur un serveur](docs/DEPLOIEMENT.md)
- [Déposer le projet sur GitLab](docs/GITLAB.md)
- [Architecture et limites](docs/TECHNIQUE.md)
- [Provenance et validation](docs/VALIDATION.md)

## Accès et exports

La version fournie ne possède pas d’authentification intégrée. L’exemple écoute seulement sur la boucle locale. Avant exposition publique, prévoir HTTPS et une protection compatible avec le client MCP, y compris pour `/exports`. Les nouveaux exports expirent après 15 minutes par défaut : suppression lors du prochain export ou téléchargement. Les anciens fichiers sans suffixe aléatoire ne sont pas supprimés. Ne jamais publier le dossier `exports` ou un vrai `.env`.

## Développement

```bash
python -m compileall -q server.py
python -c "import server; print('Application importée')"
```

Le pipeline GitLab CI vérifie la syntaxe, l’import et les tests de reprise/collecte/exports, sans interroger l’API. Les dépendances sont bornées mais non verrouillées ; figer les versions après validation dans l’environnement de déploiement.

## Source et droits

API : https://recherche-entreprises.api.gouv.fr/ — documentation : https://recherche-entreprises.api.gouv.fr/docs/

Projet Liminalab — Diane Dufraisy-Couraud. Aucune licence de réutilisation du code n’est attribuée par ce package : en choisir une avant diffusion si la réutilisation est souhaitée. Les conditions des données sources restent distinctes de celles du code.
