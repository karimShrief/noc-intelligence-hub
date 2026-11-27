# Administrator guide

## Private host access

On the Hub host, start `.\runtime\python.exe -I -S -B app.py operator-console`, open `http://127.0.0.1:8766/` on that machine and sign in with the personal administrator account. The Data Management instructions below apply to this loopback console. Close it with Ctrl+C when finished. Team HTTPS sessions cannot be used as console sessions.

For command-line publication, run these commands under the restricted Windows operator account. They use the host's private data directory permissions. First run `preview-source Inventory <workbook>` or `preview-source Connectivity <workbook>` with the bundled Python and app.py as in the README. Review the row and CI changes, then run `publish-source <preview-id>`. A failed preview retains the active generation. If a newer generation was published before confirmation, preview again.

For Monitoring, the private console provides an interactive mapping editor. For a scripted import use `inspect-source <workbook>` to list sheet headers and supported fields, then `preview-source Monitoring <workbook> --mapping <file.json>`. The JSON is a list, for example `[{"sheet":"Operations","header":2,"fields":{"hostname":"Observed name","reason":"Operator note"}}]`. Substitute the exact sheet name, header row number and column names. The saved mapping is reused on subsequent imports when --mapping is omitted.

## Publish one source

In **Data Management**, select the source card and its updated workbook. **Preview** validates the workbook and builds a candidate from this file and the other retained authoritative sources. Agents can continue searching while it builds. Compare added, changed and removed worksheet rows, CI identifiers, exception assertions and validation issue categories. Expand the change sample to see affected sheet names and row numbers. Row movements can appear as changes. Review the outcome with the data owner if a large part of the inventory disappears unexpectedly.

**Confirm import** makes the validated snapshot visible to every agent. A second administrator session cannot confirm an outdated preview after another publication or recovery. Start a fresh preview in that case. Dismissing a preview leaves current data available. Source history records the source, time, status and actor. Timestamps displayed by the UI use UAE time.

## Map the Monitoring Ignore List

Select the actual workbook and click **Inspect worksheet headers**. Expand each relevant tab, select **Use this sheet**, choose the header row and map only documented source columns. A monitoring worksheet needs an identity column and at least one exception detail. Leave absent fields unmapped. A documented technical owner, requester and approver have different meanings. Check these assignments with the workbook owner.

The inspector displays the first 30 rows of each tab. The saved mapping is reused for later replacements. Reinspect if headers or business meanings change. Explicitly select all relevant tabs for a replacement mapping. Unselected tabs do not contribute exceptions. The original workbook remains archived. Validate representative examples of full, alert-specific, interface-specific and ambiguous records against their source rows before relying on the data.

The preview lists exception additions, changes and removals. Changed assertions are paired conservatively when worksheet, documented identity, category, scope, tool, interface and component give one unique match on each side. A change to those identifiers can appear as a removal and an addition. Removed assertions disappear from the published exception list after confirmation. Old snapshots and the audit history support investigation of prior imports.

## Review and correction

Open **Data Quality** from Data Management. Search a CI, workbook, sheet, issue type or detail, inspect the original source row, and choose **Review** to record findings. Agents can see reviewed/open state and the note. A note records a validation decision. Correct the authoritative workbook and preview it to change ownership, CI identity, scope, lifecycle or cabling. Unmatched and ambiguous exceptions remain visible. The UI does not allow an administrator to force a speculative graph edge.

An unchanged row and unchanged issue can retain its review across publication. A changed, moved or resolved issue is evaluated against its new evidence. Previous decisions remain in the admin audit history.

## Backup and recovery

- **Back up current database** creates a server-side SQLite backup and an independent copy of the associated sources and mapping. Publishing an update automatically backs up the previous active database before the publication transaction commits.
- Select **Recover** beside a retained backup, check its timestamp and confirm. Recovery publishes a copy and keeps the previous active snapshot as a rollback point. Rolling back data preserves current account settings and audit history.
- If a damaged active database prevents the UI from opening, stop the server. From the restricted Windows console, run `.\runtime\python.exe -I -S -B app.py recover` to list backup IDs. Add the selected ID to the command and type `RECOVER` to publish the backup. Restart and verify the counts.
- Five prior rollback points and three recent preview candidates are retained. The current dataset is separate. Keep an independent approved enterprise backup of the entire private data directory, including **control.sqlite**, its associated SQLite files, sources and backups. For a simple filesystem copy, stop the application first. Restrict backup access and test a full-directory restore on an isolated host. A backup on the same disk cannot protect against loss of that disk.

## Accounts and audit

Update either initial account in **Account settings** using the current administrator password. Changing credentials revokes all sessions for the affected account. Forgotten credentials can be reset from the restricted server console with `.\runtime\python.exe -I -S -B app.py reset-account admin` or `reset-account agent`. This deliberately gives Windows administrators recovery authority. Folder ACLs therefore matter.

The shared agent account identifies the team. It cannot reliably identify which individual read a record or copied an investigation note. Administrative actions are recorded centrally. The database schema associates each session with an account ID and an application role, allowing future individually named agent accounts.
