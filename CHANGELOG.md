# Changelog

## 2026-12-20 — packaging and canonical-authority hardening

- Made GitHub Actions' Python `verify.py` the only authority permitted to write an accepted record to `catalogue.csv`.
- Apps Script fallback no longer writes catalogue rows. Fallback acceptances become `provisional-accept`, carry `provisional:true` in `measured_values`, and remain `awaiting-canonical` for re-claim and verification by Actions.
- Provisional fallback rejections retain `rejected` status and are tagged `provisional:true` for audit; the submitter rejection notification behavior is unchanged.
- Added package installation steps, schema headers, and an explicit borderline divergence disclosure.
- Added a regression test proving a provisional acceptance cannot insert a catalogue row.
- Removed email-address-shaped fixture values and default mailbox literals from files included in the archive; the private project mailbox must be supplied only as an Apps Script Script Property.
- Package B (Apps Script source) is reserved for separate delivery only when explicitly requested; it is not part of Package A.
