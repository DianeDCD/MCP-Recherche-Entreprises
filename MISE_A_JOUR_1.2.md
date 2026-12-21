# Mise à jour 1.2.0 — 23 octobre 2026

## Changements

### Gestion des 429

Les appels sortants sont espacés par `MIN_REQUEST_INTERVAL` (0,16 seconde par défaut). La pause demandée par `Retry-After` est commune aux demandes du même processus : les autres conversations n'ignorent donc pas le délai de reprise.

`Retry-After` accepte des secondes ou une date HTTP. Sans valeur valide, les délais croissent : 1, 2, 4, 8 secondes. Au maximum `MAX_API_ATTEMPTS=5` tentatives par page, appel initial compris. Pas d'attente inutile après la dernière tentative. Si le délai demandé dépasse `MAX_RETRY_WAIT=60`, le traitement s'arrête et invite à relancer plus tard, sans rappeler l'API avant l'échéance.

Ce dispositif ne supprime pas le quota de l'API. Il coordonne un seul processus ; conserver un seul worker Uvicorn. Les appels provenant d'autres applications sur la même IP ne sont pas coordonnés.

### Bilan des traitements multi-pages

`prospecter`, `analyser_prospection`, `exporter_prospection` et l'ancien export CSV retournent :

- `statut` : `complet`, `partiel` ou `echec` ;
- `extraction_complete`, `motif_arret`, `erreurs` ;
- `total_results_api`, `resultats_recuperes`, `limite_appliquee` ;
- `pages_parcourues` : pages réellement reçues, et `page_arret` ;
- `appels_api` : tentatives HTTP, reprises comprises ;
- `reponses_429`, `nouvelles_tentatives_429` ;
- `duree_secondes`, `filtres_appliques`.

Une erreur réseau, HTTP ou JSON conserve les pages déjà reçues. Si la limite locale est inférieure au total annoncé, l'extraction est partielle. Le total reste celui de l'API ; la population peut évoluer pendant la collecte. Une analyse partielle décrit seulement les résultats reçus. `page_arret` est un diagnostic, pas un curseur de reprise automatique.

Les recherches unitaires et les recherches d'une seule page conservent leurs réponses habituelles ; elles bénéficient aussi de la nouvelle gestion des 429.

### Exports personnalisés

Outil : `exporter_prospection`.

- `format` : `csv` (défaut), `xlsx`, `excel` (alias de xlsx), `ods`, `parquet`.
- `colonnes` : liste ordonnée des noms retournés par `colonnes_export_disponibles` ; omettre pour tout exporter. Une liste vide, un doublon ou une colonne inconnue est refusé avant les appels API.
- `nom_fichier` : préfixe facultatif ; un identifiant aléatoire évite les collisions.
- Les critères de recherche et `nombre_max` sont conservés.

Exemple de paramètres :

```json
{
  "code_commune": ["78311"],
  "categorie_entreprise": ["PME"],
  "etat_administratif": "A",
  "format": "xlsx",
  "colonnes": ["nom_complet", "siren", "adresse_siege", "dirigeants"],
  "nombre_max": 1000
}
```

Exemple en conversation : « Exporte les PME actives à Houilles en Excel, avec uniquement le nom, le SIREN, l'adresse du siège et les dirigeants, dans cet ordre. »

Une ligne représente une entreprise, l'adresse exportée est celle de son siège. Les dirigeants sont réunis dans une cellule (jusqu'à 10, comportement préexistant). Les finances restent un champ JSON. Les identifiants et codes postaux sont conservés en texte dans XLSX/ODS/Parquet ; à l'import CSV, choisir explicitement le type texte pour conserver les zéros. Les textes ressemblant à des formules sont préfixés par une apostrophe dans les formats destinés aux tableurs.

`exporter_prospection_csv` est conservé pour les anciens clients. Les fichiers expirent après `EXPORT_TTL_SECONDS=900` secondes par défaut ; le nettoyage s'effectue au prochain export ou téléchargement. Aucun export ancien n'est supprimé automatiquement si son nom ne correspond pas au nouveau format. Le lien contient un identifiant aléatoire mais ne remplace pas une authentification.

## Installation sur le Raspberry existant

1. Identifier le dossier, l'environnement Python et le nom exact du service en place. Ne pas appliquer les chemins `/opt` de l'exemple systemd s'ils ne correspondent pas à ton installation.
2. Sauvegarder l'ancien `server.py`, `requirements.txt` et `.env` dans un dossier daté, hors du répertoire publié.
3. Copier le nouveau `server.py` et `requirements.txt` dans le dossier existant. Garder le `.env`, le proxy et le service existants : ne pas remplacer `.env` par `.env.example`.
4. Dans l'environnement virtuel existant, installer les dépendances :

```bash
python -m pip install -r requirements.txt
python -m py_compile server.py
python -c "import server; print(server.capacites()['version_mcp'])"
```

Le résultat attendu est `1.2.0`. `python` doit ici désigner l'interpréteur du service, après activation de son environnement virtuel. Les dépendances de Parquet peuvent demander de la place sur la carte SD ; utiliser des paquets binaires compatibles avec l'architecture et Python, et vérifier l'installation avant redémarrage.

5. Redémarrer le service existant, contrôler son journal et `/health` (version `1.2.0`). Rafraîchir la connexion MCP pour découvrir les 9 outils.
6. Recetter un petit export dans chaque format, puis la sélection des colonnes et le bilan. Éviter de provoquer volontairement des 429 en production : les tests simulent ce cas.

Retour arrière : restaurer le code sauvegardé puis redémarrer le même service. Aucun changement de schéma de base ni migration de données.

## Vérifications locales

```bash
python -m unittest discover -s tests -v
```

14 tests couvrent les 429, le délai partagé, l'épuisement des tentatives, les extractions partielles, les limites, les 4 formats, l'ordre des colonnes, les identifiants avec zéros initiaux et la compatibilité CSV. Import ASGI et endpoints `/health` et `/mcp` validés en local. Aucun test réel sur le Raspberry ni sur le proxy public n'a été effectué.
