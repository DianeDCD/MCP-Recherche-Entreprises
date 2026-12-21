# Déposer le projet sur GitLab

GitLab stocke et versionne le code ; le serveur MCP reste à héberger séparément (Raspberry Pi, VPS, etc.).

1. Décompresser l'archive.
2. Créer un projet GitLab vide, par exemple `mcp-recherche-entreprises`, privé pour commencer. Ne pas initialiser avec un autre README.
3. Copier l'URL de clonage HTTPS ou SSH du projet.
4. Depuis le dossier décompressé, exécuter :

```bash
git init -b main
git add .
git status
git commit -m "Ajouter le MCP Recherche d'entreprises v1.2.0"
git remote add origin URL_DU_DEPOT_GITLAB
git push -u origin main
```

Remplacer `URL_DU_DEPOT_GITLAB` par l'URL réelle. Vérifier la présence de `README.md`, `server.py`, `.gitlab-ci.yml`, `.gitignore` et `.env.example` à la racine du dépôt.

La configuration GitLab CI lance les tests sur Python 3.11 et 3.13. Un runner compatible avec les images Docker et disposant d'un accès aux dépendances Python est nécessaire. Le pipeline ne déploie pas le MCP.

Ne jamais committer le vrai fichier `.env`, les exports, les journaux ou les secrets. Choisir et valider une licence avant d'autoriser la réutilisation publique du code.
