# GAIA D'ABORD — pas-à-pas

**Ce qui change :** la mesure commence par Gaia. Gaia va vite, couvre tout le ciel, voit les étoiles brillantes, et ne demande **aucune clé**. ZTF passe ensuite et reste le seul à pouvoir attribuer 7/10.

```
candidat
   │
   ├─ 1. GAIA  (tout le ciel, G 3→16, sans token) ── 6 critères, note /6
   │      └─ si Gaia est en panne : on continue quand même (jamais bloquant)
   │
   ├─ 2. ZTF   (10 critères) ── seule source du score 7/10 + veto
   │
   └─ 3. UN BADGE :
         verified    ZTF et Gaia d'accord            → publication normale
         measured    ZTF mesuré, sous le seuil        → catalogué, non surfacé
         gaia-only   ZTF indisponible, Gaia confirme  → REVUE HUMAINE (jamais un rejet)
         contested   ZTF et Gaia se contredisent      → décision humaine
         unmeasured  rien de mesurable                → catalogué, score vide
```

**Un objet n'est jamais rejeté parce qu'un télescope ne le voit pas.**

---

## Les fichiers et leur destination

| Fichier | Où | Obligatoire ? |
|---|---|---|
| **`gaia_stage.py`** | **GitHub** (racine du dépôt) — **nouveau fichier** | **OUI** |
| **`batch_verify.py`** | **GitHub** (racine) — **remplace** l'ancien | **OUI** |
| **`Code.gs`** | **Apps Script** (éditeur) — remplace tout | **demain** |
| `CHANGELOG.md` | GitHub | non |
| `ETAPE-PAR-ETAPE-GAIA.md` | ton disque, pour toi | non |
| `dsx_gaia_sweep.py` | ton disque (collab 3) | non |

⚠️ `gaia_stage.py` **doit** être à la racine, à côté de `batch_verify.py`. Sinon l'Action s'arrête sur `import gaia_stage`.

---

## ÉTAPE 1 — GitHub (5 minutes, aucun risque)

1. GitHub → ton dépôt → **Add file** → **Create new file**
2. Nom : **`gaia_stage.py`** → colle le contenu → **Commit changes**
3. Clique sur **`batch_verify.py`** → crayon ✏️ → **Ctrl+A** → **Ctrl+V** avec la nouvelle version → **Commit changes**
4. *(optionnel)* **`CHANGELOG.md`** → pareil

**Rien ne se déclenche tout seul.** Le workflow tourne par cron, mais il ne publie jamais un record : seule la console publie.

---

## ÉTAPE 2 — vérifier (2 minutes, recommandé)

1. Onglet **Actions** → *DISCO Stage 1 verify* → **Run workflow**
2. `max_objects` = `2` · `workers` = `2` → **Run workflow**
3. Ouvre le log, cherche `Gaia` : tu dois voir les champs `gaia_status`, `gaia_score`, `badge`
4. Si `gaia_status` = `unavailable` → c'est normal par moments, Gaia sature ses files. Le candidat **n'est pas perdu** : il continue vers ZTF.

**Reproduire mes tests sur ta machine (facultatif) :**

```bash
python3 -c "import gaia_stage; print(gaia_stage.measure(305.8459,40.7366))"
```
→ doit afficher un dictionnaire avec `gaia_status`, `gaia_source_id`, `gaia_score`.

---

## ÉTAPE 3 — Apps Script (demain, quand tu veux)

1. `Code.gs` → **Ctrl+A** → **Ctrl+C**
2. Éditeur Apps Script → **Ctrl+A** → **Supprimer** → **Ctrl+V** → **Ctrl+S**
3. Vérifie : **ligne 1** = `// DSX v2.1 · GAIA D'ABORD, ZTF ENSUITE` · dernière ligne = **2574**
4. **Déployer** → **Gérer les déploiements** → ✏️ sur `AKfycbxLkk…` → **Nouvelle version** → **Déployer**

Ce que tu verras en plus sur chaque carte candidat : un **badge** et une ligne **Gaia** (`ΔG 0,82 mag · gris 0,04 · 44 pts · 7/7`).

---

## Réglages (variables d'environnement, facultatives)

| Variable | Défaut | Effet |
|---|---|---|
| `GAIA_ENABLED` | `1` | `0` = étage Gaia désactivé, comportement d'avant |
| `GAIA_MAX_QUERIES` | `200` | plafond d'appels Gaia par run (protège la durée de l'Action) |
| `GAIA_CACHE_PATH` | `gaia_cache.json` | cache disque : un objet déjà mesuré n'est pas requêté |

À mettre dans **Settings → Secrets and variables → Actions → Variables**, seulement si tu veux changer.

---

## Retour arrière (30 secondes)

`batch_verify.py.bak` = l'ancienne version exacte. Tu la remets sur GitHub, tu commits, c'est fini. `Code.gs` : pas besoin, l'étage Gaia s'affiche seulement si les champs existent.

---

## Les limites, dites franchement

| | Gaia | ZTF |
|---|---|---|
| Critères notés | **6 / 10** | **10 / 10** |
| Durée d'un dip | ❌ impossible | ✅ |
| Nombre d'événements | ❌ impossible | ✅ |
| Test de périodicité (FAP) | ❌ impossible | ✅ |
| Ciel | **100 %** | 76 % |
| Magnitudes | **8 → 16** | 13,5 → 20,6 |
| Cadence | 30–60 j | 3 j |

**Pourquoi Gaia ne peut pas tout noter :** `gaiadr3.vari_summary` ne donne que le **min et le max** par bande. Les époques individuelles ne sont pas publiées dans le TAP DR3 (vérifié : il n'existe que `vari_epoch_radial_velocity`). Donc Gaia sait qu'un dip existe et qu'il est gris — pas quand il dure.

**Conséquence à assumer :** un objet `gaia-only` n'a **pas** de score /10. Sa fiche affiche « Gaia, 6 critères sur 6, ZTF indisponible ». Ce n'est pas un record validé DSX, et le badge le dit.

---

## Tests passés avant livraison

| Suite | Résultat |
|---|---|
| Cascade Gaia/ZTF (`batch_verify.verify_item`) — 5 scénarios | **11 / 11** |
| Console Apps Script (`Code.gs`) | **73 / 73** |
| `node --check Code.gs` | OK |
| `ast.parse` sur `gaia_stage.py`, `batch_verify.py` | OK |
| Appel Gaia réel sur NGC 6910 (`305.8459, 40.7366`) | `source_id 2067567367623313920`, G = 14,54 |
