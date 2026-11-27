# Acceptance report • 26 November 2026

**39 automated tests passed.** These include 23 retained V1 inventory, mapping and graph regression tests and 16 V2 end-to-end, security, database and compatibility test methods. Grouped test methods contain multiple assertions. The separately executed browser workflow used Linux Qt WebEngine 5.15.2 (Chromium 83). The generated scale fixture contained 10,022 CI records. In the clean-extraction run, 20 HTTP searches had a median of 11.6 ms and a maximum of 38.6 ms. The automated suite, browser workflow and scale test ran from an extracted ZIP. See the raw logs in this directory.

The acceptance IDs below correspond to the numbered requirements. A Passed result applies to the stated fixture and environment. Windows, remote client, real third-source mapping and organizational security approval have separate acceptance contexts.

| IDs | Criterion | Result | Execution evidence / boundary |
|---|---|---|---|
| 1–2 | Server startup and configurable binding | Passed | Started production entry point in isolated Python processes. Tested a second explicit IP (127.0.0.2), port and internal Host header. |
| 3 | Authorized remote workstation | Requires staging server validation | No route to the enterprise staging network from this test environment. |
| 4–6 | Concurrent sessions, browser-only clients, restart | Passed | Separate authenticated HTTP clients read during cutover. A browser loaded the complete application from the server. Server restart preserved published records. |
| 7 | Persistent Windows deployment | Requires staging server validation | Startup, shutdown and scheduled task scripts are supplied. Validate after RDP disconnect and controlled reboot. |
| 8–12 | Both logins, invalid credentials, management visibility | Passed | HTTP login/role checks and actual browser navigation under both accounts. |
| 13–17 | Direct route/API restrictions, mutation controls, logout and expiry | Passed | Agent forbidden from administrative operations. Unsupported delete rejected. Revoked and expired sessions rejected. |
| 18–20 | Universal search, hostname/IP and aliases | Passed | Exact and partial synthetic queries across inventory, VM aliases, addresses, entities, services, hardware and backend links. |
| 21–24 | Contextual searches, complete dataset, filters, pagination, disambiguation | Passed | Browser exercised operational module searches and independent pickers. Server tests combined filters, offsets and similar/shared-address CIs. Scale test found records at the end of generated inventory. |
| 25–32 | Comments and source scope | Passed | Both inventory sheets tested. Publication comments excluded. Original whitespace, multiple source assertions, search, CI details, graph output and bold safe DOM rendering checked. |
| 33–36 | Decommissioning, historical lookup and conflict handling | Passed | Retired CIs remain searchable with separate IDs and lifecycle metadata. Paired records with matching name and IP are flagged. Hostname-only overlap stays separate. UI uses descriptive red lifecycle badges. |
| 37–44 | Label presence, missing, unknown, spare, outdated, contradiction, search and paths | Passed | Synthetic fixture preserves a populated Label ID under No/Pending and emits a missing-label warning. Source key, original ID and path evidence retained. |
| 45–51 | Independent monitoring upload, validated matches, multiple scoped assertions and unmatched/ambiguous records | Passed | Actual browser header mapping and HTTP tests using a **synthetic** ignore workbook. Exact device and scoped port associations, full and specific cases, duplicate assertions and shared-IP ambiguity checked. |
| 52–59 | Exception visibility, filtering, replacement, expiry and evidence | Passed | CI search, details, analyzer response, topology panel and dedicated exception page exercised. Replacement removed obsolete assertions and retained source rows for repeated assertions. |
| 60–67 | Analyzer classification | Passed | Same identity, cable, website backend, indirect chain, shared infrastructure, general service association, withheld observation and no documented path exercised. |
| 68–70 | Path evidence, visualization and alternatives | Passed | Proof records and physical labels returned. Browser selected a path endpoint and zoomed a path. Independent backend routes to the same cluster returned distinct alternatives. |
| 71 | Copy Investigation Summary | Requires staging server validation | Summary generation and the selected-text fallback passed. The embedded browser denied native clipboard access. Confirm automatic copy and paste in managed Edge/Chrome. |
| 72 | Operational signals in investigations | Passed | Endpoint comment, monitoring-exception and label data tested in analyzer output. Node presentation uses the shared lifecycle/warning component. |
| 73–76 | Three independent refreshes and duplicate prevention | Passed | Fresh, single-source and repeated uploads tested. Unchanged sources were retained. Monitoring associations were recomputed on inventory refresh. |
| 77–82 | Preview, failed import, backup/recovery, concurrent reads, audit and original evidence | Passed | Confirm requires a valid current preview. Corrupt inputs preserved the previous database. Private database backups restored prior records, audit history and source evidence were checked. |
| 83–90 | Existing inventory, aliases, website backends, cabling, proofs, quality, topology and themes | Passed | V1 regressions, additive copy migration, and browser expansion/collapse, source drawer and light/dark persistence. |
| 91–92 | Database and foreign-key integrity | Passed | SQLite integrity_check returned ok. foreign_key_check returned zero rows. Both control and operational databases were examined. |

**Not executed** for production infrastructure contents, deployment on the actual Windows staging host, managed Edge/Chrome, the organization's proxy/certificate/firewall configuration, a real Monitoring Ignore List import, an off-host disaster-recovery exercise, independent penetration testing or a formal compliance audit. No evaluated automated test remained failed in the delivery run.

### Reproduce on a disposable test host

```powershell
# From the extracted package on Windows
.\runtime\python.exe -I -B -m unittest discover -s tests -v
.\runtime\python.exe -I -B tests\scale_check.py
```

Standard Python 3.12+ on Linux can run the same cases with `python -m unittest discover -s tests -v`. The scale test generates fictional Excel records and deletes temporary files on completion. Browser test tooling is optional and is independent of server and client installation. Use `tests/browser_cdp.py --port PORT` with an isolated local Chromium test page and Python websockets, or use the Playwright staging script `tests/browser_check.py` with `NOC_CHROMIUM` set to an approved test-browser binary.
