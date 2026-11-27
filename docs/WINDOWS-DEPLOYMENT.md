# Central Windows deployment on TCP 8081

## First install

Use an approved Windows x64 server with Windows PowerShell 5.1 or later and Git. Clone the code to a local folder writable only by trusted deployment administrators. Use the elevated installation command in the README. The startup task uses the built-in Local Service identity, receives read/execute permissions on the application and modify access on its private data directory. New data directories grant access to SYSTEM, Administrators and Local Service. When reusing existing data, review existing ACLs. Use a dedicated service identity under your Windows team's controls where isolation from other Local Service processes is required.

For an existing V2 deployment, back up its database, stop the old CMDB task or foreground process, and pass the old server.json via -PreviousConfig. That option resolves relative data paths against the old file. Existing account names and passwords continue to work. Keep the old scheduled task stopped and disable its startup trigger after the cutover so that reboot cannot start two writers. The separate site on 8080 has its own lifecycle.

On a fresh installation the default data directory is under %ProgramData%\NOC-Intelligence-Hub\data. Override with -DataDir for a dedicated local volume. To import a V1 administrator dataset into a new V2 instance, run the following from the clone after account initialization and before publishing any new source:

```powershell
.\Network.ps1 Stop
.\runtime\python.exe -I -S -B app.py migrate-v1 "D:\Previous-Admin\data"
.\Network.ps1 Start
```

## Agent connectivity

The browser URL uses the server's actual private IPv4 address and port 8081. The wildcard is the listening interface, not a browser address. The firewall rule applies only to the server's chosen interface address and the application executable, on Domain and Private profiles. The default source scope is LocalSubnet. For routed NOC VLANs or a VPN, install or rerun Install with -AgentNetworks and the actual approved IP or CIDR ranges. An upstream firewall or VLAN ACL may also require a rule from those networks to the staging IP on TCP 8081. Do not publish a public NAT or Internet-facing rule.

From a workstation on the approved network, substitute the server value below:

```powershell
$ServerIP = Read-Host 'Staging IPv4 address'
Test-NetConnection $ServerIP -Port 8081
Invoke-RestMethod "http://${ServerIP}:8081/health"
Start-Process "http://${ServerIP}:8081/"
```

The TCP result should show TcpTestSucceeded=True. Health should return status=ok. Sign in as the shared agent, search a known CI and verify that Data Management is hidden. After a controlled restart, look up the same CI and its source record. Repeat from the workstation after disconnecting the administrator's RDP session. The task starts at boot; a staging reboot test verifies your local Windows task policy.

## Routine commands and updates

```powershell
.\Network.ps1 Status
.\Network.ps1 Stop
.\Network.ps1 Start
.\Network.ps1 Restart
.\Network.ps1 Update
```

Run mutations from elevated PowerShell. Finish active imports before maintenance. Update requires a clean tracked worktree on main and a fast-forward from origin/main. It fetches before stopping the task, leaves the central data directory and ignored configuration in place, validates the new config, then checks the restarted server. A failed code update attempts to restore the previous commit and restart it. Future releases that change the data schema must include their own data upgrade and recovery instructions. Back up through the admin interface and maintain an approved off-host backup.

The server log and SQLite state are in the configured data_dir. The Control database stores accounts and audit history. The generations directory holds operational snapshots. Use the original admin/agent guides for imports, reconciliation and account recovery.

## Transport and access controls

HTTP is enabled only when the local server config opts in with internal_http=true and an explicit private IPv4 origin. The listener retains exact Host and Origin checks, session authentication, CSRF checks and role authorization. HTTP lacks encryption. A network observer with access to the traffic could obtain a password or session cookie. TLS deployments can keep a separate private or loopback backend, disable internal_http and configure the exact HTTPS origin at an approved reverse proxy. This LAN installer manages the direct HTTP mode.
