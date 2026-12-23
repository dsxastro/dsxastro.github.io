# Changelog — DISCO / Dipping Stars Catalogue (DSX)

Le catalogue est versionné. Un numéro de record n'est **jamais** réutilisé, une ligne n'est **jamais** supprimée :
une erreur devient `status: withdrawn`, avec sa raison.

## v1.0 — 2026-11-27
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
