# DISCO / DSX — mise en place (débutant)

Projet indépendant de candidates d’étoiles à creux à partir de données publiques. **Une sortie automatique n’est ni une découverte confirmée ni une garantie.** Aucun mot de passe n’est collecté. Les règles ci-dessous sont celles validées par le responsable du projet.

## Contenu

`index.html` (site autonome), `catalogue.csv` (en-tête seulement), `verify.py` (analyse complète), `seed.py` (import VizieR crédité), `apps_script.gs`, `.github/workflows/nuit.yml`, modèles d’e-mails/forums et licence MIT.

Le CSV utilise l’en-tête :
`seq,id,ra,dec,dip_depth,dip_duration,wise_excess,submitted_by,literature_discoverer,date,status`.
`seq` est le numéro complet de fiche au format `DSX-YYYY-NNNN`, remis à `0001` chaque année ; `id` est la désignation permanente fondée sur les coordonnées. `submitted_by` contient uniquement Prénom + Nom, jamais l’adresse e-mail. Le courriel sert à répondre au proposant et n’est pas écrit dans le dépôt public. Les valeurs de mesure par critère figurent dans le CSV de sortie de `verify.py`.

## Règles d’analyse figées

- Filtre qualité : `(catflags & 32768) == 0` (parenthèses essentielles).
- Référence par bande : médiane des magnitudes. `MAD = médiane(|mag − médiane|)`, `σ = max(1,4826 × MAD, 0,02 mag)`. Seuil de creux = `mag ≥ médiane + max(0,5 mag, 4σ)`.
- Un épisode regroupe les points de creux consécutifs espacés d’au plus 1 jour ; épisode admissible s’il a au moins deux points et une durée (dernier − premier) strictement supérieure à 1 jour.
- Critère répétition : au moins deux épisodes au total et au moins un épisode dans chaque bande.
- Achromaticité : différence des amplitudes ≤ 0,1 mag, seulement si la fenêtre a au moins deux points dans **chaque** bande. Comme g et r ne sont pas simultanés, fenêtres élargies d’un jour de part et d’autre ; si le nombre de points est insuffisant, c’est non évaluable → `review`, never `rejected` for this reason alone.
- Périodicité : Lomb–Scargle séparé en g et r sur magnitudes centrées sur leur propre médiane. Périodique si FAP < 1 % et au moins deux cycles couverts. Recherche limitée aux périodes de 0,1 jour à la moitié de la base temporelle ; cette borne et l’échantillonnage restreignent la portée du test.
- Statuts : `accepted`, `review`, `rejected`. La fonction Apps Script est délibérément **provisoire** (critères 1, 3 et 5 seulement ; elle ne teste ni la couleur finale ni Lomb–Scargle). Seul `verify.py` fournit un verdict complet. Les mesures, seuils, nombres de points/épisodes, FAP et détails couleur sont écrits dans le CSV de sortie.

## A. Tests locaux / Google Colab — avant toute publication

1. Ouvrir [colab.research.google.com](https://colab.research.google.com) → **Nouveau notebook**.
2. Dans une cellule, exécuter : `!pip -q install numpy astropy`.
3. Importer `verify.py` : panneau gauche **Fichiers** → **Importer dans la session** → choisir ce fichier depuis le ZIP décompressé (ou téléverser le ZIP et décompresser).
4. Tester les coordonnées invalides :
   ```python
   from verify import verdict
   verdict(166.59504, 95.0)
   ```
   Expected: `rejected`, reason `Invalid coordinates` — no network request.
5. Tester A puis B (appels réseau IRSA) :
   ```python
   verdict(167.28500, 0.70733)
   verdict(256.21817, 16.87553)
   ```
   Expected: `rejected` on criterion 1 (no qualifying dip). Ces contrôles dépendent du service et de l’état courant des données ; si IRSA échoue, le résultat n’est pas un verdict scientifique : relancer plus tard et conserver l’erreur.
6. Pour obtenir un fichier : `!python verify.py --ra 167.28500 --dec 0.70733 --output test.csv` puis panneau **Fichiers** → menu ⋮ de `test.csv` → **Télécharger**.
7. Inspecter chaque mesure. Do not interpret `review` as `accepted`. Un rejet automatique doit aussi être contrôlé si le service ou les données sont incomplets.

Les deux premières étoiles sont des contrôles de régression fournis par le porteur du projet, pas des objets inventés par ce dépôt. Elles servent à vérifier que les éruptions (pics de luminosité) ne sont pas confondues avec des creux.

## B. Publier le site sur GitHub Pages (clics dans l’ordre)

1. Décompresser le ZIP sur l’ordinateur.
2. Ouvrir `https://github.com/dsxastro/dsxastro.github.io` et vérifier que le compte connecté est `dsxastro`.
3. Cliquer **Add file** → **Upload files**.
4. Glisser-déposer le contenu du dossier décompressé (y compris `.github`). Ne pas téléverser le dossier parent comme sous-dossier.
5. Cliquer **Commit changes** → confirmer sur la branche `main`.
6. Ouvrir **Settings** → **Pages** ; choisir **Deploy from a branch**, branche `main`, dossier `/ (root)`, puis **Save**. Si déjà configuré, ne rien changer.
7. Attendre la fin de **Actions** → workflow Pages (si présent) puis ouvrir `https://dsxastro.github.io`.

## C. Formulaire de propositions (identité Google vérifiée)

1. Ouvrir `https://forms.google.com` connecté au compte propriétaire du projet → **Formulaire vierge**.
2. Titre : `Proposer une candidate DISCO / DSX`. Description : « Les candidates sont évaluées sur données publiques ; aucune découverte n’est affirmée. »
3. **Paramètres** → **Réponses** → activer **Collecter les adresses e-mail** et **Limiter à une réponse** (Google peut exiger une connexion). Ne jamais demander ni stocker de mot de passe.
4. Ajouter questions obligatoires : `RA (degrés)` (réponse courte, validation numérique 0 à 359.999…) ; `Dec (degrés)` (réponse courte, numérique −90 à 90) ; `Prénom` ; `Nom` ; une question de consentement obligatoire intitulée `Consentement` (ou `Consent` si le formulaire est en anglais), avec une case à cocher dont la valeur est exactement `Oui` (ou `Yes` en anglais). Ajouter une question non obligatoire `Référence / justification` et une question non obligatoire `WISE (lien ou mesure)` ; WISE n’est pas un critère obligatoire. The script accepts French or English coordinate/name/consent field labels.
5. Onglet **Réponses** → icône verte Sheets → **Créer une feuille de calcul**.
6. Dans la feuille, ouvrir **Extensions** → **Apps Script**. Effacer le contenu du fichier, coller `apps_script.gs`, cliquer **Enregistrer**.
7. Dans Apps Script, **Paramètres du projet** (engrenage) → **Propriétés du script** → **Ajouter une propriété de script**. Créer `GITHUB_OWNER=dsxastro`, `GITHUB_REPO=dsxastro.github.io`, `GITHUB_BRANCH=main`, `PROJECT_EMAIL=dsx.catalogue@gmail.com`, et seulement après l’étape Sécurité ci-dessous `GITHUB_TOKEN`.
8. Dans Apps Script, choisir la fonction `onFormSubmit` → **Déclencheurs** (icône horloge) → **Ajouter un déclencheur** : fonction `onFormSubmit`, source **Depuis le formulaire**, type **Lors de l’envoi du formulaire** → **Enregistrer**. Autoriser les accès Google affichés.
9. Garder `const TEST = true;`. Envoyer une réponse test via le formulaire. Dans Apps Script → **Executions**, ouvrir l’exécution et consulter les journaux. Avec TEST, aucun e-mail ni commit n’est effectué : seuls des journaux sont écrits.
10. Vérifier que mauvais RA/Dec est rejeté, et que les propositions acceptables sont marked provisionally as `review`. Le script n’enregistre pas un objet comme « retenu » sur la seule base des 3 critères rapides.
11. Seulement après tests et examen du script, basculer `TEST` à `false`. Les mails et écritures GitHub deviennent alors réels. Sur commit, l’objet est ajouté au CSV avec status `review`, not `accepted` ; compléter les mesures et le verdict final après `verify.py`.

**Important :** le déclencheur doit être installé par le propriétaire du formulaire. Ne partagez pas le formulaire public avant de tester la feuille et le déclencheur.

## D. Sécurité — jeton GitHub minimal, expiration et révocation

Ne créez ce jeton qu’après avoir lu le code. Il autorise un commit sur le dépôt ; il ne doit jamais apparaître dans Git, un formulaire, un e-mail ou une capture d’écran. Les noms de menus GitHub peuvent évoluer.

1. GitHub → avatar en haut à droite → **Settings**.
2. Menu gauche tout en bas → **Developer settings** → **Personal access tokens** → **Fine-grained tokens**.
3. **Generate new token**. Note explicite (ex. `DISCO Apps Script`), expiration **90 days**.
4. **Resource owner** : `dsxastro` ; **Repository access** : **Only select repositories** → sélectionner uniquement `dsxastro.github.io`.
5. **Repository permissions** : **Contents** → **Read and write**. Laisser toutes les autres permissions à **No access**. Ne pas utiliser de jeton classique ni de droits d’administration.
6. Cliquer **Generate token**, copier la valeur une fois. Dans Apps Script → **Paramètres du projet** → **Propriétés du script**, coller la valeur comme `GITHUB_TOKEN`. Ne pas l’ajouter au code.
7. Noter dans son calendrier la date d’expiration (90 jours après émission). Au terme, l’automatisation GitHub échouera jusqu’au remplacement du jeton ; surveiller **Apps Script → Exécutions** et les notifications de GitHub Actions.
8. Révocation : GitHub → avatar → **Settings** → **Developer settings** → **Personal access tokens** → **Fine-grained tokens** → sélectionner le jeton → **Revoke** / **Delete**. Puis Apps Script → propriétés du script → supprimer `GITHUB_TOKEN`. Révoquer immédiatement en cas d’exposition. Un jeton expiré ou révoqué doit être remplacé manuellement.

Le jeton n’est jamais requis en mode TEST. Les quotas Google (notamment limites d’e-mail et durée d’exécution) s’appliquent ; ce projet ne promet aucun fonctionnement sans interruption.

## E. Vérification nocturne GitHub Actions

Le fichier `.github/workflows/nuit.yml` vérifie le catalogue public tous les jours à 02:17 UTC (et manuellement). Il ne modifie pas le catalogue ; le CSV des verdicts est un artefact conservé par l’exécution. Ouvrir le dépôt → **Actions** → **Vérification nocturne DISCO** → choisir une exécution → **Artifacts**. Avec l’en-tête seul, aucun objet n’est analysé.

## F. Import contrôlé d’une publication (facultatif)

1. Repérer sur CDS/VizieR la table exacte et lire sa notice/article. La ligne de commande exige volontairement l’identifiant VizieR et les auteurs/année saisis par l’opérateur.
2. Installer Python puis `pip install astroquery astropy`.
3. Lancer avec identifiant et colonnes réellement consultés, par exemple :
   `python seed.py --catalogue IDENTIFIANT_VIZIER --auteur "Auteurs et al. (année)" --ra-col RAJ2000 --dec-col DEJ2000 --output seed.csv`
4. `seed.csv` marks each entry `review`, avec `literature_discoverer` renseigné. Vérifier la source, les doublons et les coordonnées avant toute fusion. Le script ne déclare aucune mesure de creux, no `accepted` status et ne prétend pas qu’un travail publié est celui du proposant.

## G. Limites connues

Pas d’analyse d’images/PSF/centroïdes/real-bogus : les cutouts pixel par pixel ZTF sont indisponibles dans l’environnement décrit. Les données ZTF saturent vers les étoiles brillantes (environ mag 13,5, valeur de contexte à considérer avec prudence). Gaia/WISE n’ajoutent pas automatiquement une confirmation. Les courbes peuvent être clairsemées ; un épisode ou une périodicité peut donc être manqué. Le script seed nécessite un identifiant VizieR exact et un crédit vérifié. Aucun résultat ni taux de succès n’est garanti.
