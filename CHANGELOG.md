## v2.4 — 2026-12-24
Un désaccord Gaia/ZTF n'est plus un rejet.

- **Constat mesuré** : sur les candidats tirés de Gaia, ZTF renvoie des centaines de points
  et **aucun dip** — le dip Gaia date de 2014-2017, ZTF couvre 2018-2026. Exemple réel :
  RA 286.6564 / Dec 3.7780 → Gaia 6/6 (ΔG 0,60 mag), ZTF 959 points en g + 857 en r,
  profondeur 0,00. Le candidat était classé `rejected` alors que les deux relevés
  disent simplement des choses différentes.
- **Correctif** : quand `badge = contested` **et** que Gaia confirme, le statut passe à
  **`review`**, avec un motif explicite (« ZTF and Gaia disagree: Gaia 6/6 with depth 0,60
  mag, ZTF score x/10 over N g points; human decision required »). Rien n'est supprimé,
  c'est l'humain qui tranche.
- Conforme à la règle du projet : **aucun candidat n'est rejeté parce qu'un télescope ne
  le voit pas.** Le seuil 7/10 décide de la mise en avant, jamais de l'existence.
- Tests : 4 cas de badge (ZTF dip/plat × Gaia ok/muet) → **4/4**, cascade Gaia **11/11**,
  suite du dépôt inchangée (mêmes 6 échecs préexistants).

## v2.3 — 2026-12-24
Correctif bloquant : le workflow échouait à la fin de **chaque** run.

- **Symptôme** : `ValueError: catalogue.csv header must be ['seq','id',...11 colonnes]`.
- **Cause** : `catalogue.csv` est en **v2 (20 colonnes)** ; `read_csv()` exigeait l'**égalité
  stricte** avec l'ancien contrat v1 (11 colonnes). Le contrôle se faisait dans
  `merge_outputs()`, donc **après** les mesures : le run travaillait, puis mourrait sans
  écrire `decisions.csv`. Aucune décision n'a jamais été enregistrée par cette voie.
- **Correctif** : `read_csv()` vérifie désormais que les colonnes attendues sont **présentes**
  (sous-ensemble), pas que la liste est identique. Le format v1 (11 col.) et le format
  v2 (20 col.) sont acceptés. Une colonne réellement manquante reste une erreur explicite,
  avec le nom de la colonne dans le message.
- **Vérifié** : reproduction de la panne avec le `catalogue.csv` réel du dépôt, puis
  succès après correctif ; un fichier bidon est toujours refusé ; le format v1 passe encore.
- `catalogue.csv` reste **en lecture seule** : le workflow ne l'écrit toujours pas.

## v2.2 — 2026-12-24
Critères Gaia recalibrés sur trois archétypes réels, avant publication des données.

- **Le critère de couleur est retiré.** `range_mag_bp` et `range_mag_rp` sont des minima/maxima
  sur 34 mois, pris à des **transits différents** : leur différence n'est pas la couleur d'un
  même événement. Mesuré sur les vrais candidats à poussière, ce critère les rejetait tous —
  MV Lyr 0,922 mag · UX Ori 0,602 · WW Vul 0,546. Gaia note désormais **6 critères sur 10**,
  et **le test achromatique reste ZTF-only** (critère 6, bandes g/r/i simultanées).
- **Seuil `ruwe` relevé de 1,4 à 3,0.** UX Ori mesurait 1,64 et était rejetée : les étoiles
  jeunes portent un disque ou un compagnon. À 1,4, Gaia excluait la classe même que le
  catalogue cible.
- **Plage utile corrigée : G 8 → 16**, pas 3 → 16. Gaia publie la photométrie des étoiles
  brillantes mais pas leur variabilité (saturation BP/RP) : R CrB et VY Scl n'ont aucune
  entrée dans `vari_summary`.
- **Validation sur archétypes :** MV Lyr **6/6** · UX Ori **6/6** → `gaia_ok = true`.
- **Cache versionné** (`CACHE_VERSION = v2.2-6crit`) : une entrée calculée avec d'anciens
  critères n'est plus resservie. Sans cela, `gaia_max_score` restait à 7 sur des mesures
  faites avant le changement de seuils. Une entrée est aussi ignorée si sa note maximale
  ne correspond plus au jeu de critères courant.
- `sweep()` : filtre de couleur **désactivé par défaut** (`gray=None`) — il rejetait les
  trois archétypes. 200 candidats produits le 24/12 : 45 % invisibles pour ZTF (Dec < −31°),
  32 % trop brillants (G < 13,5).

- **Site mis à jour** : `method.html` gagne une section Gaia (`#gaia`) avec les 6 critères,
  les deux seuils corrigés et le tableau de ce que Gaia ne sait pas faire ; `index.html`
  nomme les deux relevés.

## v2.1 — 2026-12-24
Gaia passe en premier dans la cascade de mesure.

- Nouveau module **`gaia_stage.py`** (Python, stdlib seule, aucune clé, aucun token) : mesure Gaia DR3
  par position (cône 1,8″) et note **7 critères** — profondeur (ΔG ≥ 0,50), dip gris (\|ΔBP−ΔRP\| ≤ 0,15),
  ≥ 20 transits, base ≥ 500 j, dip vu en BP, dip vu en RP, `ruwe` < 1,4.
- **`batch_verify.py`** : Gaia est appelé **avant** ZTF. Jamais bloquant (3 essais, puis repli silencieux).
  ZTF reste seul juge des 10 critères. Nouveaux champs additifs dans `measured_values` :
  `gaia_status`, `gaia_ok`, `gaia_score`/7, `gaia_range_g`, `gaia_gray`, `gaia_n_points`,
  `gaia_baseline_days`, `gaia_source_id`, et **`badge`**.
- **5 badges**, un seul à la fois : `verified` (ZTF+Gaia d'accord), `measured` (mesuré, sous seuil),
  `gaia-only` (ZTF indisponible, Gaia confirme → **revue humaine, jamais un rejet**),
  `contested` (désaccord → décision humaine), `unmeasured` (rien de mesurable).
- **`Code.gs`** : la carte candidat affiche le badge et les valeurs Gaia (ΔG, gris, points, note /7).
  Aucune colonne ajoutée à `catalogue.csv` : le badge vit dans `measured_values`.
- Garde-fous : `GAIA_ENABLED=0` désactive l'étage, `GAIA_MAX_QUERIES` (défaut 200) plafonne les appels
  par run, cache disque `gaia_cache.json`.
- Tests : cascade **11/11**, console **73/73**.

# Changelog — DSX, Dipping Stars Catalogue

Le catalogue est versionné. Un numéro de record n'est **jamais** réutilisé, une ligne n'est **jamais** supprimée :
une erreur devient `status: withdrawn`, avec sa raison.

## v2.0 — 2026-12-24
Les boutons du portail ne naviguent plus : ils appellent le serveur en direct.

- Cause réelle : la **navigation** vers l'URL `/exec` au moment du clic était bloquée par le navigateur (« script.google.com n'autorise pas la connexion »), alors que l'affichage de la page fonctionnait.
- Correction : les boutons (ACCEPT, REJECT, Relancer, Approuver, Refuser, Publier d'un coup, Publier maintenant, Enregistrer) appellent **`google.script.run.consoleAction(action, params)`**. **Aucune redirection, aucune requête HTTP du navigateur, aucun cookie** → le blocage ne peut plus se produire.
- Nouvelle fonction publique **`consoleAction`** (visible du navigateur) : valide la clé, exécute, renvoie `{ok, message}`.
- Le message de résultat revient dans l'URL (`?msg=…&ok=…`) et s'affiche en haut de la console : vert si ça a marché, rouge sinon.
- Les routes GET restent en secours si `google.script.run` est indisponible.

## v1.9 — 2026-12-24
Console unique : un seul lien, plus aucun POST.

- **`?page=console&key=…`** remplace les deux pages précédentes (`?page=validation` et `?page=types` y mènent désormais aussi). Une seule adresse, quatre sections : **Décider**, **Types**, **Ajouter un objet**, **Journal**.
- Tous les boutons sont des formulaires **GET** : le blocage « script.google.com n'autorise pas la connexion » ne peut plus se produire.
- **Décider** : score, veto, profondeur, durée, magnitude → ACCEPT / REJECT / Relancer, plus « Publier les N d'un coup ».
- **Types** : approuver ou refuser une proposition, et en enregistrer une reçue par mail (menu des six types officiels).
- **Ajouter un objet — publication directe** : écrit le record immédiatement, **sans file, sans score, sans attente**. Le contrôle de doublon (10″) reste actif ; la case « forcer » exige une raison. Mail automatique au soumetteur si une adresse est fournie.
- **Journal** : les 8 dernières actions (onglet `DecisionsLog`).
- Verrous non imbriqués : `accepterLot` et `ajouterObjetDirect_` prennent leur propre verrou, la console ne double jamais le verrou.

## v1.8 — 2026-12-24
Correctif : les boutons du portail ne fonctionnaient pas (« script.google.com n'autorise pas la connexion »).

- Cause : Apps Script refuse le **POST** d'un formulaire HTML servi par une web app publique.
- Correction : les **12 formulaires du portail passent en GET** (`method="get"`), et `doGet` route les actions via `routeValidationGet_` (login, accept, reject, retry, accept_all, type_approve, type_reject, type_add). Les mêmes fonctions sont appelées, avec la même clé de sécurité ; `doPost` reste en place pour le robot GitHub.
- Après une action, la page de résultat affiche la confirmation en vert : *« Approuvé : DSX-2026-0014 est maintenant « VY Scl low state », crédité à … »*.

## v1.7 — 2026-12-24
Publication en lot et propositions de type.

**Code (`Code.gs`)**
- **`importerLot('lot.csv')`** : importe un CSV déposé dans le Drive. Colonnes `ra`, `dec`, `submitted_by`, `consent` obligatoires ; `email`, `notes`, `source`, `literature_discoverer` facultatifs (noms tolérants aux accents et à la casse). Validation ligne par ligne : coordonnées, nom obligatoire, **consentement obligatoire**, doublon **contre le catalogue** et **à l'intérieur du lot**. Import **idempotent** : relancer ne crée pas de doublon. Chaque ligne entre dans la file en `queued` et suit le circuit normal (le robot la mesure).
- **`accepterLot([...])`** : publie N candidats en **un seul commit** (un GET, N lignes, un PUT) au lieu de N commits. Tout est validé avant d'écrire : une ligne en doublon est écartée, les autres passent. Numérotation `DSX-YYYY-NNNN` continue. Mails : 40 immédiats, le reste part par tranches de 5 min via `Delivery`.
- **Bouton « Publier les N candidats d'un coup »** dans le portail (confirmation demandée) → `handleAcceptAll_`.
- **`proposerType_(record, type, proposeur, raison, base)`** + feuille `TypeProposals` + `onFormSubmitType` (formulaire Google facultatif) : les propositions de type sont listées, avec **Approuver / Refuser**.
- **Page `?page=types`** : liste des propositions en attente, formulaire pour saisir une proposition reçue par mail, historique des traitées.
- L'approbation écrit le type dans `catalogue.csv`, crédite le proposeur dans **`class_by`** (« Type proposed by ») et laisse le découvreur intact.
- `catalogueRowFrom_` : une seule définition des 20 colonnes, partagée par l'acceptation unitaire et l'acceptation en lot.

**Site**
- `report.html` liste les **six types officiels** et rappelle que le proposeur est crédité comme *Type proposed by*, le découvreur restant celui qui a trouvé l'objet.

## v1.6 — 2026-12-23
- **Licences explicites** : `LICENSE` (MIT pour le code du site) et `LICENSE-DATA` (CC BY 4.0 pour `catalogue.csv`). GitHub affiche enfin une licence au lieu de « none ».
- **Le portail ne masque plus les erreurs** : au lieu de « Action non terminée », il affiche la cause technique réelle (jeton expiré, en-tête de `catalogue.csv` modifié, quota API) et rappelle que **rien n'a été écrit**.
- **Compteurs Tier 1 / Tier 2** sur l'accueil : le ratio est la mesure honnête de ce que le catalogue apporte.

## v1.5 — 2026-12-23
Corrections issues de l'audit des risques.

**Code (`Code.gs`)**
- `classerDSX` est **strict** : un type hors liste est refusé avec la liste des six valeurs (avant, il était accepté et le record devenait invisible dans tous les groupes du catalogue). Les majuscules, tirets et espaces sont normalisés : `vy-scl low STATE` → `VY Scl low state`.
- **`accepterMalgreDoublon(seq, raison)`** : soupape pour les amas denses, où deux étoiles distinctes peuvent être à moins de 10″. La raison est **obligatoire** et reste écrite dans la file, le journal et le catalogue (`duplicate_override`). Sans raison, rien n'est écrit.
- **`verifierJeton()`** : lit la date d'expiration du jeton GitHub et alerte à moins de 60 jours. Un jeton expiré coupe le pipeline **en silence** — c'était la panne la plus dangereuse du système.

**Site**
- Section **Limits of this catalogue** : fenêtre de magnitude (G 14–17, saturation à 14,5), cadence, période supérieure à la baseline, photométrie seule, score non calibré, blending.
- Formulation exacte du veto : *no periodicity detected within the available baseline (~900 days)*.
- Section **Privacy and personal data** : ce qui est collecté, ce qui est publié, les adresses email **jamais** publiées, retrait d'un nom sur simple demande en 30 jours.

## v1.4 — archivée et citables — 2026-12-23
- **Zenodo DOI version** : `10.5281/zenodo.25583473` · **DOI concept (toutes versions)** : `10.5281/zenodo.25583472`.
- Enregistrée auprès de DataCite par Zenodo (CERN). Licence CC BY 4.0. Créateur : Mokri, Abdeljalil.
- Le DOI est affiché dans le bloc *Cite this catalogue*, dans `CITATION.cff`, dans ce README et dans le pied de page des cinq pages.

## v1.4 — 2026-12-23
- **« Check it yourself »** sur chaque fiche : un lien direct vers la photométrie ZTF brute de l'objet (IRSA, rayon 3″) + un bouton « Copy position » à coller dans SIMBAD ou VSX.
- Vérifié en direct : la requête IRSA renvoie bien le CSV (`oid,expid,hjd,mjd,mag,magerr,catflags,filtercode,…`) pour une position test. Les liens de recherche SIMBAD/VSX ne sont **pas** publiés : ces services bloquent les requêtes automatisées et changent d'URL — un lien mort sur 500 fiches serait pire que pas de lien.
- Aucune modification du schéma, du filtre ni de `Code.gs`.

## v1.3 — 2026-12-23
- **Chaque badge a maintenant son mini logo** (SVG en ligne, 12 px) : entonnoir = screened, coche = verified, cercle barré = withdrawn, cible = tier 1, deux cercles = tier 2, point d'interrogation = unknown, étincelle = new, flèche circulaire = type revised.
- Icônes réalisées en masque CSS : elles prennent automatiquement la couleur du badge et restent nettes à toute taille, sans requête réseau.
- Aucun fichier image supplémentaire : les 8 logos sont embarqués dans les trois pages.

## v1.2 — 2026-12-23
- **Système de badges** (8), dérivés des données et jamais attribués à la main :
  `Screened`, `Verified`, `Withdrawn`, `Tier 1`, `Tier 2`, `Unknown type`, `New`, `Type revised`.
- Chaque badge est expliqué en deux colonnes : **ce qu'il affirme** / **ce qu'il n'affirme pas** (section « What the badges mean » sur l'overview).
- Spécification technique sur la page Method : chaque badge = une condition sur une colonne de `catalogue.csv`.
- Les records `withdrawn` sortent des listes mais restent trouvables par leur numéro, avec un bandeau rouge. Ils ne sont jamais supprimés.
- Carte sociale `og-card.png` (1200×630) + balises `og:image` / `twitter:image` sur les cinq pages.
- Nouvelle section **« What is in this repository »** (`method.html#files`) : chaque fichier du dépôt expliqué, avec une note sur le fait que le site n'a **aucun accès en écriture** aux données.
- Pied de page unifié sur les cinq pages (version, changelog, files, badges, report, cite).

## v1.1 — 2026-12-23
- Le nom public devient **DSX** uniquement (DISCO abandonné).
- `source` ajoutée (20 colonnes) : `Public submission`, `Literature`, ou nom du catalogue d'origine.
- **Refus de doublon avant écriture** : une position déjà cataloguée à moins de 10″ est refusée à l'acceptation ; rien n'est ajouté.
- Les **10 critères du filtre sont publiés** sur la page Method (seul le détail par objet reste interne) : « reproductible » devient vérifiable.
- Politique de crédit écrite : un objet trouvé dans VSX crédite **la personne nommée dans VSX**, jamais VSX, jamais DSX ; mention explicite « DSX claims no discovery » sur les Tier 2.
- « Screening score » renommé **internal quality score**.
- Page 404, `robots.txt`, `sitemap.xml`, `README.md`.

## v1.0 — 2026-12-23
Première version publique.

- Schéma `catalogue.csv` — 19 colonnes : `seq, id, ra, dec, dip_depth, dip_duration, depth_err, n_events, class, class_by, class_date, tier, score, verified_by, wise_excess, submitted_by, literature_discoverer, date, status`.
- Type attribué à la main par le mainteneur, avec justification enregistrée (`Classifications`) et nom du proposeur crédité sur la fiche.
- `verified_by` : confirmation indépendante nommée (spectre, publication). Vide = non vérifié, et la fiche le dit.
- Six types : `unclassified`, `Young-star dust dip`, `VY Scl low state`, `RCB blue decline`, `Planetesimal debris`, `Other aperiodic dip`.
- Deux tiers : 1 = découverte, 2 = déjà publié dans la littérature.
- Site : 3 pages (`index`, `catalogue`, `method`) + `report.html` pour les corrections.
- Licence des données : CC BY 4.0.

## Modèle d'entrée
```
## v1.1 — AAAA-MM-JJ
- Ajout : ...
- Retrait : DSX-2026-0007 (raison) 
- Correction : DSX-2026-0012, type changé de X à Y (motif)
```
