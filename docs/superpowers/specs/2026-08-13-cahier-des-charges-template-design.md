# Design — Canevas de cahier des charges interactif (outil dev intégré au template)

- **Date** : 13 août 2026
- **Statut** : Validé (brainstorming), en attente de plan d'implémentation
- **Composant** : `HUBapp_TEMPLATE_base/` (nouveau fichier `cahier-des-charges.html` + README)
- **Bump de version prévu** : feat → **minor** depuis `main` (`2.10.0` → `2.11.0`). Le numéro final dépend de l'ordre de fusion (si `feat/sync-env-hub-host` merge avant, base = `2.11.0` → `2.12.0`). Résolu au moment du release par le skill `release-on-main`.

---

## 1. Contexte & problème

Le template `HUBapp_TEMPLATE_base` couvre parfaitement la partie **technique** (FastAPI, React, auth Hub, M2M, backup, design-system HUBCSS, skills de vérification…). Il manque en revanche un **cadrage métier structuré** : quand on démarre une nouvelle app, on dispose de peu d'outils pour poser, **en amont du code**, la structure métier du projet.

Aujourd'hui ce cadrage se fait de mémoire ou sur un brouillon libre, ce qui entraîne :
- des oublis (acteurs, règles de gestion, intégrations M2M) découverts tardivement ;
- un manque d'anticipation sur les choix structurels (modèle de données, flux, endpoints) ;
- une doc métier initiale inexistante ou non normalisée d'une app à l'autre.

### Besoin exprimé

Un **outil de conception purement technique**, à usage du développeur (rempli en atelier avec le métier/client), qui structure le besoin métier en un **vrai cahier des charges** réutilisable comme doc de référence vivante et comme base de la structure du projet.

---

## 2. Objectifs & non-objectifs

### Objectifs

- **Cadrage initial + guide vivant** : remplir le canevas au démarrage d'une app, puis le garder à jour au fil du projet (va-et-vient).
- **Usage en atelier** : vocabulaire **accessible** (le métier/client remplit avec le dev), donc un minimum de jargon.
- **Sortie = cahier des charges** : un document Markdown structuré, versionnable, à ranger dans `docs/` du dépôt de l'app.
- **Guide vivant sans backend** : export/import JSON pour reprendre l'édition entre sessions (pas de persistance applicative).
- **Cohérence visuelle du parc** : reprendre les tokens HUBCSS du design-system.
- **Logigramme réel** : un vrai flowchart, pas un simple arbre indenté.
- **Zéro dépendance d'infra** : un fichier HTML statique, ouvrable directement dans le navigateur, sans build ni serveur.

### Non-objectifs

- **Pas** de persistance backend / BDD (YAGNI — l'export suffit pour un outil de spécification).
- **Pas** de sauvegarde locale `localStorage` (le round-trip JSON couvre le besoin de reprise).
- **Pas** d'intégration dans la React app du template : l'outil est **découplé**, une page HTML statique séparée (choix explicite : outil purement technique de dev).
- **Pas** d'éditeur graphique « cliquer-pour-relier » pour le logigramme (Mermaid texte suffit, est plus rapide et exportable).
- **Pas** de multi-utilisateur temps réel / collaboration concurrente (l'atelier se fait sur un poste).
- **Pas** de génération automatique de code à partir du canevas (le canevas *guide*, il ne *génère* pas).

---

## 3. Décisions de design (récapitulatif validé)

| # | Décision | Alternative écartée |
|---|---|---|
| D1 | **Usage** : cadrage initial + guide vivant. | Doc figée (perte de pertinence) ; guide purement vivant sans amorçage. |
| D2 | **Audience** : dev + métier/client en atelier → vocabulaire accessible. | Dev seul (trop de jargon) ; équipe large (complexité inutile). |
| D3 | **Persistance** : export Markdown (livrable) + export/import JSON (reprise). Aucune BDD, aucun `localStorage`. | Sauvegarde backend (surdimensionnée) ; `localStorage` seul (lié au poste, peu portable). |
| D4 | **Emplacement** : page HTML statique **séparée**, fichier `cahier-des-charges.html` à la racine du template. | Composant dans la React app (parasiterait l'app finale) ; page dans une route (impose le runtime React). |
| D5 | **Visuel** : tokens HUBCSS via `frontend/public/design-system/current/global.css`. | HTML/CSS indépendant (double maintenance, rupture visuelle). |
| D6 | **Logigramme** : **Mermaid.js** (textarea + aperçu live). | Arbre indenté (pas un « vrai » logigramme) ; éditeur graphique DnD (lourd, export indirect). |
| D7 | **Mise en page** : **hybride** — colonne principale en **accordéons** + **sommaire** sticky pour naviguer. | Wizard linéaire (mauvais pour le va-et-vient) ; canevas grille (illisible à 10 sections riches). |

---

## 4. Architecture technique

### 4.1 Fichier unique, stack minimale

Un **seul fichier HTML autonome** à la racine du template : `HUBapp_TEMPLATE_base/cahier-des-charges.html`.

- **HTML/CSS/JS vanilla** — pas de framework, pas de bundler, pas d'étape de build.
- **Aucun backend**, aucune route API, aucune dépendance au runtime de l'app React.
- Ouverture : double-clic (`file://`) ou servi ; fonctionne sans rien lancer.

### 4.2 Ressources externes chargées

| Ressource | Source | Rôle |
|---|---|---|
| HUBCSS (tokens + dark mode) | `frontend/public/design-system/current/global.css` (chemin relatif depuis la racine du template) | Thème, tokens `--hub-*`, bascule `[data-theme]` |
| Mermaid.js | CDN unpkg (`mermaid.min.js`) | Rendu live du logigramme §7 |
| Le reste (accordéon, builders, export) | `<style>` et `<script>` inline dans le fichier | UI de l'outil |

**Fallback hors-ligne** : si le CDN Mermaid est injoignable, le bloc §7 affiche le source Mermaid brut (le logigramme reste éditable/exportable, simplement non rendu visuellement). **Option** : « vender » Mermaid localement (ex. `frontend/public/design-system/current/mermaid.min.js`) si le parc privilégie le hors-ligne — laissé en option, non bloquant pour la v1.

### 4.3 Thème & dark mode

- Un `<style>` local définit la mise en page de l'outil (accordéon, sommaire, builders) en **utilisant uniquement les tokens `--hub-*`** (ou leurs alias). **Aucune couleur en dur.**
- Un bouton bascule pose `data-theme="light"|"dark"` sur `<html>` (mécanisme identique à l'app React). La préférence est conservée via un **paramètre d'URL** (`?theme=dark`) — **aucune persistance locale** de quelque nature que ce soit (cohérent avec le choix « export uniquement »).

### 4.4 Modèle de données (en mémoire)

L'état du canevas est un objet JS unique sérialisable en JSON :

```jsonc
{
  "meta": { "app": "", "slug": "", "version": "1.0", "updatedAt": "…" },
  "sections": {
    "identite":    { "objectif": "", "contexte": "", "fait": "", "neFaitPas": "" },
    "acteurs":     [ { "role": "user", "libelle": "", "description": "" } ],
    "donnees":     [ { "nom": "", "description": "", "champs": [
                        { "nom": "", "type": "text", "role": "info", "note": "" } ] } ],
    "interactions":[ { "entite": "<depuis §donnees>", "c": [], "r": [], "u": [], "d": [] } ],
    "affichage":   [ { "nom": "", "objectif": "", "type": "liste", "donnees": "" } ],
    "regles":      [ { "regle": "", "portee": "global", "severite": "bloquante" } ],
    "logigramme":  { "mermaid": "flowchart TD\n  …" },
    "m2m":         [ { "app": "", "direction": "consomme", "endpoint": "", "description": "" } ],
    "fonctions":   [ { "endpoint": "", "methode": "GET", "description": "" } ],
    "exigences":   { "perf": "", "securite": "", "contraintes": "", "dependances": "" }
  }
}
```

Toute l'UI (builders, matrice CRUD, accordéons) est une **vue** sur cet objet ; toute modification le met à jour ; l'export Markdown/JSON en découle.

---

## 5. Structure du cahier des charges (10 sections)

Chaque section est un **builder structuré** (champs typés), pas du libre texte brut — afin de produire un export propre et d'anticiper les choix structurels.

| § | Section (clé) | Type de champs | Notes |
|---|---|---|---|
| 1 | **Identité & contexte** (`identite`) | Texte : nom, slug, objectif (1 phrase), contexte métier, périmètre *fait / ne fait pas* | `meta.app`/`meta.slug` synchronisés avec cette section |
| 2 | **Acteurs & rôles** (`acteurs`) | Liste +/− : `{ rôle (viewer/user/manager/admin), libellé métier, description }` | Rôles alignés sur ceux du Hub |
| 3 | **Données** (`donnees`) | **Builder d'entités** : entités +/−, chacune avec champs +/− `{ nom, type, rôle (id/info/relation), note }` | Source de vérité pour §4 et §9 |
| 4 | **Interactions × données** (`interactions`) | **Matrice CRUD** : lignes = entités (auto depuis §3), colonnes C/R/U/D, chaque case = rôles cochés | Se resynchronise sur les entités de §3 |
| 5 | **Affichage & objectifs** (`affichage`) | Liste +/− : `{ nom, objectif, type (liste/détail/dashboard/form/autre), données affichées }` | — |
| 6 | **Règles de gestion** (`regles`) | Liste +/− : `{ règle, portée (globale/par entité), sévérité (bloquante/avertissement) }` | — |
| 7 | **Logigramme** (`logigramme`) | Textarea Mermaid + **aperçu live** côte à côte + antisèche de syntaxe + modèle de départ | Rendu Mermaid debounce ~300 ms |
| 8 | **Intégrations M2M** (`m2m`) | Liste +/− : `{ app partenaire, direction (consomme/expose), endpoint, description }` | Référence les apps du parc |
| 9 | **Fonctions/backend** (`fonctions`) | Liste éditable + bouton **« pré-remplir depuis §3+§4 »** (génère les endpoints CRUD suggérés par entité) | Suggestions ajoutées, non écrasantes (on conserve les saisies manuelles) |
| 10 | **Exigences non-fonc.** (`exigences`) | Texte catégorisé : perf, sécurité, contraintes, dépendances | — |

### 5.1 Comportement de la matrice CRUD (§4)

- Les **lignes** (entités) proviennent automatiquement des entités définies en §3. La synchronisation se fait **par nom** : ajout/suppression d'entité se répercute ; en revanche un *renommage* crée une ligne vierge (les rôles de l'ancien nom sont perdus) — cas rare en atelier, volontairement non géré (YAGNI, modèle name-based).
- Chaque case (entité × action) propose les 4 rôles en **cases à cocher**. Export Markdown : un tableau entités × CRUD avec, par case, la liste des rôles.

### 5.2 Pré-remplissage des fonctions (§9)

- Le bouton « Pré-remplir depuis §3+§4 » génère, pour chaque entité ayant au moins une action CRUD cochée en §4, les endpoints REST suggérés (`GET /api/{entite}`, `POST /api/{entite}`, `PUT /api/{entite}/{id}`, `DELETE /api/{entite}/{id}`).
- Ces suggestions sont **ajoutées** à la liste existante (marquées `[suggéré]`), jamais écrasées. L'utilisateur peut les éditer/supprimer.

---

## 6. Export, import & ergonomie globale

| Fonction | Détail |
|---|---|
| **Export Markdown** | Bouton → téléchargement de `cahier-des-charges.md`. Document structuré (titres §1→§10, tableaux pour acteurs/données/CRUD/affichage/règles/M2M/fonctions, bloc ```` ```mermaid ```` pour le logigramme rendu sur GitHub). Inclut un en-tête (app, slug, version, date). |
| **Export JSON** | Téléchargement de `cahier-des-charges.json` (objet §4.4). Sert de **sauvegarde** du guide vivant. |
| **Import JSON** | Bouton/fichier → charge un `.json` et régénère toute l'UI. Permet de **reprendre l'édition** à une session ultérieure (guide vivant, pas de backend). Validation basique du schéma à l'import. |
| **Imprimer / PDF** | CSS `@media print` : tous les accordéons ouverts, sommaire masqué, couleurs préservées. `Ctrl+P` du navigateur produit un PDF propre. |
| **Sommaire sticky** | Colonne gauche fixe : liens 1→10 avec **indicateur de remplissage** (● section commencée / ○ vide). Clic → ouvre l'accordéon cible et y scrolle. |
| **Barre de progression** | En-tête : « X/10 sections commencées ». |
| **Validation douce** | Champs obligatoires minimaux signalés visuellement (ex : nom + slug + objectif en §1). N'**empêche pas** l'export (un brouillon partiel reste exportable). |
| **Anti-perte onglet** | Un `beforeunload` avertit si la saisie n'a pas été exportée (rappel d'export JSON/Markdown). **Aucune persistance locale** — cohérent avec le choix « export uniquement ». |

### 6.1 Layout hybride (D7)

- **Colonne gauche** (sticky) : sommaire numéroté + progression.
- **Colonne droite** : les 10 sections en **accordéons**. Une section ouverte à la fois par défaut (ouverture multiple autorisée si l'utilisateur le souhaite).
- En-tête global : titre de l'app, boutons Export MD / Export JSON / Import JSON / Imprimer / Thème.
- Responsive : en fenêtre étroite, le sommaire passe en haut (accordéon repliable).

---

## 7. Visuel & tokens (cohérence parc)

- **Uniquement des tokens** `--hub-*` (ou alias) : `--bg-primary`, `--bg-secondary`, `--text-primary`, `--text-secondary`, `--accent`, `--border`, `--radius-hub`, `--shadow-hub`, etc. **Aucune couleur en dur**, aucun override dark manuel.
- Composants UI de l'outil (boutons, inputs, cartes d'entité, badges de rôle/section) stylés via un `<style>` local reprenant les conventions du template (`.btn`, `.btn-primary`, `.card`, etc., adaptés au contexte statique).
- Icônes : Bootstrap Icons déjà livrés dans `design-system/current/bootstrap-icons/` (pas d'emoji).
- Typographie : tokens `--hub-font-sans` / `--hub-font-mono`.

---

## 8. Intégration au template

- **Nouveau fichier** : `HUBapp_TEMPLATE_base/cahier-des-charges.html`.
- **README** : ajout d'une section « 📋 Canevas de cahier des charges » pointant vers le fichier, expliquant l'usage (ouvrir dans le navigateur, remplir en atelier, exporter le `.md` dans `docs/`).
- **`.gitignore`** : aucun changement (l'outil ne produit rien dans le dépôt lui-même — les exports sont rangés manuellement par le dev).
- **Aucun impact** sur le build Docker, le backend, le frontend React, le Makefile. L'outil est purement additif et isolé.

---

## 9. Vérification (critères d'acceptation)

Comme ce fichier vit dans le template (`HUBapp_TEMPLATE_base/`), le cycle `verify-feature` de l'app **ne s'applique pas** directement (c'est un fichier HTML isolé, pas un composant de l'app React). La vérification est **manuelle** :

1. **Ouverture** : ouvrir `cahier-des-charges.html` dans un navigateur → l'outil s'affiche, thèmé HUBCSS, dark mode fonctionnel.
2. **Saisie** : remplir chaque section (ajout/suppression d'entités, champs, lignes de listes) → l'état se met à jour, la matrice CRUD se resynchronise avec §3.
3. **Logigramme** : saisir un flowchart Mermaid → aperçu live correct.
4. **Export Markdown** : télécharger le `.md` → rendu correct (titres, tableaux, bloc mermaid) sur GitHub/éditeur.
5. **Round-trip JSON** : export JSON → rechargement de la page → import JSON → l'état est intégralement restauré.
6. **Impression** : `Ctrl+P` → PDF propre (accordéons ouverts).
7. **Pré-remplissage §9** : bouton génère les endpoints CRUD suggérés sans écraser les saisies manuelles.
8. **Cohérence visuelle** : aucune couleur en dur ; bascule dark/light correcte.
9. **Release** : bump `VERSION` 2.11.0 → 2.12.0 + entrée CHANGELOG (feat) avant tout push vers `main` (skill `release-on-main`).

---

## 10. Risques & mitigations

| Risque | Mitigation |
|---|---|
| Mermaid injoignable (réseau/CDN) | Fallback : source Mermaid affiché brut, logigramme reste éditable et exportable. Option « vender » local. |
| `file://` + chemin relatif vers `global.css` cassé si le fichier est déplacé hors du template | Le fichier reste à la racine du template ; le README documente l'ouverture depuis le repo. |
| Éditeur statique trop rigide vs. besoins métier variés | Chaque section liste est +/− illimitée ; §6 (règles) et §10 (exigences) restent en texte libre pour la souplesse. |
| Surcharge de 10 sections | Layout hybride + sommaire + indicateurs de remplissage pour ne pas se perdre. |

---

## 11. Périmètre de la v1 (YAGNI)

**Inclus** : 10 sections structurées, layout hybride, logigramme Mermaid, export Markdown, export/import JSON, impression, dark mode, pré-remplissage §9.

**Exclu (futur possible)** : génération de code, multi-utilisateur temps réel, templates de canevas par domaine, intégration au moteur de migration `migrate-app-template`, persistance backend.
