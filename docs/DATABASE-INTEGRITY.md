# Database integrity report

Test scope was a disposable synthetic inventory, connectivity master, monitoring workbook and a reconstructed legacy schema. Production CMDB rows were excluded from the release tests and application ZIP.

| Check | Result | Evidence |
|---|---|---|
| SQLite database structure | Passed | PRAGMA integrity_check returned ok for operational and control databases after independent replacements. |
| Referential integrity | Passed | PRAGMA foreign_key_check returned zero rows on both databases. |
| Source files | Passed | Regression tests compare source and archive digests and check original inputs after import. |
| CI identity continuity | Passed | A changed IaaS comment preserved the previous unique CI identifier. |
| Migration | Passed | Migrating a copy preserved counts of CI, edge, proof, origin and alias records. The legacy directory and its archived workbooks remained available after migration. |
| Partial import and stale preview | Passed | Invalid inputs retained the published dataset. A previously confirmed preview could not be applied a second time. |
| Backup and recovery | Passed | Restoring the retained snapshot recovered the previous exception set. Restart retained the current published state. |
| Concurrent requests | Passed | Parallel independent agent sessions read the complete prior or new exception result during confirmation. No partial result set appeared. |

Publication validates SQLite structure and foreign keys before activation. A complete enterprise disaster-recovery drill, actual V1 production count comparison and Windows filesystem locking remain staging acceptance items. Commands and test names appear in ACCEPTANCE.md and automated-results.txt.
