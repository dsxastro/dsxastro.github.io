# Changelog — DSX, Dipping Stars Catalogue

Le catalogue est versionné. Un numéro de record n'est **jamais** réutilisé, une ligne n'est **jamais** supprimée :
une erreur devient `status: withdrawn`, avec sa raison.

## v1.1 — 2026-11-27
- Le nom public devient **DSX** uniquement (DISCO abandonné).
- `source` ajoutée (20 colonnes) : `Public submission`, `Literature`, ou nom du catalogue d'origine.
- **Refus de doublon avant écriture** : une position déjà cataloguée à moins de 10″ est refusée à l'acceptation ; rien n'est ajouté.
- Les **10 critères du filtre sont publiés** sur la page Method (seul le détail par objet reste interne) : « reproductible » devient vérifiable.
- Politique de crédit écrite : un objet trouvé dans VSX crédite **la personne nommée dans VSX**, jamais VSX, jamais DSX ; mention explicite « DSX claims no discovery » sur les Tier 2.
- « Screening score » renommé **internal quality score**.
- Page 404, `robots.txt`, `sitemap.xml`, `README.md`.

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
