# NOC agent guide

Open the approved internal HTTPS URL in Edge or Chrome and sign in with the NOC Agent credentials. No local Python, Node.js, client package or CMDB database is needed.

## Work an alert

1. **Find the affected CI.** Start with the exact hostname, IP, interface or URL in Overview or CI Explorer. If results share a name, compare the CI class, address, entity, owner, lifecycle and worksheet reference. Use the filters for operational comments, monitoring exceptions or historical records.
2. **Check ownership.** On a website, open **Backend nodes and ownership**. Compare each resolved backend separately, including its service owner, technical team where documented, responsible member and source row. The publication's entity and the backend's operating team can differ. Use your escalation matrix to select the incident assignment team.
3. **Read all warnings.** Bold red operational comments preserve the inventory wording. A red decommissioned badge identifies a historical record. A lifecycle conflict requires checking the active and historical evidence. An amber exception refers to the exact documented tool, component, alert type and scope. Check validity, expiry, approval and reason. Validate a Node Down alert independently of any CPU-only exception.
4. **Compare components.** Open Relationship Analyzer and select the source and target independently. Inspect the path, expand each evidence step and select intermediate nodes. Trace physical ports and labels or the direction of logical dependencies. Compare available alternative paths. A shared switch justifies checking the switch and affected interfaces. Establish impact and event timing from your monitoring evidence before attributing root cause.
5. **Document the investigation.** Use **Copy investigation summary** to capture the selected CIs, responsibilities, documented path and evidence. If clipboard access is restricted, the application selects the text for Ctrl+C. Add your own live observations, timestamps and escalation decision to the incident record.

## Other lookups

**Physical Connectivity** searches both ends of each observation, including devices, ports, racks, cable identifiers, verification and label status. Open its worksheet row to inspect original labels, remarks and audit date. A Label ID may already exist in the sheet while the physical label is still pending.

**Topology** starts from a CI search. Expand or collapse a branch, set a new root, choose a depth or zoom the graph. The detail panel shows selected-node warnings, ownership, evidence and related interfaces. Scroll to pan a larger graph.

**Monitoring Exceptions** shows original source terminology, scope, component and validity. An expired entry provides historical context. An unmatched entry remains unassigned until validated. The tool does not change or suppress monitoring alerts.

**Data Quality** lists unresolved and reviewed issues with source evidence. Send the relevant sheet, row and CI identifiers to the data owner when information is missing or contradictory. Sign out on a shared workstation.
