> Documentation initiale (1.1.0). Pour les évolutions des exports, bilans et 429, voir [la notice 1.2.0](MISE_A_JOUR_1.2.md). Les indications anciennes sur l’absence de suppression automatique des exports sont remplacées par cette notice.

# Architecture

Assistant → HTTPS/proxy éventuel → serveur ASGI Uvicorn → SDK MCP 2.x → API Recherche d’entreprises.

Routes : `/mcp` (Streamable HTTP, stateless, JSON), `/health` (état du processus, sans test de l’API), `/exports/{filename}` (CSV).

Le code espace les appels avec un verrou asyncio et réessaie jusqu’à cinq fois après des 429, en tenant compte d’un Retry-After numérique. Il ne possède pas de quota par utilisateur, de cache partagé, ni de mécanisme d’authentification. Chaque page de résultats peut nécessiter un appel amont ; une demande IA n’est pas équivalente à un seul appel API.

Le fichier `server.py` reste la source de vérité pour les paramètres et schémas des outils. L’API évolue indépendamment : consulter https://recherche-entreprises.api.gouv.fr/docs/ pour ses règles actuelles.

La consommation disque provient surtout des CSV. Ce MCP n’utilise pas les stocks Parquet Sirene. Le service est léger pour les recherches usuelles, mais la capacité réelle dépend des usages et quotas amont.
