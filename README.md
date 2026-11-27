# NOC Intelligence Hub

A centrally hosted operational CMDB for NOC agents. The Windows x64 host runs the Python application and SQLite databases. Agents sign in using their browser. The operator controls inventory, connectivity and monitoring exception imports. Website backend ownership, investigation paths and workbook-row evidence are available to both account roles.

## Install on an internal Windows server

In an elevated Windows PowerShell window, clone this repository to a restricted local directory and open it. Git for Windows is required on the staging server. The repository includes the server runtime and its application dependencies.

```powershell
git clone https://github.com/karimShrief/noc-intelligence-hub.git C:\Apps\noc-intelligence-hub
cd C:\Apps\noc-intelligence-hub

# Set this to the LAN IP assigned to the staging machine.
$ServerIP = Read-Host 'Staging IPv4 address'

# Existing V2 installation: stop its old CMDB process, then reuse its exact data directory.
.\Network.ps1 Install -ServerIP $ServerIP -PreviousConfig 'C:\Previous-CMDB\server.json'

# For a fresh database use this instead:
# .\Network.ps1 Install -ServerIP $ServerIP
```

Replace the previous configuration path with your actual file. Stop only the previous instance of this CMDB when switching. The installer uses TCP **8081**. The application already listening on **8080** can continue running.

The installer creates a machine-local server.json, binds to 0.0.0.0, configures a scoped inbound Windows Firewall rule and registers a startup task running as Local Service. Existing accounts, hashes, sessions and imported data are loaded from the chosen V2 data directory. New databases prompt for two account credentials. Store the previous installation and its data until migration is verified. For V1 migrations, install into an empty V2 directory, then use the existing migrate-v1 CLI documented in the administration guide.

```powershell
.\Network.ps1 Status
.\Network.ps1 Start
.\Network.ps1 Restart
.\Network.ps1 Update
```

Agents open **http://SERVER_IP:8081/**. Both login and data requests must use that exact origin. Direct HTTP sends credentials, session cookies and CMDB content without transport encryption. Use only on an approved, protected internal network. Preserve the HTTPS proxy deployment option for environments requiring TLS.

## Contents

- [Deployment, network validation and update guide](docs/WINDOWS-DEPLOYMENT.md)
- [Administrator guide](docs/ADMINISTRATOR.md) and [agent guide](docs/NOC-AGENT.md)
- [CMDB source and reconciliation rules](docs/DATA-RULES.md)
- [LAN test results](docs/LAN-TESTS.txt) and [original V2 acceptance evidence](docs/ACCEPTANCE.md)

The public Git history contains application code, dependencies, documentation and synthetic tests. Staging configuration, operational workbooks, databases, audit records and backups belong on the host. Git updates run independently of source-data refreshes.
