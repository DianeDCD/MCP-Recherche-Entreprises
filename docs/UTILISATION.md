> Documentation initiale (1.1.0). Pour les évolutions des exports, bilans et 429, voir [la notice 1.2.0](MISE_A_JOUR_1.2.md). Les indications anciennes sur l’absence de suppression automatique des exports sont remplacées par cette notice.

# Guide d’utilisation

Dans un assistant connecté, essayer :

- « Décris les capacités et limites de ce MCP. »
- « Recherche l’entreprise correspondant au SIREN 453654675. »
- « Recherche les entreprises dont l’activité principale est 62.01Z et ayant une implantation à Versailles. »
- « Recherche les associations à Houilles. »
- « Recherche les entreprises Qualiopi dans les Hauts-de-Seine. »
- « Recherche les PME implantées à Puteaux, avec un maximum de 100 résultats. »
- « Recherche les dirigeants nommés Dupont dans le département 92. »
- « Analyse les activités des entreprises obtenues et précise si la collecte est tronquée. »
- « Exporte cette recherche en CSV, au maximum 1000 résultats. »

Ces exemples sont des demandes à interpréter par l’assistant, pas des résultats garantis. Utiliser les codes géographiques et les filtres des schémas d’outils. Une commune est identifiée par son code INSEE, distinct du code postal.

## Lire les résultats

Une recherche renvoie des unités légales et des établissements correspondants. `activite_principale` filtre l’unité légale : ne pas présenter la liste comme une extraction exacte des activités propres à chaque établissement. Pour cela ou pour une date passée, utiliser le MCP Sirene adapté.

La prospection et les analyses sont plafonnées. Examiner les métadonnées de collecte avant de prétendre à l’exhaustivité. Les effectifs et finances ne sont pas disponibles pour toutes les entreprises.

Les exports sont des fichiers sur le serveur. Le lien exige une base publique configurée et un accès autorisé à la route. Un simple chemin local n’est pas téléchargeable depuis un assistant distant.
