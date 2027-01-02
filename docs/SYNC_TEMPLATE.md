# Mettre une app à niveau du gabarit — `sync-template`

Une app ne se migre plus à la main, fichier par fichier. Depuis la racine de l'app :

```bash
make sync-template          # état face au gabarit du parc — lecture seule
make sync-template-apply    # mise à niveau — sauvegarde automatique, aucun commit
```

Les deux cibles lancent `scripts/sync_template.py`, livré avec l'app. Il compare la copie
du manifeste (`template-manifest.yaml`) que l'app porte au gabarit du parc, trouvé via
`HUBTEMPLATE_DIR` (`make sync-template HUBTEMPLATE_DIR=<chemin>`) sinon en remontant
jusqu'à `HUBapp_TEMPLATE_base`. Tout ce qui suit découle d'une seule règle : **le gabarit
ne touche que ce qu'il livre** — ce qui est propre à l'app vit dans des fichiers séparés.

## 1. Les classes de fichiers

Chaque fichier livré est classé dans `template-manifest.yaml`. L'app est « à niveau »
quand elle n'a aucun écart *actionnable* : copie différente ou absente, conflit de fusion,
lockfile à régénérer. Un pin `APP_TEMPLATE_VERSION` en retard sans écart est « à niveau
(pin en retard) » : information, rien à faire.

| Classe | Ce que `--apply` fait | Exemples |
|---|---|---|
| **COPY** | absent → créé ; resté identique à sa version d'origine → écrasé ; modifié → fusion à trois voies ; conflit → non modifié, listé | `Makefile`, `nginx.conf`, `docker-compose*.yml`, `Dockerfile.*`, `scripts/**`, `.github/**` |
| **MERGE** | applique la stratégie du fichier, le reste appartient à l'app ; conflit → non modifié, listé | `.gitignore` (union des lignes), `frontend/package.json` (scripts de lint/build, devDependencies ESLint), `.env.example` (clés nouvelles) |
| **GENERATED_SYNC** | régénéré par `npm install` quand `package.json` a bougé | `frontend/package-lock.json` |
| **GENERATED_ONCE** | jamais réécrit — `hub-app.yaml` reçoit seulement les clés nouvelles | `README.md`, `LICENSE.md`, `VERSION`, `CHANGELOG.md`, `hub-app.yaml`, `depends.yaml` |
| **SKELETON** | jamais touché | `backend/main.py`, `frontend/src/**`, `docs/API.md` |
| **GABARIT_ONLY** | jamais livré à l'app ; un reliquat présent dans l'app (génération ancienne : `INITIALISE.*`, `ACTIONS/*/INITIALISE.*`, tests de scaffold…) est un **écart** : retiré par `--apply`, copié sous `.sync-template/<horodatage>/retires/` | `scripts/build_manifest.py`, `scripts/template_e2e.sh`, `INITIALISE.*` |

Le gabarit lui-même se reconnaît à `scripts/build_manifest.py` — jamais à
`ACTIONS/PYTHON/INITIALISE.py`, qu'ont porté longtemps les apps anciennes : lancé depuis une
de ces apps, l'outil ne répond pas « c'est le gabarit », il liste les reliquats et les retire.

Deux chemins ont par ailleurs leur propre outil — `.opencode/**` (skills, `make
sync-skills`) et `frontend/public/design-system/**` (HUBCSS, `make update-ds`). Leur état
s'affiche à part et ne compte jamais dans la dérive : une app en avance sur le gabarit
n'est jamais proposée au retour arrière.

## 2. Ce qui appartient à l'app

Ces fichiers ne sont ni comparés ni écrasés, y compris avec `--accept-all`. Toute
spécificité doit y vivre — sinon elle ressort en conflit ou en refus (§3).

| La spécificité | Vit dans |
|---|---|
| Une cible ou une variable `make` | `app.mk` — inclus en fin de `Makefile` ; ses `## ` apparaissent dans `make help` |
| Un service, un volume, un réseau compose | `docker-compose.override.yml` — porté par les variables `COMPOSE*` du `Makefile`, HTTPS compris |
| Un paquet système | `backend/apt-packages.txt` — un paquet par ligne |
| Une dépendance pip de l'app | `backend/requirements-app.txt` |
| Une clé d'environnement, une valeur propre | `.env` — fusionné par `make update-env`, jamais écrit par `--apply` |
| Le type d'application | `APP_KIND` dans `.env` — identique à `hub-app.yaml` (`spec.type`) |
| Le titre des pages | `APP_NAME` dans `.env`, transmis au build par `VITE_APP_NAME` |
| La version du gabarit d'origine | `APP_TEMPLATE_VERSION` dans `.env` — le pin ; `--apply` ne l'avance que dans `.env.example`, `make update-env` le reporte dans `.env` |

Le pin n'avance que si `--apply` a changé quelque chose : une release du gabarit qui ne
touche pas une app ne lui impose pas de release.

### 2.1 Points d'extension — liste fermée

Une app étend le gabarit **sans le modifier** par un nombre fixe de points d'extension.
Chacun est le mécanisme natif de l'outil sous-jacent (include make, override compose, hooks
Docker, plugins Vite), jamais un framework maison. La liste est **fermée** :

| Point | Référencé par | L'app y met |
|---|---|---|
| `app.mk` | `Makefile` (`-include` en dernière ligne) | cibles, variables `make` |
| `docker-compose.override.yml` | `Makefile` (`OVERRIDE`, via les variables `COMPOSE*`) | services, volumes, réseaux |
| `backend/apt-packages.txt`, `backend/requirements-app.txt` | `Dockerfile.backend` (hooks) | paquets système, dépendances pip |
| `.env` | `Makefile`, compose | clés, valeurs, identité |
| `frontend/vite.app.js` | `frontend/vite.config.js` (importé s'il existe) | plugins Vite |
| `hub-app.yaml` | `backend/tests/conftest.py`, `scripts/sync_template.py` | certificat Hub (`GENERATED_ONCE` : créé à la génération, puis propriété de l'app) |
| `scripts/verify-ui.config.json` | `frontend/scripts/verify-ui.mjs` | sentinelles UI déclaratives par app |

Tout le reste appartient à l'app par le manifeste : un fichier absent du manifeste n'est
jamais livré, jamais compté en dérive (code, docs propres, tests métier dans
`backend/tests/metier/`).

**Ajouter un point d'extension est une décision d'architecture explicite** (demandée à
l'utilisateur), jamais un réflexe d'adoption. Critères d'admission, tous requis :

1. **Catégorie générique** : la fente expose une *catégorie* de variation (des plugins, des
   services, des paquets) — jamais un interrupteur de fonctionnalité (« si l'app utilise X »).
   La fonctionnalité, elle, vit entièrement dans des fichiers possédés par l'app.
2. **Mécanisme natif** : c'est l'outil sous-jacent qui charge l'extension (include, override,
   hook, plugin) ; le gabarit n'expose que le point, en ≤ ~10 lignes.
3. **Fichier possédé par l'app**, absent du manifeste, toléré par son absence : l'app sans lui
   se construit et passe ses tests.

Quand aucune fente ne convient à une spécificité, dans l'ordre : chercher un mécanisme natif
déjà exposé (ex. un snippet nginx monté depuis l'override compose) ; sinon la copie devient
`GENERATED_ONCE` (livrée une fois puis possédée par l'app — la synchro de ce fichier est
perdue en connaissance de cause) ou reste en **refus nommé** — l'utilisateur décide.

La garde `backend/tests/test_extension_points_closed.py` (gabarit, non livrée) recense les
points dans `EXTENSION_POINTS` et **échoue sur toute référence conditionnelle non recensée
dans une copie livrée**, en nommant le fichier fautif ; elle exige aussi que cette section
cite chaque point du registre. Un nouveau point se déclare donc au registre **et** ici, avec
la décision qui le justifie.

## 3. Appliquer une mise à niveau

1. **Arbre propre** (`git status` vide) : après coup, `git diff` montre exactement ce que
   l'outil a changé.
2. **`make sync-template`** — exit 0 si à niveau ; exit 1 et un écart nommé par ligne
   sinon (`--json` pour une sortie machine). N'écrit rien.
3. **`make sync-template-apply`** — tout fichier remplacé est sauvegardé, avec son diff,
   sous `.sync-template/<horodatage>/` (gitignoré). Aucun commit : on relit le diff et on
   commite par intention.
4. **Les rappels de fin d'exécution** — `make update-env` d'abord (les clés nouvelles de
   `.env.example` n'entrent dans `.env` que par lui), puis la vérification habituelle :
   `make sync-env`, `python3 scripts/bump_version.py --check`, `make lint`, `npm run
   build` si le lockfile a été régénéré.

**Fusion propre.** L'app et le gabarit ont modifié le même fichier à des endroits différents :
la fusion à trois voies garde les deux — le fichier **reste différent du gabarit**, parce
qu'il porte la spécificité de l'app. Ce n'est pas « à niveau » : bilan dédié, exit 1, pin non
avancé. Deux issues : déplacer la spécificité (§2) puis remettre le fichier au gabarit et
relancer ; ou `--accept <chemin>` pour reprendre la version du gabarit (l'ancien fichier est
sauvegardé). `--check` le dit : « fusion 3 voies déjà appliquée — ce qui reste est une
spécificité de l'app ».

**Refus.** Une copie modifiée dont le contenu ne correspond à aucune version du gabarit
n'a pas de base de fusion : elle n'est **jamais** écrasée silencieusement — l'outil la
liste et sort en 1. À trancher, fichier par fichier :

- déplacer la spécificité dans un fichier de l'app (§2), puis relancer — la voie normale ;
- l'écraser sciemment, en le disant : `--accept <chemin>` (répétable), ou `--accept-all`
  pour toute la liste. La sauvegarde conserve l'ancien fichier.

```bash
python3 scripts/sync_template.py --apply --accept nginx.conf
```

Un conflit — l'app et le gabarit ont modifié la même ligne — se traite pareil : le fichier
reste en l'état, il est nommé, et la spécificité part dans un fichier de l'app. `--check`
l'annonce (fusion 3 voies simulée, rien d'écrit).

**Jamais écrit.** Refus nets, avant toute écriture :

- un **lien symbolique** sur le chemin d'un fichier à écrire ou à retirer, ou sur l'un de ses
  dossiers parents (`nginx.conf -> ../../shared.conf`, `scripts -> ../../shared`) : l'écriture
  suivrait le lien et modifierait la cible hors de l'app — le fichier est nommé (« lien
  symbolique : rien écrit »), exit 1 ; si `.sync-template/` est lui-même un lien, exit 2 ;
- un **checkout du gabarit antérieur au pin** de l'app (`HUBapp_TEMPLATE_base` à retirer) ou
  qui ne connaît pas ce pin (checkout incomplet, autre branche) : exit 2, « mettez à jour
  HUBapp_TEMPLATE_base » ;
- un **manifeste invalide** (chemin `..`, absolu ou vide dans `files`, `generated_only`,
  `merge`) : écart « manifeste invalide », exit 1, rien n'est écrit.

`--accept <chemin>` sur un chemin qui n'avait rien à écraser (inconnu du manifeste, copie
non refusée) est signalé — et sort en 1 quand il n'y avait rien d'autre à faire.

## 4. Adopter une app ancienne

Une app créée avant le manifeste n'a pas de pin. Son premier `--apply` passe en **mode
adoption** : les spécificités des deux fichiers structurés sont déplacées automatiquement,
puis le fichier de base est écrasé.

| Dans le fichier de l'app | Est déplacé vers |
|---|---|
| `Makefile` : une cible absente du gabarit, avec sa recette et ses commentaires | `app.mk` — créé s'il manque, jamais écrasé |
| `Makefile` : les **variables** de l'app que ces cibles référencent (`$(VAR)`, y compris par une autre variable déplacée), avec leur commentaire | `app.mk`, avant les cibles |
| `Makefile` : les entrées `.PHONY` propres à ces cibles | une ligne `.PHONY:` dans `app.mk` ; la déclaration du Makefile redevient celle du gabarit |
| `docker-compose.yml` : une entrée `services`, `volumes` (nom historique compris), `networks` ou `configs` absente du gabarit | `docker-compose.override.yml` — créé, ou fusionné dans l'existant |

Reconnaissance d'une cible : une ligne `nom:` simple (lettres, chiffres, `_`, `.`, `-` — **pas de
`/`**), avec sa recette (tabulations). Une cible de fichier sans chemin (`app.zip:`) est donc
reconnue comme une cible simple et part dans `app.mk` — c'est sa place ; une cible **avec un
chemin** (`dist/app.zip:`) n'est pas reconnue : le Makefile restant n'est alors pas byte à byte
identique au gabarit, il est refusé — déplacer cette cible à la main dans `app.mk`, puis
`--accept Makefile`. Relire `app.mk` après l'extraction.

Le fichier restant est celui du gabarit, byte à byte, quand l'app = gabarit + spécificités :
les séparateurs autour de chaque bloc retiré sont normalisés (exactement une ligne vide là
où il y en avait une, ni zéro ni deux ; pas de ligne vide sous une clé du compose).

Une cible que le **gabarit a retirée** depuis (`sync-hub-tooling`, `refresh-design-seed`…)
n'est pas une spécificité : elle est reconnue (Makefile du pin, sinon historique du gabarit),
listée « retirée par le gabarit » et **non déplacée** — elle part avec l'ancien Makefile,
qui est sauvegardé.

Pour les autres copies, la base de fusion est cherchée par contenu dans l'historique du
gabarit : un fichier copié sans être retouché fusionne tout seul ; seul un fichier retouché
dont aucune version du gabarit ne correspond est refusé (§3).

**Reste à décider** — l'outil ne tranche jamais à la place de l'app :

- chaque copie « différente » sans base et chaque conflit : déplacer, ou `--accept` (§3) ;
- chaque fusion propre (§3) : la spécificité conservée est à déplacer, ou `--accept` ;
- **ce que l'extracteur Makefile ne déplace pas**, parce qu'il ne peut pas le reconnaître
  sûrement — ça reste au Makefile, qui passe alors par la fusion 3 voies ou est refusé, et
  c'est à ramener à la main dans `app.mk` :
  - une variable propre **non référencée** par les cibles déplacées ;
  - une **redéfinition** d'une variable du gabarit (`COMPOSE`, `COMPOSE_DEV`…) : le nom
    existe au gabarit, l'extracteur ne la distingue pas de la sienne ;
  - une **modification dans une cible du gabarit** (recette changée, dépendance ajoutée) ;
  - les cibles **multiples** (`a b:`), les **motifs** (`%.x:`), les règles statiques, et tout
    ce qui vit dans un corps `ifeq`/`define` (la variable `define` n'est pas vue) ;
- les **modifications dans les services du gabarit** du compose (`image`, `ports`, `environment`
  d'un service livré) : seul ce qui est *absent* du gabarit part dans l'override — le reste
  passe par la fusion ou est refusé, à déplacer à la main dans `docker-compose.override.yml` ;
- les lignes `apt-get` / `pip install` d'un `Dockerfile.backend` : signalées, jamais
  déplacées seules — à reporter dans `backend/apt-packages.txt` ou
  `backend/requirements-app.txt` pour que le Dockerfile redevienne une copie pure ;
- un slug ou une IP codé en défaut dans une copie (`${APP_SLUG:-<slug>}`) : c'est une
  dérive, pas une identité — l'identité vit dans `.env` et `hub-app.yaml` (§2) ;
- la release de l'app (un pin qui avance l'entraîne) et le découpage des commits.

## 5. Une app à la fois, à la demande

C'est la règle du parc : la synchro se fait **app par app, à la demande** — jamais de
passe sur toute la flotte. Chaque adoption est une opération à part : une app, un travail
isolé, un diff relu, des commits par intention. Lancer `make sync-template` partout ne
montre que des états : il ne change rien.
