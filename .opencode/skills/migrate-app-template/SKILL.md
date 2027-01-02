---
name: migrate-app-template
description: Use when une app du parc doit rattraper le principal à la demande (UNE app par opération, jamais de passe de flotte) — migration TOUJOURS complète (skills, socle, outillage, configuration, hub-mcp — jamais de périmètre restreint), après avoir contrôlé que le gabarit est lui-même aligné sur le socle. Triggers on "mettre à jour l'app", "rattraper le socle", "rattraper le gabarit", "resynchroniser les skills", "migration du template", "sync-template", "refus de --apply", "app non adoptée", "reliquats INITIALISE.py", "clés .env manquantes", ".env obsolète", "copie hub_mcp". Ne couvre ni la conversion d'une app forkée en app fine (migrate-app-to-socle), ni la création d'une app (create-hub-app), ni la diffusion aux autres apps.
argument-hint: 'Path of the app to update (e.g., APPS/mon-app)'
---

# Mettre à jour une app depuis le principal (à la demande)

**Où vit ce skill.** Depuis le T2 (23/12/2026), la **source de vérité des skills d'app** est
`HUBsocle/.opencode/skills/` — un seul axe de version : les skills suivent `APP_SOCLE_VERSION`.
Une **copie parc** existe dans `<méta>/.opencode/skills/` : c'est elle qu'une session lancée depuis
`POULIDOR/APPS/<app>` trouve par **découverte des ancêtres**. Une correction se fait dans le socle
et descend ensuite vers la copie parc (`bash scripts/sync-app-skills.sh`, §3) ; éditer la copie parc
directement est une dérive. Réciproquement, la mise à jour d'une app se fait **à la demande, une app
à la fois** — jamais une passe de flotte.

**Le contrat.** Une migration est **complète, toujours** : les skills (§3), le socle épinglé (§4),
la mise à niveau par `sync-template` (§5 à §7), dans l'ordre. Le périmètre n'est pas une question à
poser : quand l'utilisateur demande de rattraper une app, « rattraper » désigne tout ce que ce skill
décrit. L'ampleur de l'écart (cent fichiers, des versions de retard) ne réduit rien — l'outil
l'absorbe, elle allonge la lecture des refus (§6) et la vérification. Seul l'utilisateur écarte un
alignement, et il le dit lui-même ; un menu de périmètres ne lui est jamais proposé.

## 0. Référence saine — le gabarit est-il lui-même à jour ?

Le gabarit sert de référence pour toute la mise à niveau (§5) : un gabarit dérivé propage sa dérive
à l'app migrée. Contrôle **avant** d'isoler l'app, depuis `META` (lecture seule) :

```bash
diff -rq HUBsocle/.opencode/skills HUBapp_TEMPLATE_base/.opencode/skills     # §3 : le gabarit est un destinataire comme une app
grep '^APP_SOCLE_VERSION=' HUBapp_TEMPLATE_base/.env.example; cat HUBsocle/VERSION   # pin documenté du gabarit vs socle
git -C HUBapp_TEMPLATE_base ls-files | grep -c '^hub_mcp/'                    # 0 attendu (§7)
bash scripts/parc-meta-check                                                    # pointeurs alignés, aucun agent actif
```

Un écart de skill ou un résidu se corrige **dans sa source** (skill → socle, puis
`sync-app-skills.sh` vers le gabarit ; résidu → gabarit), release du dépôt touché puis bump du
méta, **avant** la migration. Le pin `APP_SOCLE_VERSION` documenté dans l'`.env.example` du gabarit
peut être volontairement plus ancien que `HUBsocle/VERSION` (version **publiée** du canal stable,
cf. `hub-ecosystem` §1) : il se signale dans le rapport, il ne s'aligne pas sans décision explicite.

## 1. Ce que « à niveau » signifie aujourd'hui

- Une app est **fine** : `backend/main.py` appelle `create_app()` du socle et l'image api part de
  `FROM poulidor/socle-api:${SOCLE_VERSION}` (`Dockerfile.backend`). Le transverse (auth, client
  Hub, outbox, sauvegardes, SSE) vient de l'**image du socle**.
- Les **16 skills d'app** (liste `SKILLS` de `scripts/sync-app-skills.sh`) vivent dans le socle ;
  l'app en garde une copie sous `.opencode/skills/`, resynchronisée à la demande (§3).
- Le **MCP Hub** est celui du **projet principal** (§2) ; **jamais** une copie `hub_mcp/`
  locale d'app — toute copie suivie est un résidu à retirer (§7).
- L'app est faite de **copies pures** du gabarit `HUBapp_TEMPLATE_base`, de son **identité** (`.env`,
  `hub-app.yaml`) et de ses **spécificités**, dans des fichiers qu'elle possède (§6) ; `.gitignore`,
  `frontend/package.json` (clés gabarit) et `.env.example` se **fusionnent**.
- **« À niveau » est un fait mesuré** : `--check` (§5) sort en 0 sans **aucun écart actionnable**.
  Un **pin en retard sans écart** est « à niveau (pin en retard) » : information, rien à faire.

**Hors périmètre**

- App **hybride** (transverse forké subsistant : `backend/hub_client.py`, `backend/hub_auth.py`,
  `frontend/src/context/AuthContext.jsx`) → conversion à `create_app()`, skill `migrate-app-to-socle`.
- App **backend Rust** (générateur v2) : **ne pas lancer `--apply`** — l'outil ne connaît que le
  gabarit Python et y créerait ses fichiers ; sa synchro est une suite. À la main :
  §3, §4, le `.env` (§8), le piège `useradd` (§9).
- Créer une app → `create-hub-app`. Déployer une mise à jour sur un serveur → moteur
  `hubctl update app <slug>` (`docs/ops/mise-a-jour.md`) ; ici on agit sur le **dépôt** de l'app.
- Resynchroniser **plusieurs apps d'un coup** (« tant qu'à faire, la flotte ») → refusé : la
  diffusion est à la demande ; chaque app demande sa mise à jour quand elle en a besoin.

## 2. Préalables

1. **Checkout parc « le principal »** : `META` = racine du checkout principal de POULIDOR (pas un
   worktree d'agent pour la source) ; `APP` = l'arbre de travail **isolé** de l'app. Chemins
   **absolus** obligatoires : depuis un worktree d'agent, `../../HUBsocle` n'existe pas.
2. **Isoler** l'app : `bash "$META/scripts/parc-isolate" <branche> "<intitulé>"` depuis le dépôt de
   l'app (skill `agent-isolation-git`). Rien dans son checkout principal.
3. **Arbre propre** (`git status` vide) : ensuite, `git diff` montre ce que l'outil a changé.
4. **L'outil** (`scripts/sync_template.py`) vit dans le **gabarit** (`HUBapp_TEMPLATE_base` ≥ 2.49.0,
   dit par `template-manifest.yaml` — sinon mettre le checkout à jour) et dans toute app adoptée.
   App **non adoptée** (avant 2.49.0) : lancer la copie du gabarit (§5).
5. **MCP du projet principal** : les lectures d'état (santé du Hub, API) passent par
   `mcp.servers.hub` exposé par le méta — pas par un serveur lancé depuis l'app, pas par une copie
   `hub_mcp/`.
6. **Ne pas afficher le `.env`** : les diagnostics ne rendent que des noms de clés ou des valeurs de
   l'exemple.

## 3. Aligner les skills (le cœur T2)

La source est **CE socle** : `HUBsocle/.opencode/skills` (17 skills, dont ce skill). Deux niveaux de
destinataire, jamais de boucle sur `APPS/*` :

- **copie parc du méta** : `cd <méta> && bash scripts/sync-app-skills.sh --check` (lecture seule) puis
  `bash scripts/sync-app-skills.sh`. Source : `${HUBSOCLE_SKILLS_DIR:-<méta>/HUBsocle/.opencode/skills}`
  ; cible : `${APP_SKILLS_DEST:-<méta>/.opencode/skills}`.
- **une app demandeuse** : `APP_SKILLS_DEST="$APP/.opencode/skills" bash scripts/sync-app-skills.sh`.

Cohérence après copie : `bash scripts/sync-app-skills.sh --check` — un `diff -r` par skill, sortie 0 si
identique, 1 sinon (aucun fichier de verrouillage des skills n'existe). `sync_template.py` **délègue**
`.opencode/**` (`managed_by: sync-app-skills.sh` dans le manifeste) : `--check` l'affiche « non
compté » — un `--check` vert ne dit rien des skills, cet alignement est une étape à part. Une app
qui porte encore l'ancien layout `.github/skills/` (d'avant le T2) le retire et fait pointer ses
références (`AGENTS.md`) vers `.opencode/skills/` : à niveau, une app n'a qu'une copie des skills.

## 4. Socle épinglé

Aucun fichier à copier. Le pin vit dans le `.env` (`APP_SOCLE_VERSION`, exigé par le compose) :
`make sync-env` lance `scripts/sync_socle_version.py`, qui l'aligne sur `HUBsocle/VERSION`, puis
`make build` reconstruit l'image api. Si l'image du socle n'existe pas encore localement, le script
sort en 1 et réclame `./hubctl socle build` : ne pas contourner. Les skills recopiés en §3 portent
la même version que l'image : un seul axe, `APP_SOCLE_VERSION`.

## 5. La mise à niveau — `sync-template`

```bash
# app adoptée : make sync-template | sync-template-apply. App non adoptée :
G="$META/HUBapp_TEMPLATE_base" # détails : docs/SYNC_TEMPLATE.md du gabarit
HUBTEMPLATE_DIR="$G" python3 "$G/scripts/sync_template.py" --check --app-dir "$APP"   # lecture seule
HUBTEMPLATE_DIR="$G" python3 "$G/scripts/sync_template.py" --apply --app-dir "$APP"
```

**1. `--check` d'abord — lire le rapport.** Une ligne par écart : ✅ rien à faire · ⚠️ appliqué par
`--apply` sans décision (créé, écrasé, fusion des fichiers MERGE, lockfile, clés nouvelles de
`hub-app.yaml`) · ❌ à trancher (§6) : `… refusé`, `conflit`, reliquat gabarit-seulement, lien
symbolique. Exit 0 si « À niveau », 1 sinon (`--json`). Exit 2 = ce n'est pas un
état de l'app, rien n'est écrit : gabarit introuvable ou antérieur au pin de l'app (§9).

**2. `--apply`.** Dans l'ordre : **retire** les fichiers **gabarit-seulement** présents (reliquats :
`INITIALISE.*`, `ACTIONS/*/INITIALISE.*`, `test_init_*.py`…), copiés sous
`.sync-template/<horodatage>/retires/` ; **extrait** vers `app.mk` les cibles du `Makefile` absentes
du gabarit, vers `docker-compose.override.yml` les entrées du compose absentes du gabarit
(l'existant est conservé) ; **crée** les copies absentes, **écrase** celles que l'app porte
inchangées en version antérieure (« base »), **fusionne à trois voies** celles que l'app et le
gabarit ont modifiées (conflit : rien n'est écrit) ; fusionne les fichiers MERGE ; régénère
`frontend/package-lock.json` (`npm install`) ; ajoute à `hub-app.yaml` ses clés nouvelles. Tout
remplacé est sauvegardé (copie + diff) sous `.sync-template/<horodatage>/`, **aucun commit**.
**Jamais touchés**, même avec `--accept-all` : `.env`, `app.mk`, `docker-compose.override.yml`, les
hooks Docker, `VERSION`, `CHANGELOG.md`, `README.md`, `LICENSE.md`, `depends.yaml`, le code de
l'app. Le **pin** `APP_TEMPLATE_VERSION` (`.env.example`) et la copie du manifeste n'avancent que
sur un `--apply` qui écrit **et** ne laisse rien à trancher.

**3. Relire le bilan.** `✅ Tout est appliqué — l'app est à niveau du gabarit` (exit 0) : §8.
Sinon (exit 1), le journal nomme chaque fichier à trancher (conflit ou refus : inchangés) et chaque
fusion conservant une spécificité : chacun passe par §6, on relance `--apply`, jusqu'à
« à niveau ».

## 6. Résoudre ce qui reste — un fichier à la fois

Chaque refus, conflit ou fusion propre est **une décision** : spécificité légitime à conserver, ou
édition à abandonner. **Jamais `--accept-all` sans avoir lu chaque refus** — il n'accepte que les
refus, jamais les conflits.

1. **Lire** d'abord. Un refusé, un conflit : inchangé —
   `diff -u "$META/HUBapp_TEMPLATE_base/<chemin>" "$APP/<chemin>"` dit l'écart app / gabarit ; un
   conflit a sa fusion marquée en `.sync-template/<horodatage>/<chemin>.conflit`
   (`<<<<<<< app` / `>>>>>>> gabarit`). Un fusionné (réécrit) : `git diff -- <chemin>`, puis son
   écart au gabarit (la spécificité conservée).
2. **Qualifier** :
   - **Identité cuite** dans une copie (slug, nom, IP en dur : `frontend/index.html`,
     `backend/tests/conftest.py`, `${APP_SLUG:-<slug>}`) : une dérive, pas une spécificité —
     l'identité vit dans `.env` et `hub-app.yaml`.
   - **Spécificité de l'app** : la **déplacer** dans son fichier (table) et vérifier que la cible,
     le service ou le build marche depuis là.
   - **Vieille version du gabarit** retouchée (le rapport : « aucune cible propre détectée »).
   - **Lien symbolique** sur le chemin ou un parent : rien n'est écrit à travers lui — un fichier
     réel à la place, puis relancer.
3. **Trancher, en le disant** au rapport : après déplacement — ou identité, vieille version —
   `python3 scripts/sync_template.py --apply --accept <chemin>` reprend la version du gabarit,
   l'ancien fichier reste sauvegardé. Une spécificité qu'aucun fichier du tableau ne peut porter
   **ne s'accepte pas** : elle reste en refus, nommée au rapport ; l'utilisateur décide.

| La spécificité | Vit dans |
|---|---|
| Une cible ou une variable `make` | `app.mk` — inclus en fin de `Makefile` |
| Un service, un volume (nom historique compris), un réseau | `docker-compose.override.yml` — porté par les variables `COMPOSE*`, HTTPS compris |
| Un paquet système, une dépendance pip | `backend/apt-packages.txt`, `backend/requirements-app.txt` (hooks du `Dockerfile.backend`) |
| Une clé, une valeur propre, le titre des pages | `.env` (`make update-env`) ; `APP_NAME` atteint le build par `VITE_APP_NAME` |

**Points d'extension — liste fermée** (source de vérité : le registre du gabarit,
`backend/tests/test_extension_points_closed.py` — règle dans `docs/SYNC_TEMPLATE.md` §2.1).
À date : `app.mk`, `docker-compose.override.yml`, hooks Docker (`apt-packages.txt`,
`requirements-app.txt`), `.env`, `frontend/vite.app.js`, `hub-app.yaml`,
`scripts/verify-ui.config.json`. Une spécificité sans porteur **ne crée pas de fente** :
d'abord un mécanisme natif déjà exposé (ex. un snippet nginx monté depuis l'override
compose) ; sinon la copie devient `GENERATED_ONCE` (livrée une fois puis possédée par
l'app — synchro de ce fichier perdue en connaissance de cause) ou reste en **refus
nommé** — l'utilisateur décide. Un nouveau point d'extension est une décision
d'architecture explicite (catégorie générique, mécanisme natif, ≤ ~10 lignes), jamais
un réflexe d'adoption : la garde du gabarit échoue sur toute référence conditionnelle
non recensée dans une copie livrée.

## 7. Ce que l'outil ne fait pas — reste manuel

- **Skills** (§3) et **design system** (`make update-ds`, surcharges dans
  `frontend/src/styles/app.css`) : délégués, jamais comptés.
- **Limites de l'extracteur Makefile** : il ne déplace que les cibles simples absentes du gabarit
  et leurs variables référencées. Reste au `Makefile` (fusion ou refus), à ramener à la main dans
  `app.mk` : variable propre **non référencée**, **redéfinition** d'une variable du gabarit
  (`COMPOSE`…), modification **dans une cible du gabarit**, cibles **multiples** (`a b:`),
  **motifs** (`%.x:`), règles statiques, corps `ifeq`/`define`. `Makefile` qui resterait refusé
  après extraction : rien n'est déplacé — ramener ces cibles à la main avant d'accepter. **Cible de
  fichier avec chemin** (`dist/app.zip:`) : reste au `Makefile`. Une cible **retirée par le
  gabarit** est listée, non déplacée (sauvegardée avec l'ancien `Makefile`).
- **Modifications dans les services du gabarit** du compose (`image`, `ports`, `environment`) :
  seules les entrées absentes du gabarit partent dans l'override ; le reste se déplace à la main.
- **Lignes `apt-get` / `pip install` d'un `Dockerfile.backend`** : non reconnues — le fichier refusé
  se **lit**, ses paquets passent dans les hooks, puis `--accept`.
- **Dockerfiles « overridable »** (spec §6.6) : l'outil les traite comme toute copie. D'abord
  les hooks ; un besoin de build front passe par des build args depuis `.env`. Dockerfile possédé
  par l'app : déclaré par `build.dockerfile` dans l'override, celui du gabarit restant présent.
- **`APP_KIND` d'une app `tool`** : la fusion d'`.env.example` ajoute la clé avec le défaut
  `business` — la poser égale au certificat (`spec.type` de `hub-app.yaml`), puis `.env`.
- **Copie `hub_mcp/` locale** : hors manifeste, invisible — une app qui en porte une **suivie** la
  retire et purge ses références.
- **Lockfile sans lien `socle`** (worktree d'agent) : `ln -s "$META/HUBsocle" socle` en chemin
  absolu — le relatif proposé par l'outil y est faux.
- **Tests d'une app** : l'outil livre les tests d'outillage du gabarit (gardes du gabarit
  exclues). Une app qui a **son `conftest.py`** le garde — jamais `--accept` dessus ; ses tests
  métier vont dans un sous-dossier avec leur `conftest.py`. Un test métier qui importe `hub_socle`
  ou `main` déclare `pytest.mark.socle` et `pytest.importorskip("hub_socle")` : la CI tourne sans
  socle.

## 8. Vérifier

Depuis l'app, dans l'ordre : `python3 scripts/sync_template.py --check` → « ✅ À niveau », exit 0 ·
`make update-env` → 0 · `make sync-env` → 0 (§4) · `python3 scripts/bump_version.py --check` → 0
après le bump · `make lint` → 0, `npm run build` passe (garde `no-undef`) ·
`APP_SKILLS_DEST="$APP/.opencode/skills" bash "$META/scripts/sync-app-skills.sh" --check` → 0 (§3) ·
`git ls-files | grep -c '^hub_mcp/'` → 0 · `git status` : tout fichier créé, changé ou retiré est
voulu ; une spécificité perdue se restaure depuis `.sync-template/<horodatage>/` et se déplace (§6).
Puis `make test` et le cycle Docker (rebuild, `make health` avec le `socle_version` attendu) suivant
`verify-feature` ; la release suit `release-on-main` (un commit = une intention, `git add` ciblé).
`make manifest-check` est pour le gabarit, pas l'app. Le rapport de migration nomme chaque fichier
tranché et sa raison, les spécificités déplacées et où, ce qui reste en refus, chaque écart du §0
signalé.

## 9. Pièges

| Piège | Effet | Parade |
|---|---|---|
| Traiter plusieurs apps d'un coup | passe de flotte, exactement ce que T2 exclut | une demande = une app (`APP_SKILLS_DEST` unique) |
| Proposer un périmètre restreint (« ESLint seulement », « sans MCP », « les refus plus tard ») parce que l'écart est vaste | migration partielle déguisée en choix ; l'écart revient à la demande suivante | le périmètre n'est pas une question : contrat en tête, §0 → §3 → §5, complet ; ce qui attend, c'est le moment, pas le périmètre |
| `--apply` sans `--check`, ou `--accept-all` pour aller vite | spécificité écrasée sans avoir été lue — elle ne survit que dans `.sync-template/` | le rapport d'abord, puis chaque refus (§6) : un `--accept <chemin>` par fichier |
| Croire que le pin avance tout seul | il n'avance (manifeste copié, `APP_TEMPLATE_VERSION`) que sur un `--apply` qui écrit, plus rien à trancher ; clé absente (app d'avant R2) : jamais insérée | finir par `--apply` (`--accept` compris), relever « 📌 pin » au journal ; clé absente : la poser à la main dans `.env.example` (valeur = `VERSION` du gabarit) ; `make update-env` |
| `make sync-template` depuis un worktree d'agent | `../../HUBapp_TEMPLATE_base` n'y existe pas : `HUBTEMPLATE_DIR` exporté **vide** | vide = absent : l'outil remonte jusqu'à 6 niveaux et trouve le gabarit ; sinon exit 2 → `HUBTEMPLATE_DIR="$G" make sync-template` |
| App en avance sur le checkout local du gabarit | exit 2, « checkout du gabarit antérieur au pin », rien écrit | mettre à jour `HUBapp_TEMPLATE_base` d'abord |
| Croire que `sync-app-skills.sh` couvre tous les skills d'app | la liste `SKILLS` du script (méta) est **explicite** — un skill nouveau n'y figure pas tant que personne ne l'a ajouté | ajouter le skill au tableau `SKILLS` de `<méta>/scripts/sync-app-skills.sh`, puis `diff -rq` socle → app (§3) |
| Éditer la copie parc des skills | dérive que `--check` signale | corriger dans `HUBsocle/.opencode/skills/`, puis resynchroniser |
| Croire que `make sync-env` fusionne les clés | il ne crée le `.env` que s'il est absent et ne réécrit que la liaison à l'environnement | les autres clés passent par `update_env.py` |
| Lire une variable après `make sync-env` dans l'environnement de make | valeurs figées au parsing, périmées | relire le `.env` (en-tête du `Makefile` du gabarit) |
| Lancer `make sync-env` depuis un worktree d'agent | `sync_socle_version.py` cherche `../../HUBsocle`, ne le trouve pas, **ne fait rien** | exporter `HUBSOCLE_DIR=$META/HUBsocle`, ou n'appliquer le pin que sur un arbre où le parc est réel |
| Socle plus récent mais image absente | `make sync-env` sort en 1 | `./hubctl socle build` d'abord |
| Utiliser un serveur MCP lancé depuis l'app ou une copie `hub_mcp/` | version dérivée, dérive du principal | `mcp.servers.hub` du checkout principal (§2) |
| Garder `useradd --system` dans un `Dockerfile.backend` Rust | UID non déterministe (999) ≠ propriétaire des volumes hôte (1000) → `Permission denied` après rebuild | épingler `groupadd --gid 1000` + `useradd --uid 1000 --gid 1000` (forme gabarit socle ≥ 2.53.1) et réaligner les volumes (`hubctl app fix-perms`) |
| Migrer depuis un gabarit dérivé (skill ≠ socle, résidu suivi, pin incohérent) sans le contrôler | la dérive du gabarit est copiée dans l'app | contrôle §0 d'abord ; corriger le gabarit dans sa source, release, bump du méta |
