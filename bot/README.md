# Pont Telegram ↔ Claude Code

Petit service Python qui relaie vos messages Telegram à **Claude Code** (la CLI
`claude`) et vous renvoie les résultats. Vous donnez vos consignes depuis votre
téléphone, Claude Code les exécute sur votre machine, vous recevez la réponse
dans le chat.

---

## ⚠️ Lisez ceci avant tout

Ce bot donne à quiconque peut lui envoyer un message un **accès de type shell**
à la machine qui l'héberge, via Claude Code. Concrètement, il peut :

- Lire et modifier tous les fichiers auxquels l'utilisateur Linux du service
  a accès
- Exécuter des commandes shell arbitraires
- Committer et pousser sur vos dépôts Git
- Dépenser vos crédits API Anthropic

**Mesures de sécurité obligatoires :**

1. **Liste blanche stricte** : seuls les user IDs Telegram listés dans
   `ALLOWED_USER_IDS` sont acceptés. Le bot refuse tout le monde si la liste
   est vide.
2. **Ne jamais committer `.env`** : le fichier `.gitignore` à la racine du dépôt
   l'exclut déjà. Ne retirez pas cette exclusion.
3. **Jeton bot secret** : traitez `TELEGRAM_BOT_TOKEN` comme un mot de passe.
   En cas de fuite, révoquez immédiatement via `/revoke` auprès de
   [@BotFather](https://t.me/BotFather).
4. **Isolation recommandée** : pour un usage en production, faites tourner le
   bot sous un utilisateur Linux dédié (ni root, ni votre compte principal)
   avec un `CLAUDE_WORKING_DIR` limité à un dossier de travail précis.

---

## Prérequis

- **Python 3.10+**
- **Claude Code** installé et authentifié sur la machine hôte. Testez avec
  `claude -p "dis bonjour"` — ça doit répondre sans demander de login.
- **Un bot Telegram** créé via [@BotFather](https://t.me/BotFather) avec son
  jeton.
- **Votre user ID Telegram** (pas votre @username). Récupérable en envoyant un
  message à [@userinfobot](https://t.me/userinfobot).

---

## Installation

```bash
# 1. Cloner le dépôt (si pas déjà fait) et entrer dans bot/
cd ~/Domino-martiniquais-r-gles/bot

# 2. Créer un environnement virtuel Python isolé
python3 -m venv .venv
source .venv/bin/activate

# 3. Installer les dépendances
pip install -r requirements.txt

# 4. Configurer les secrets
cp .env.example .env
# Éditez .env avec votre éditeur préféré et remplissez :
#   TELEGRAM_BOT_TOKEN=...
#   ALLOWED_USER_IDS=votre_user_id_numerique
#   CLAUDE_WORKING_DIR=/chemin/vers/votre/dossier/de/travail
```

---

## Lancer le bot (mode test)

```bash
source .venv/bin/activate
python bridge.py
```

Vous devriez voir :

```
INFO: User IDs autorisés : [123456789]
INFO: Répertoire de travail Claude Code : /home/user/projets
INFO: Binaire Claude Code : claude
INFO: Pont Telegram <-> Claude Code démarré.
```

Ouvrez Telegram, trouvez votre bot (par exemple `@Tiklakbot`), envoyez
`/start`. Si ça répond, tout fonctionne. Testez avec une consigne simple :

```
Liste les fichiers du dossier courant
```

Arrêtez le bot avec `Ctrl+C` quand vous avez fini vos tests.

---

## Lancer le bot en permanence (systemd, Linux)

Pour que le bot tourne en arrière-plan 24 h/24 et redémarre automatiquement en
cas de plantage :

```bash
# 1. Copiez le modèle systemd
sudo cp systemd/claude-telegram-bridge.service /etc/systemd/system/

# 2. Remplacez CHANGE_ME par votre nom d'utilisateur Linux dans le fichier
sudo sed -i "s/CHANGE_ME/$USER/g" /etc/systemd/system/claude-telegram-bridge.service

# 3. Vérifiez les chemins (si votre clone n'est pas dans ~/Domino-martiniquais-r-gles)
sudo nano /etc/systemd/system/claude-telegram-bridge.service

# 4. Activez et démarrez
sudo systemctl daemon-reload
sudo systemctl enable claude-telegram-bridge
sudo systemctl start claude-telegram-bridge

# 5. Vérifiez que tout va bien
sudo systemctl status claude-telegram-bridge
sudo journalctl -u claude-telegram-bridge -f
```

Pour arrêter : `sudo systemctl stop claude-telegram-bridge`.
Pour désactiver au boot : `sudo systemctl disable claude-telegram-bridge`.

---

## Commandes Telegram

| Commande | Effet |
|----------|-------|
| `/start` | Message d'accueil et vérification d'autorisation |
| `/help` | Exemples de consignes et info sur la configuration |
| `/whoami` | Affiche votre user ID et votre statut |
| `/pwd` | Affiche le répertoire de travail de Claude Code |
| `/cancel` | Interrompt la tâche en cours |
| *(tout autre texte)* | Envoyé tel quel comme prompt à Claude Code |

---

## Fonctionnement interne

1. Le bot reçoit un message Telegram.
2. Il vérifie que `user_id ∈ ALLOWED_USER_IDS`. Sinon, silence.
3. Il lance un sous-processus :
   ```
   claude -p "<votre message>" --output-format text --dangerously-skip-permissions
   ```
   dans `CLAUDE_WORKING_DIR`.
4. Il attend la sortie (avec un timeout configurable).
5. Il renvoie la sortie au chat, découpée en blocs de ≤4000 caractères si elle
   est longue.

Le flag `--dangerously-skip-permissions` est **nécessaire** car il n'y a pas
d'utilisateur interactif pour approuver les outils au fur et à mesure. Cela
rend la liste blanche `ALLOWED_USER_IDS` d'autant plus critique.

---

## Dépannage

**Le bot répond "Accès refusé"**
→ Envoyez `/whoami`, copiez le user ID affiché, ajoutez-le à `ALLOWED_USER_IDS`
dans `.env`, redémarrez le service.

**"Commande Claude Code introuvable"**
→ Le `PATH` du service ne contient pas `claude`. Soit vous mettez son chemin
absolu dans `CLAUDE_CLI=/chemin/vers/claude` dans `.env`, soit vous ajoutez
`Environment="PATH=..."` au service systemd.

**Claude répond "Not authenticated"**
→ Lancez `claude` interactivement une fois avec l'utilisateur Linux qui fait
tourner le service, pour faire le login. Puis relancez le service.

**Le bot ne répond plus**
→ `sudo journalctl -u claude-telegram-bridge -n 100` pour voir les logs
récents.

**Coûts API élevés**
→ Chaque message déclenche une exécution complète de Claude Code. Vérifiez
votre usage dans la console Anthropic et n'ouvrez l'accès qu'à vous.

---

## Notes

- Ce code est ajouté au dépôt `Domino-martiniquais-r-gles` par commodité mais
  n'a pas de lien logique avec le contenu HTML principal (les règles du domino
  martiniquais). Rien n'empêche de le déplacer dans un dépôt dédié plus tard.
- Chaque invocation est **sans état** : Claude Code démarre une nouvelle
  session pour chaque message. Donnez tout le contexte nécessaire dans votre
  consigne, ou utilisez des fichiers intermédiaires dans `CLAUDE_WORKING_DIR`
  pour maintenir un état entre messages.
