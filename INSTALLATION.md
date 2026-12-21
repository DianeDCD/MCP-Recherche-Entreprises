> Documentation initiale (1.1.0). Pour les évolutions des exports, bilans et 429, voir [la notice 1.2.0](MISE_A_JOUR_1.2.md). Les indications anciennes sur l’absence de suppression automatique des exports sont remplacées par cette notice.

# Installation et configuration

Suivre le démarrage du README. Le même code peut tourner sur ordinateur personnel, Raspberry Pi ou VPS Linux. Il faut un accès sortant HTTPS à l’API et un client MCP compatible avec Streamable HTTP.

## Variables de `.env`

| Variable | Rôle / valeur par défaut du code |
|---|---|
| API_BASE_URL | API amont, URL publique DINUM |
| MCP_HOST | Interface d’écoute ; le code utilise 0.0.0.0 si absent, l’exemple recommande 127.0.0.1 |
| MCP_PORT | 8011 |
| PUBLIC_BASE_URL | Base HTTPS publique sans `/mcp`, utilisée pour les liens CSV |
| EXPORT_DIR | Dossier exports à côté du script si absent ; chemin relatif au dossier de travail si renseigné |
| MAX_EXPORT_RESULTS | 5000 résultats maximum par export |
| MAX_ANALYSIS_RESULTS | 1000 résultats maximum par analyse |
| REQUEST_TIMEOUT | 30 secondes par appel HTTP |
| MIN_REQUEST_INTERVAL | 0.16 seconde entre départs des appels, par processus |
| USER_AGENT | Identifiant technique envoyé à l’API |

Avec `PUBLIC_BASE_URL=https://entreprises.exemple.fr`, connecter l’assistant à `https://entreprises.exemple.fr/mcp`. Les exports pointent vers `https://entreprises.exemple.fr/exports/...`. Ne pas utiliser l’adresse de l’instance Liminalab pour une installation indépendante.

## Dépannage

- Import `mcp.server.mcpserver` introuvable : vérifier que le SDK MCP 2.x est installé dans le bon environnement ; MCP 1.x ne convient pas à ce fichier.
- 429 : quota ou limitation de l’API amont ; augmenter l’intervalle et diminuer la concurrence. Les reprises automatiques ne garantissent pas le succès.
- Health OK mais MCP indisponible : tester le point `/mcp` avec un client MCP, contrôler HTTPS, proxy et compatibilité du transport.
- Export inaccessible : vérifier PUBLIC_BASE_URL, droits d’écriture, route `/exports` et éventuelle authentification.
- Port occupé : choisir un autre MCP_PORT et mettre à jour le proxy.
