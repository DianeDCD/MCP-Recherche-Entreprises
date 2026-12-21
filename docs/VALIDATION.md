# Provenance et validation — version 1.2.0

Source : `MCP_Recherche_Entreprises_GitHub.zip`, package du 15 octobre 2026, version déclarée 1.1.0. Cette archive ne contient que l'export CSV ; l'interface MCP connectée exposait également un outil multiformat. Il n'est donc pas possible de garantir que l'archive reflète exactement le serveur actuellement installé. Le code de la présente évolution est fondé sur cette archive, et non sur un téléchargement du Raspberry.

Modifications du 23 octobre : gestion HTTP 429, bilan des traitements multi-pages, exports multiformats et personnalisables, expiration des nouveaux exports, tests et documentation. Aucune modification du Raspberry ou du serveur public.

Validation : Python 3.12, mcp 2.3.0. 14 tests automatisés réussis ; import ASGI ; GET `/health` et POST `/mcp` `tools/list` : HTTP 200, 9 outils déclarés. Les exports XLSX/CSV/ODS/Parquet ont été écrits puis relus, avec vérification des colonnes et des zéros initiaux.

Les appels API sont simulés dans les tests ; pas de validation réseau métier des filtres ni de test sur Raspberry, proxy ou clients IA distants. Les tests HTTP locaux vérifient la publication du schéma d'outils, pas le déploiement public.

## Droits : contrôle préliminaire

Le package source ne contient pas de fichier LICENSE. Aucun extrait du dépôt de Yoan Bernabeu n'a été repris pour cette évolution. L'examen local de `server.py` n'a pas révélé de mention de copyright tiers ; cela ne prouve pas l'absence de réemploi antérieur. L'historique de création du code n'est pas entièrement disponible dans cette archive.

Les bibliothèques conservent leurs propres licences. Métadonnées des versions utilisées dans les tests : mcp 2.3.0 et openpyxl 3.1.5 (MIT), httpx 0.28.1, python-dotenv 1.2.4, uvicorn 0.54.0 et starlette 1.9.0 (BSD-3-Clause), pandas 2.2.3 (BSD 3-Clause), pyarrow 26.0.0 (Apache-2.0). Les métadonnées d'odfpy 1.4.1 déclarent plusieurs licences : vérifier le texte complet de la distribution avant redistribution de celle-ci. Les dépendances transitives ne font pas l'objet d'un inventaire exhaustif ici.

Aucune licence MIT n'est attribuée automatiquement au code de ce projet. Le choix et la validation des mentions avant publication restent à finaliser. Les bibliothèques ne sont pas incluses dans ce ZIP ; elles sont installées séparément. Les conditions des données sources sont distinctes de la licence du code.

## Préparation GitLab — 21 décembre 2026

Archive construite à partir du ZIP sauvegardé v1.2.0 du 23 octobre 2026, sans récupération du serveur Raspberry. Le connecteur actif exposait 8 outils au moment du contrôle, contre 9 dans l'archive : ce ZIP ne doit pas être considéré comme un instantané exact du serveur actif.

Adaptations : remplacement du workflow GitHub par GitLab CI, documentation GitLab et neutralisation d'une adresse d'exemple spécifique au serveur. Aucune modification du comportement métier. Syntaxe Python et intégrité ZIP contrôlées. La réexécution des tests locaux est bloquée par la version MCP présente dans l'environnement de préparation (1.29.0, au lieu de 2.x requis). Le pipeline est fourni pour exécuter les tests avec les dépendances du projet ; il n'a pas été exécuté sur GitLab.
