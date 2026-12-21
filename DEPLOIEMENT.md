> Documentation initiale (1.1.0). Pour les évolutions des exports, bilans et 429, voir [la notice 1.2.0](MISE_A_JOUR_1.2.md). Les indications anciennes sur l’absence de suppression automatique des exports sont remplacées par cette notice.

# Déployer sur Raspberry Pi ou VPS

Exemple Debian/Ubuntu, à adapter aux chemins locaux. Installer Python, le module venv et Git. Copier le projet dans `/opt/mcp-recherche-entreprises` et donner ce dossier à un compte de service dédié `mcp-entreprises` sans privilèges administrateur. Créer l’environnement `.venv`, installer les dépendances et préparer `.env` avec les instructions du README.

Le modèle systemd dans `deploy/` suppose ces chemins et cet utilisateur. Ne pas l’installer sans les avoir préparés.

```bash
sudo cp deploy/mcp-recherche-entreprises.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now mcp-recherche-entreprises
sudo systemctl status mcp-recherche-entreprises
sudo journalctl -u mcp-recherche-entreprises -n 50 --no-pager
```

Placer un proxy HTTPS devant `127.0.0.1:8011`, avec un sous-domaine dédié. Exemple minimal Caddy dans `deploy/Caddyfile.example` : remplacer le domaine et configurer son DNS. Le port 8011 reste local. Le proxy doit transmettre les en-têtes MCP et les réponses sans couper les longues requêtes.

## Authentification

Le serveur fourni est inchangé et ne contrôle pas les identités. Le modèle Caddy ajoute uniquement HTTPS, pas l’authentification. Pour le CDME, une authentification Microsoft/Entra ou par clé demande une configuration et/ou du code supplémentaires, suivis de tests avec l’assistant choisi. Un portail de connexion web seul n’est pas forcément compatible MCP.

Protéger également les téléchargements CSV : une clé dans les appels MCP n’est pas automatiquement transmise lors de l’ouverture d’un lien dans le navigateur. Définir une politique d’accès et de rétention des exports avant ouverture aux membres.

## Exploitation

Conserver un seul processus pour que l’espacement actuel des appels reste partagé. Plusieurs processus ou copies ne partagent pas leur verrou de débit. Surveiller les 429, l’espace disque et les erreurs. Sauvegarder la configuration hors Git et gérer la suppression des exports. Les CSV ne disposent pas de cloisonnement par utilisateur ; les noms peuvent être réutilisés et écraser un export existant.
