# hub-web

Pages **publiques** (sans connexion) de mon site personnel : accueil, à propos, contact et projets.

Ce repo ne contient ni authentification ni base de données. Il demande au service **`auth`**
(autre repo, Keycloak) si le visiteur est connecté, et envoie les utilisateurs connectés vers **`hub-app`**
(3e repo). Sans configuration de connexion, c'est un site 100 % public.

## Démarrage rapide

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env            # optionnel en local

flask --app hub_web run --debug --port 5002   # http://localhost:5002 (5000 = auth, 5001 = hub-app)
pytest                          # tests
flask --app hub_web todo        # liste les « A COMPLETER » restants
```

## Structure

```
hub_web/
├── __init__.py        create_app() : config, contenu, blueprints, erreurs, commande `todo`
├── config.py          variables d'environnement
├── content.py         lecture de content/ (Project, ContentStore, validation)
├── auth.py            « connecté ? » : appel à auth /api/me avec le cookie de session
├── contact.py         validation + anti-spam du formulaire
├── notifications.py   envoi ntfy
├── routes/
│   ├── pages.py       /, /apropos, /contact, /contact/send, /healthz, /robots.txt, /sitemap.xml
│   └── projets.py     /projets/, /projets/<slug>/, /projets/<parent>/<slug>/
├── templates/         base.html, pages, projets/ (hub, project, composants)
└── static/            css/, js/, img/
content/projets/       ← le contenu : un dossier par projet
docs/liaison-des-repos.md   ← lier hub-web, auth et hub-app (réglages, tests, dépannage)
tests/
```

## Ajouter un projet

Créer un dossier dans `content/projets/` : son nom est l'URL (`/projets/<nom>/`).

```
content/projets/mon-projet/
├── header.json   # métadonnées (hub + en-tête de page)
└── page.html     # uniquement les <section class="project-section"> du corps de page
```

`header.json` :

```json
{
  "nom": "Mon projet",
  "date": "2026",
  "type": "personnel",
  "git": "https://github.com/…",
  "court": "Phrase affichée dans la carte du hub.",
  "accroche": "Phrase affichée sous le titre de la page.",
  "stack": ["Python", "Docker"],
  "ordre": 130
}
```

- `type` : `academique` ou `personnel`.
- `ordre` : position dans le hub (plus petit = plus haut).
- `git` : URL ou `null`.

Aucune ligne de Python à écrire. En mode `--debug`, le contenu est relu à chaque requête.
En production il est chargé au démarrage : un JSON invalide empêche l'app de démarrer
au lieu de casser une page plus tard.

### Sous-projets (ex. HomeLab)

Un dossier avec son propre `header.json` placé **dans** un projet devient un sous-projet
(`/projets/homelab/vpn/`). Le parent affiche automatiquement la grille de ses enfants ;
il suffit de lui ajouter `"enfants_titre"` et `"enfants_retour"` dans son `header.json`.
Profondeur maximale : 2 niveaux.

## Formulaire de contact

`POST /contact/send` valide les champs, applique une limite de débit par IP (configurable)
et ignore les robots (champ piège). Le message part par e-mail (SMTP Orange, canal principal) ;
une notification ntfy (`NOTIFICATIONS_URL`) est envoyée en plus, en best-effort secondaire.
Sans réglages SMTP, le formulaire répond 503 (il reste actif même sans ntfy).

### Dépannage du formulaire de contact

Ne jamais afficher le contenu du `.env` (mots de passe, URL ntfy complète) : les commandes
ci-dessous ne vérifient que la **présence** et la **longueur** des variables.

1. **Présence des variables dans le conteneur** (booléen + longueur uniquement) :

   ```bash
   docker compose exec hub-web python - <<'PY'
   import os
   for k in ("SMTP_HOST", "SMTP_PORT", "SMTP_USERNAME", "SMTP_PASSWORD", "NOTIFICATIONS_URL"):
       v = os.environ.get(k, "")
       print(f"{k}: present={bool(v)} len={len(v)}")
   PY
   ```

2. **Réseau depuis l'hôte `docker-web`** (hors conteneur) : vérifier la résolution DNS et
   l'accès TCP à `smtp.orange.fr` (587 en STARTTLS, 465 en SSL implicite) :

   ```bash
   python3 - <<'PY'
   import socket, time
   for port in (587, 465):
       t = time.monotonic()
       try:
           socket.create_connection(("smtp.orange.fr", port), timeout=5).close()
           print(f"TCP smtp.orange.fr:{port} OK {time.monotonic()-t:.2f}s")
       except Exception as e:
           print(f"TCP smtp.orange.fr:{port} ERR {type(e).__name__}: {e}")
   PY
   ```

3. **Tester la chaîne SMTP depuis le conteneur** (sans afficher de secret) :

   ```bash
   docker compose exec hub-web python - <<'PY'
   import os, smtplib, ssl, time
   host, port = os.environ.get("SMTP_HOST", "smtp.orange.fr"), int(os.environ.get("SMTP_PORT", "587"))
   user, pwd = os.environ.get("SMTP_USERNAME", ""), os.environ.get("SMTP_PASSWORD", "")
   print("config:", bool(host), port, "user_len=", len(user), "pwd_len=", len(pwd))
   t = time.monotonic()
   try:
       s = smtplib.SMTP(host, port, timeout=10)
       print("connect OK", round(time.monotonic() - t, 2))
       s.ehlo(); print("ehlo OK; starttls=", s.has_extn("starttls"))
       s.starttls(context=ssl.create_default_context()); s.ehlo()
       print("starttls OK; auth=", s.has_extn("auth"))
       if user and pwd:
           s.login(user, pwd); print("login OK")
       s.quit()
   except Exception as e:
       print("ERR", type(e).__name__, str(e))
   PY
   ```

   (Ne pas envoyer de vrai message ici ; le test d'envoi réel se fait via le formulaire.)

4. **Comparer direct et reverse-proxy**, avec les temps et `Content-Type` :

   ```bash
   curl -sS -o /tmp/direct.out -D - -w 'status=%{http_code} time=%{time_total}s\n' \
     -H 'Content-Type: application/json' \
     -d '{"nom":"Test","email":"test@example.com","message":"Test de diagnostic","website":""}' \
     "http://127.0.0.1:${PORT:-25002}/contact/send"

   curl -sS -o /tmp/proxy.out -D - -w 'status=%{http_code} time=%{time_total}s\n' \
     -H 'Content-Type: application/json' \
     -d '{"nom":"Test","email":"test@example.com","message":"Test de diagnostic","website":""}' \
     "https://denis-robert.fr/contact/send"
   ```

   Observer statut, `Content-Type` et corps. (Le champ piège anti-robot doit rester vide.)

5. **Logs à corréler** : `docker compose logs --tail=100 hub-web`, chercher `POST /contact/send`,
   les avertissements du mailer (`Envoi e-mail du formulaire de contact échoué` /
   `Envoi e-mail du formulaire de contact interrompu : …`) et ntfy
   (`Notification ntfy non envoyée` / `Notification ntfy échouée`).

6. **Interprétation** :
   - `200` JSON = mail parti (et ntfy traité en best-effort).
   - `502` JSON = échec SMTP côté application : la classe d'erreur est dans les lignes du mailer.
   - `502` HTML ou `504` = reverse-proxy (timeouts/upstream), pas l'application : voir
     `docs/liaison-des-repos.md` pour les `proxy_*_timeout` et les logs Nginx.
   - `503` = configuration SMTP incomplète (`SMTP_USERNAME`/`SMTP_PASSWORD`/`SMTP_HOST`).

7. **Sécurité ntfy** : si un topic ntfy a été exposé dans d'anciens logs, le régénérer et
   mettre à jour `NOTIFICATIONS_URL` dans le `.env` de production (sans l'afficher).

8. **Après modification du code ou du `Dockerfile`** : `docker compose up -d --build`.

## Notification de visite

À la première page HTML d'une nouvelle session navigateur (cookie de session éphémère
`hub_visit_seen`), une notification ntfy est envoyée sur le même topic que le contact
(`NOTIFICATIONS_URL`) : heure locale du serveur, page et localisation approximative
(ville/pays) déduite de l'IP. La géolocalisation interroge **ip-api.com** : l'IP du visiteur
est donc envoyée à ce tiers. La vraie IP n'est lue correctement qu'avec `TRUSTED_PROXIES=1`
derrière Nginx. Désactivable via `VISIT_NOTIFICATIONS_ENABLED=0` ; sans `NOTIFICATIONS_URL`,
rien n'est envoyé.

## Connexion

Trois repos, un cookie de session partagé sur le domaine parent :

| Repo | Rôle |
|------|------|
| `hub-web` (ce repo) | pages publiques ; bouton **Connexion** ; `/` renvoie les connectés vers `hub-app` |
| `auth` | Keycloak, session, API `/api/me` |
| `hub-app` | espace de l'utilisateur connecté (protégé par `auth-client`) |

hub-web ne vérifie pas le cookie lui-même : il le transmet à `auth` (`/api/me`). Si `auth` est en
panne, le site public continue de fonctionner. Configuration : `AUTH_PUBLIC_URL`, `APP_URL`, et
éventuellement `AUTH_INTERNAL_URL` / `AUTH_COOKIE_NAME` (voir `.env.example`). Tout vide = pas de
connexion ; partiellement rempli = l'application refuse de démarrer.

**Réglages à faire dans `auth` et Keycloak, test en local, production et dépannage :
`docs/liaison-des-repos.md`.**

## Déploiement

```bash
docker network create web     # une seule fois, partagé avec auth et hub-app
docker compose up -d --build   # http://localhost:5002
```

Derrière ton reverse proxy Nginx, garde `TRUSTED_PROXIES=1` pour que la limite de débit
s'applique à la vraie IP du visiteur. `/healthz` sert de healthcheck.

## Pour la suite

- Plusieurs projets avec un vrai backend : chacun son repo, protégé par `auth-client`.
- Chaque application avec un vrai backend : son propre repo / service derrière le reverse proxy.
