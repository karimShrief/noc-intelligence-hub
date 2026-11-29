# Windows deployment

## Existing internal HTTP endpoint

For an already reachable private IP and port, use the `-InternalHttp` installation command in the README. This mode binds to the selected IPv4 address on the host and reuses the current network access. It leaves firewall rules untouched. From an agent PC, open `http://<IP>:8081/health` and then sign in at `http://<IP>:8081/` using the shared viewer credentials. Substitute your existing port if it differs. HTTP traffic, including the viewer login and records returned, is unencrypted. Keep the SQLite directory accessible only to host-side identities.

## Prepare HTTPS

Use an assigned, stable IPv4 address on the Windows host. Obtain a PEM server certificate with this exact IP in the IP Address subject alternative name, its issuer chain and its matching unencrypted PEM private key. Store these in a restricted local directory outside the application checkout. The service reads both files at startup. The team never needs the private key. Install the issuer's public trust chain through your normal managed-device process if the host or workstations do not already trust it.

Run the Install command from the README. A scoped Windows Firewall rule permits the configured port on Domain and Private profiles for LocalSubnet. For routed NOC workstations, pass the approved source CIDRs through `-AgentNetworks`. The network path must permit the selected port. Use `-Port` for an alternative to 443. The application serves TLS directly.

## Existing installation

Finish any active import and take a backup of the private data directory. For the first transition from HTTP, pull the new code with `git pull --ff-only`, then run Install with the host IP, certificate and key. An existing server.json supplies its data directory and session lifetime. The existing scheduled task and firewall rule identifiers are reused, including their legacy 8081 names. The task restarts on the new endpoint and the rule is updated to its new port. Previous sessions require a fresh sign-in. The changes do not move any other application on the host.

For data from a different checkout, stop its Hub process and pass `-PreviousConfig` with its server.json. Keep the old task stopped after cutover. New installations default to `%ProgramData%\NOC-Intelligence-Hub\data`. Supply `-DataDir` to choose another local directory. Keep data and backups accessible only to the operator, system administrators and the service identity. Existing folder permissions are retained when reusing data.

## Verify from a team workstation

```powershell
$ip = Read-Host 'Hub IPv4 address'
Test-NetConnection $ip -Port 443
Invoke-RestMethod "https://$ip/health"
Start-Process "https://$ip/"
```

Use the configured port in both commands and URLs if it differs from 443. Health should return `ok` with normal certificate verification. Sign in with the shared viewer and search a known CI. Confirm that Data Management is absent. After a private workbook publication, check the same record again. The Windows startup task continues serving when the operator signs out.

## Operate the background task

```powershell
.\Network.ps1 Status
.\Network.ps1 Restart
.\Network.ps1 Update
```

Start and Stop are also available. Update fast-forwards a clean main checkout, validates its local config and checks the restarted service. A failed code update attempts to restore the previous commit. If a fresh installation fails its health check, inspect server.log in the data directory, the task status, the IP/port binding and certificate trust on the host. Renew the certificate before expiry and restart the task to load it.

The team service opens the operational SQLite snapshots in read-only mode. The separate control database remains writable for logins, session expiry and audit. Private imports use a host process and publish a validated generation atomically. The optional operator console binds exclusively to 127.0.0.1. Keep that console local and point any reverse proxy only at the team service.
