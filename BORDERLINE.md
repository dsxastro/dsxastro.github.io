# JS fallback vs Python canonical verifier: divergence disclosure

## Authority and safety

The Apps Script JavaScript fallback is not scientifically authoritative. It cannot write to `catalogue.csv`. Its acceptance is published only as `provisional-accept`, tagged `provisional:true` in `measured_values`, and held in the private queue as `awaiting-canonical`. GitHub Actions must reclaim and recompute every such row using `verify.py`. Provisional rejections remain `rejected` for the submitter but are likewise tagged provisional for audit. Only the canonical Python result can add an accepted candidate to the public catalogue.

## Concrete divergence risks

The two implementations are independent implementations and have not been demonstrated numerically equivalent. They can diverge, especially near decision boundaries, because of:

1. **Periodicity and false-alarm probability:** Python uses a bounded, unweighted Lomb–Scargle-like frequency scan and an approximate analytic FAP; the Apps Script port uses its own numerical scan/statistics. Grid spacing, floating-point rounding, sample selection, frequency bounds, and FAP approximation may change a result near the configured FAP threshold.
2. **Sampling and data parsing:** URLFetch/IRSA response parsing in Apps Script and Python's CSV parsing can handle missing, malformed, flagged, or non-finite measurements differently.
3. **Robust baseline and clipping:** median/MAD calculations, iteration stopping, and floating-point behavior can differ around the sigma-clipping cutoff or the minimum-data count.
4. **Event grouping:** gap boundaries, strict-versus-inclusive comparisons, event endpoints, point counts, and duration exactly at the one-day threshold can differ.
5. **Cross-band matching / achromaticity:** event-window overlap, paired observations, median amplitude estimates, and a difference close to the 0.10-mag limit can differ.
6. **Repeated-event counting:** a light curve near the minimum event count, or with fragmented events, may be grouped differently between the ports.
7. **Insufficient-data and criterion combination semantics:** one implementation may have enough measurements to evaluate a criterion where the other returns not-evaluable; the overall `review`/`rejected` state may consequently differ.

## Divergence measurement performed

No side-by-side differential test suite comparing the JavaScript fallback with Python `verify.py` was run. No numerical divergence rate, boundary error, or equivalence claim is available. The prior live ZTF spot check exercised only the Python canonical verifier on one object; it did not measure JS-vs-Python divergence. The lease and email simulations test operational control flow, not scientific equivalence.

The structural no-catalogue-write rule is the safeguard: fallback output is provisional only, and Actions re-verifies it before any catalogue insertion.
