# NOC Intelligence Hub

NOC staff sign in to an internal Hub site and search one published SQLite inventory. Both accounts have read-only access on the team URL. The host operator privately publishes inventory, connectivity and monitoring workbooks. New searches see each completed publication. Open screens check for updates every 30 seconds.

## Reuse the working internal HTTP address

From an existing checkout on the Windows host, use administrator PowerShell:

```powershell
git pull --ff-only
$ip = Read-Host 'Existing Hub IPv4 address'
.\Network.ps1 Install -InternalHttp -ServerIP $ip -Port 8081
```

Use the port your agents already reach. Share `http://<your-IP>:8081/` and the shared viewer login. This mode reuses existing network access and leaves Windows Firewall rules untouched. HTTP carries passwords, session cookies and lookup results unencrypted. Use a dedicated viewer password on the team URL. Keep the personal operator login on the host-only console. Both team logins have read-only access, including for direct API requests. A browser-only change disappears on refresh. The operational database and original workbooks stay on the host.

## Run the Hub on the same internal IP with HTTPS

On a Windows x64 host, use an elevated Windows PowerShell prompt. Git for Windows is required. Python and the application dependencies are bundled.

```powershell
git clone https://github.com/karimShrief/noc-intelligence-hub.git C:\Apps\noc-intelligence-hub
cd C:\Apps\noc-intelligence-hub
# For an existing checkout, use git pull --ff-only in that folder instead of cloning.

$ip = Read-Host 'IPv4 address assigned to the Hub host'
.\Network.ps1 Install -ServerIP $ip -CertificateFile C:\NOC-TLS\hub-chain.pem -PrivateKeyFile C:\NOC-TLS\hub.key
```

Supply your own PEM certificate chain and its matching service-readable, unencrypted PEM key. Keep the key in a restricted directory outside Git. The certificate needs the exact IP as an **IP Address** subject alternative name. The host and NOC browsers must trust its issuer. The default port is **443**. If occupied, add `-Port 8443` and include `:8443` in the browser address.

For a fresh installation, enter your personal operator credentials and the shared NOC viewer credentials when prompted. The installer binds to the chosen address, configures a scoped firewall rule and starts the background Windows task. Open `https://<your-IP>/` on a NOC PC. SQLite and the source workbooks stay on the host.

## Update inventory

From a restricted host account with write access to the private data directory, preview a workbook, check its changes, then publish its preview ID.

```powershell
.\runtime\python.exe -I -S -B app.py preview-source Inventory "D:\NOC\Inventory.xlsx"
.\runtime\python.exe -I -S -B app.py publish-source <preview-id>
```

Substitute the printed ID for `<preview-id>`. The same commands support `Connectivity` and `Monitoring`. If you prefer the existing workbook mapping and preview screens, start `.\runtime\python.exe -I -S -B app.py operator-console` on the host and open `http://127.0.0.1:8766/` there. Sign in with your personal operator account and close the console when finished. The team site has no administrative API access, including when you use your personal login there.

- [Windows deployment, HTTPS and workstation checks](docs/WINDOWS-DEPLOYMENT.md)
- [Workbook updates, mapping and recovery](docs/ADMINISTRATOR.md)
- [NOC agent workflow](docs/NOC-AGENT.md)
- [Source and reconciliation rules](docs/DATA-RULES.md)

Keep operational workbooks, certificate keys, server configuration, backups and live databases outside version control.
