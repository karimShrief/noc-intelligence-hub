# Technical changes and data rules

## Architecture

V2 extends the V1.3 administrator source. It retains the Excel reader, per-sheet identity builder, alias and evidence tables, cable key interpretation, backend range resolution and the existing browser exploration views. V2 adds Uvicorn ASGI hosting, authentication, authorization, server-managed state and a new bounded relationship analysis. All assets and runtime dependencies are served locally. Agent requests use query-only SQLite connections. Search parameters are bound values. The UI creates text nodes for imported content.

The server uses one process with bounded concurrent requests and a thread pool for blocking SQLite and Excel work. A writer lock serializes mutations to published data. Each candidate is built separately, checked for integrity and exposed through a single transaction updating the active pointer in **control.sqlite** (WAL mode). Existing readers can finish on the prior immutable snapshot. Subsequent reads use the new snapshot. Cross-snapshot row drill-downs request a refresh. Open visible tabs check for new central data and expired sessions approximately every 30 seconds.

| Source file | Purpose |
|---|---|
| cmdb/schema.sql | Existing book, sheet, record, CI, alias, origin, edge, proof, cable, legend, issue, lookup and metadata tables |
| cmdb/operations.sql + enrich.py | Additive schema and data migration for comments, responsibilities, lifecycle, cable labels, exceptions and evidence |
| cmdb/control.sql + security.py | Accounts, roles, salted hashes, server-side sessions, throttling, import history, review decisions, application settings and audit |
| cmdb/repository.py | Private previews, independent inputs, stable identity reconciliation, integrity checks, publication, backup, recovery and V1 copy migration |
| cmdb/model.py + physical.py | Workbook-specific operational identity and connectivity decisions |
| cmdb/monitoring.py | Header inspection, explicit multi-sheet mapping, exception reconciliation and date handling |
| cmdb/queries.py + analyzer.py | Paginated searches, source drill-downs, ownership, graph evidence and classified paths |
| cmdb/platform.py + app.py | HTTP routes, role checks, CSRF, upload limits, response headers, configuration, health and CLI |

Passwords use scrypt with independent 24-byte random salts (N=32768, r=8, p=1). A server-side session stores a SHA-256 digest of a random bearer token, its account ID, independent CSRF secret and absolute expiry. The default lifetime is eight hours. The cookie is HttpOnly and SameSite=Strict, with Secure enabled for HTTPS origins. Every mutation checks the origin and a same-origin request header. Authenticated mutations also require the session CSRF secret. Login throttling persists per username and client network peer over a ten-minute window. An internal proxy can make many devices appear as a single peer. The app ignores forwarded IP headers. The web API exposes neither source archives nor backup files.

## Inspected workbook structure

Header positions below describe the supplied workbook structures. Anchor detection allows a required table's header row or columns to move. Original cells, worksheet, Excel row, formulas and available cached results are retained for inventory and connectivity. Rack sheets are diagrams with merged cells. The monitoring mapper retains selected-sheet evidence, cell types and available cached values, plus the uploaded workbook.

| Inventory worksheet | Header row | Inventory worksheet | Header row |
|---|---:|---|---:|
| SDD (Shared-Internal) | 6 | Infrastructure Service | 6 |
| Azure-AVS Hosted | 5 | Production URLs | 5 |
| ESXI Hosts | 6 | Storage | 6 |
| IDRAC-MGT | 6 | SMB, NFS, S3 | 1 |
| Decommissioned | 4 | SDWAN Hardware | 7 |
| HB Network & UIDs | 4 | Sharjah Contact Centre | 4 |
| NVR Machines | 7 | | |

The connectivity workbook contains Master (header row 1), Key (header row 3), MMDC-1-Rack Layout, MMDC2-Rack Layout and MMDC-3-Rack Layout. The exact inventory and connectivity header lists are included in cmdb/expected_headers.json. Structural preflight bounds ZIP and XML expansion, cells, coordinates and merged ranges. The two supplied workbooks contain opaque printer settings, which the preflight allows. Macro and embedded object content is rejected.

## Operational comments, identity and ownership

Only **Comments** in **SDD (Shared-Internal)** and **Infrastructure Service** contribute operational comments for inventory CIs. Whitespace, line breaks and original text are preserved. Empty values and the placeholders dash, double dash, N/A, NA, None and Nil are ignored after normalization. Each assertion retains its source row. When worksheet, hostname, VM identifier, IP and other technical assertions match exactly, records can share corroborating comment and responsibility evidence. Separate CI identities and differing comments remain visible.

The existing active and historical inventory classes remain separate. A lifecycle conflict requires a unique candidate on each side for the same VM/host identity string and the same exact IP. It produces a review entry. A name alone, a reused IP alone, or an ambiguous match cannot prove identity. Month / Year remains the source decommissioning date granularity. Within a refresh, the builder preserves deterministic IDs and can restore a previous ID for a unique same-sheet, same-class, same-name match corroborated by a primary IP or serial. If identifiers change or collide, review the new and removed IDs in preview.

The app distinguishes Service Owner, a documented responsible technical team, Responsible Member, the actual misspelled **Responsibe Members** header, SPOC, entity codes, associated services and explicit escalation contacts. A missing team remains **Not Documented**, including where a service owner is present. Multiple values remain visible alongside evidence. Website pages expose every resolved backend and its full inventory attributes. Backend responsibilities and warnings are attributed to the named node. Unique physical inventory identity links can also supply attributed hardware responsibilities.

## Cable labels

The label field is derived separately from the physical verification decision. The original Label ID, remarks, audit fields, colour and key meaning remain evidence.

| Priority | Evidence | Display |
|---|---|---|
| 1 | Verified spare/unused observation with no contrary physical label flags | Not Applicable |
| 2 | Spare observation with contrary flags, key-defined label conflict, mixed endpoint fills, No with a wrong-label colour or Yes with Pending | LABEL STATUS REQUIRES VERIFICATION |
| 3 | Key says the label exists but is wrong/outdated, or the exact documented remark identifies an old device label requiring relabelling | Incorrect or Outdated Label |
| 4 | Label Existed = No **and** Label Applied = Pending | MISSING LABEL |
| 5 | Label Existed = Yes or Label Applied = Yes | Label Present |
| 6 | Remaining incomplete or uncertain evidence | LABEL STATUS REQUIRES VERIFICATION |

For a spare row, step 1 applies only when both physical label flags are clear. The key explicitly describes the No/Pending combination. A preassigned Label ID can coexist with a missing physical label. A blank Label ID alone provides insufficient evidence. A contradictory audit observation remains visible even where its cable edge is withheld. An absent, unrecognized or ambiguous endpoint colour cannot establish a verified physical edge.

## Monitoring exceptions

The third workbook was unavailable. The first real mapping and the interpretation of any source-specific colours or terminology belong to the administrator and the relevant monitoring data owner. No real monitoring exceptions are included.

Mappings identify existing headers for names, IPs, URLs, identifiers, interface/component, tool, category, scope, reason, team, requester, approval, dates and remarks. Matching considers exact normalized names and selected identifying aliases, intersects multiple supplied identifiers, rejects shared virtual addresses, and withholds ambiguous or unmatched assignments. A uniquely documented port on a matched cable device can receive the interface exception. Otherwise its documented interface text stays scoped on the matched record. Unmatched exceptions cannot create active infrastructure CIs.

Identical mapped assertions coalesce and retain all contributing rows. Complete source replacement removes obsolete assertions from the active snapshot and repeats matching against updated inventory and cabling. Exact recognized terms support normalized classes. Explicitly conflicting full-CI and component-specific assertions require review. An unrecognized category preserves its wording. Free-text reasons never broaden exception scope. Dates use Excel dates or ISO-formatted text and UAE calendar dates. Unknown or unreadable expiry needs validation. Expired and future assertions remain identified as such.

## Investigation paths

The analyzer uses reverse distance bounds and cycle-protected path enumeration, ranks up to 18 candidate paths and returns up to four alternatives including the main result. Each request limits depth to 12, with at most 6,000 traversal expansions and a bounded pending queue. Physical scope keeps physical and identity edges. Operational scope limits traversal through broad labels and management endpoints. The agent can explicitly explore general associations.

Classes distinguish corroborated identity, direct cable, directed logical dependency, indirect operational chain, shared infrastructure, general association, unverified observations and absence of a qualifying path. Host-to-interface steps and qualified inventory identity can describe the two endpoints of one physical cable. Two cable hops can describe common intervening infrastructure. Shared downstream logical targets can appear as shared infrastructure. Support-team or entity membership cannot create a technical edge. Access grants, generic service labels and management-only associations are interpreted conservatively. Every result includes manual validation guidance. A documented path cannot establish root cause, and a bounded search can miss additional paths.

Topology expands six adjacent records at a time, up to 60 displayed components. The path and topology inspectors retain access to individual source records, observed cable orientation and row evidence. The UI caps the CI panel's sample of label warnings at five. Open Cable records for the full paged list.
