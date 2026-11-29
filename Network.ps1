#Requires -Version 5.1
[CmdletBinding()]
param(
    [Parameter(Mandatory,Position=0)]
    [ValidateSet('Install','Start','Restart','Stop','Update','Status')][string]$Action,
    [ipaddress]$ServerIP,
    [string[]]$AgentNetworks = @('LocalSubnet'),
    [string]$DataDir,
    [ValidateRange(1,65535)][int]$Port = 443,
    [switch]$InternalHttp,
    [string]$CertificateFile,
    [string]$PrivateKeyFile,
    [string]$PreviousConfig
)
$ErrorActionPreference = 'Stop'
$taskName = 'NOC Intelligence Hub - CMDB 8081'
$ruleName = 'NOC-Hub-CMDB-8081'
$root = $PSScriptRoot
$python = Join-Path $root 'runtime\python.exe'
$app = Join-Path $root 'app.py'
$config = Join-Path $root 'server.json'
$taskArgs = '-I -S -B -u "' + $app + '" --config "' + $config + '" serve'
Set-Location -LiteralPath $root

function Run-Git([string[]]$GitArgs) {
    $answer = & git -C $root @GitArgs
    if ($LASTEXITCODE -ne 0) { throw "Git failed: $($GitArgs -join ' ')" }
    return $answer
}
function Read-Settings {
    if (!(Test-Path -LiteralPath $config)) { throw 'Run Network.ps1 Install first.' }
    Get-Content -Raw -LiteralPath $config | ConvertFrom-Json
}
function Assert-Task {
    $t = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
    if (!$t) { throw 'The staging task has not been installed.' }
    if ($t.Actions.Count -ne 1 -or $t.Actions[0].Execute -ne $python -or $t.Actions[0].Arguments -ne $taskArgs) {
        throw 'The existing task belongs to another installation.'
    }
    return $t
}
function Wait-Healthy {
    $url = (Read-Settings).origin + '/health'
    for ($i=0; $i -lt 20; $i++) {
        try {
            $req = [System.Net.HttpWebRequest]::Create($url)
            $req.Proxy = $null
            $req.Timeout = 1500
            $res = $req.GetResponse()
            try {
                $reader = New-Object System.IO.StreamReader($res.GetResponseStream())
                try { $health = $reader.ReadToEnd() | ConvertFrom-Json } finally { $reader.Dispose() }
            } finally { $res.Dispose() }
            if ($health.status -eq 'ok' -and (Assert-Task).State -eq 'Running') { Write-Host "Ready: $url"; return }
        } catch { }
        Start-Sleep -Milliseconds 500
    }
    throw 'The staging task did not pass its health check. Inspect the task result and server.log in the data directory.'
}
function Stop-Hub {
    $t = Assert-Task
    if ($t.State -eq 'Running') {
        Stop-ScheduledTask -TaskName $taskName
        for ($i=0; $i -lt 30; $i++) {
            if ((Assert-Task).State -ne 'Running') { return }
            Start-Sleep -Milliseconds 300
        }
        throw 'Task is still stopping.'
    }
}
function Start-Hub {
    $t = Assert-Task
    if ($t.State -ne 'Running') {
        if (Get-NetTCPConnection -State Listen -LocalAddress @((Read-Settings).bind, '0.0.0.0', '::') -LocalPort (Read-Settings).port -ErrorAction SilentlyContinue) { throw 'The configured address already has a listener.' }
        Start-ScheduledTask -TaskName $taskName
    }
    Wait-Healthy
}
function Set-DataAccess([string]$PathToData, [bool]$Fresh) {
    if ($Fresh) {
        New-Item -ItemType Directory -Path $PathToData -Force | Out-Null
        & icacls $PathToData /inheritance:r /grant:r '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' '*S-1-5-19:(OI)(CI)M' | Out-Null
    } else {
        & icacls $PathToData /grant '*S-1-5-19:(OI)(CI)M' | Out-Null
    }
    if ($LASTEXITCODE -ne 0) { throw 'Could not grant the service identity access to CMDB data.' }
}
if ($Action -eq 'Status') {
    $s = Read-Settings
    Write-Host "Browser: $($s.origin)/"
    Write-Host "Central storage: $($s.data_dir)"
    Get-ScheduledTask -TaskName $taskName | Select-Object TaskName,State
    Get-NetTCPConnection -State Listen -LocalPort $s.port -ErrorAction SilentlyContinue | Select-Object LocalAddress,LocalPort,OwningProcess
    return
}
$admin = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
if (!$admin.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw 'Use an elevated PowerShell window on the staging server.' }
switch ($Action) {
 'Install' {
    if (!$ServerIP) { throw 'Supply -ServerIP with this server IPv4 address.' }
    if ($InternalHttp -and ($CertificateFile -or $PrivateKeyFile -or $PSBoundParameters.ContainsKey('AgentNetworks'))) { throw 'Internal HTTP reuses existing network access. Omit certificate and firewall parameters.' }
    if ($InternalHttp -and !$PSBoundParameters.ContainsKey('Port')) { $Port = 8081 }
    $ip = $ServerIP.IPAddressToString
    if (!(Get-NetIPAddress -IPAddress $ip -AddressFamily IPv4 -ErrorAction SilentlyContinue)) { throw 'The supplied IPv4 address is not assigned to this server.' }
    $currentTask = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
    if ($currentTask) { $null = Assert-Task }
    if (!$AgentNetworks -or ($AgentNetworks | Where-Object { $_ -in @('Any','*','0.0.0.0/0','::/0') })) { throw 'Supply approved source CIDRs or LocalSubnet.' }
    $oldSettings = $null
    if ($PreviousConfig) {
        $oldFile = (Resolve-Path -LiteralPath $PreviousConfig).Path
        $oldSettings = Get-Content -Raw -LiteralPath $oldFile | ConvertFrom-Json
        $oldData = $oldSettings.data_dir
        if (![System.IO.Path]::IsPathRooted($oldData)) { $oldData = Join-Path (Split-Path $oldFile -Parent) $oldData }
        if ($DataDir) { throw 'Use -PreviousConfig or -DataDir.' }
        $DataDir = (Resolve-Path -LiteralPath $oldData).Path
        if (!(Test-Path (Join-Path $DataDir 'control.sqlite'))) { throw 'Existing control.sqlite missing. Check the old configuration.' }
    }
    if (Test-Path $config) {
        $saved = Read-Settings
        if ($DataDir -and ([IO.Path]::GetFullPath($DataDir) -ne [IO.Path]::GetFullPath($saved.data_dir))) { throw 'Existing installation points to another data directory.' }
        if (!$InternalHttp -and !$CertificateFile) { $CertificateFile = $saved.tls_cert }
        if (!$InternalHttp -and !$PrivateKeyFile) { $PrivateKeyFile = $saved.tls_key }
        if (!$PSBoundParameters.ContainsKey('Port') -and (($InternalHttp -and $saved.internal_http) -or (!$InternalHttp -and $saved.tls_cert))) { $Port = $saved.port }
        $DataDir = $saved.data_dir
    }
    $listeners = @(Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue | Where-Object { $_.LocalAddress -in @($ip, '0.0.0.0', '::') })
    foreach ($listener in $listeners) {
        $process = Get-CimInstance Win32_Process -Filter "ProcessId=$($listener.OwningProcess)"
        if (!$currentTask -or $process.ExecutablePath -ne $python -or $process.CommandLine -notlike ('*' + $taskArgs)) { throw "TCP $Port is in use by another service. Choose -Port with a free port." }
    }
    if (!$DataDir) { $DataDir = Join-Path $env:ProgramData 'NOC-Intelligence-Hub\data' }
    $DataDir = [IO.Path]::GetFullPath($DataDir)
    if ($DataDir -eq $root -or $DataDir.StartsWith($root+'\',[StringComparison]::OrdinalIgnoreCase) -or $DataDir.StartsWith('\\')) { throw 'Select a local data directory outside the Git checkout.' }
    $cert = $null
    $key = $null
    $tlsFiles = @()
    if ($InternalHttp) {
        $origin = if ($Port -eq 80) { "http://$ip" } else { "http://${ip}:$Port" }
    } else {
        if (!$CertificateFile -or !$PrivateKeyFile) { throw 'Supply -CertificateFile and -PrivateKeyFile (PEM) for the HTTPS listener.' }
        $cert = (Resolve-Path -LiteralPath $CertificateFile).Path
        $key = (Resolve-Path -LiteralPath $PrivateKeyFile).Path
        foreach ($file in @($cert,$key)) {
            if ($file.StartsWith($root+'\',[StringComparison]::OrdinalIgnoreCase)) { throw 'Keep TLS files in a restricted directory outside the Git checkout.' }
        }
        $origin = if ($Port -eq 443) { "https://$ip" } else { "https://${ip}:$Port" }
        $tlsFiles = @($cert,$key)
    }
    $hours = if ($saved) { $saved.session_hours } elseif ($oldSettings) { $oldSettings.session_hours } else { 8 }
    $next = Join-Path $root ('server.' + [guid]::NewGuid() + '.tmp')
    try {
        [ordered]@{ bind=$ip; port=$Port; origin=$origin; internal_http=[bool]$InternalHttp; tls_cert=$cert; tls_key=$key; data_dir=$DataDir; session_hours=$hours } | ConvertTo-Json | Set-Content -LiteralPath $next -Encoding UTF8
        & $python -I -S -B $app --config $next check-config
        if ($LASTEXITCODE -ne 0) { throw 'Hub configuration failed validation.' }
        Set-DataAccess $DataDir (!(Test-Path $DataDir))
        & $python -I -S -B $app --config $next initialize-accounts
        if ($LASTEXITCODE -ne 0) { throw 'Account initialization failed.' }
        foreach ($file in $tlsFiles) {
            & icacls $file /grant '*S-1-5-19:R' | Out-Null
            if ($LASTEXITCODE -ne 0) { throw 'Could not grant the service read access to its TLS files.' }
        }
        & icacls $root /grant '*S-1-5-19:(OI)(CI)RX' | Out-Null
        if ($LASTEXITCODE -ne 0) { throw 'Could not grant service read/execute access.' }
        if ($currentTask) { Stop-Hub }
        if (Test-Path -LiteralPath $config) { [IO.File]::Replace($next,$config,[System.Management.Automation.Language.NullString]::Value) }
        else { [IO.File]::Move($next,$config) }
    } finally { if (Test-Path -LiteralPath $next) { Remove-Item -LiteralPath $next } }
    if (!$InternalHttp) {
        if (!(Get-NetFirewallRule -Name $ruleName -ErrorAction SilentlyContinue)) {
            New-NetFirewallRule -Name $ruleName -DisplayName "NOC Hub HTTPS on TCP $Port" -Direction Inbound -Action Allow -LocalAddress $ip -LocalPort $port -Protocol TCP -Program $python -RemoteAddress $AgentNetworks -Profile Domain,Private | Out-Null
        } else {
            $ft = Get-NetFirewallRule -Name $ruleName
            $ft | Get-NetFirewallApplicationFilter | ForEach-Object { if ($_.Program -ne $python) { throw 'Existing firewall rule belongs to another installation.' } }
            Set-NetFirewallRule -Name $ruleName -LocalAddress $ip -LocalPort $port -Protocol TCP -RemoteAddress $AgentNetworks -Profile Domain,Private -Direction Inbound -Action Allow -Enabled True | Out-Null
        }
    }
    if (!$currentTask) {
        $act = New-ScheduledTaskAction -Execute $python -WorkingDirectory $root -Argument $taskArgs
        $trg = New-ScheduledTaskTrigger -AtStartup
        $acct = ([Security.Principal.SecurityIdentifier]'S-1-5-19').Translate([Security.Principal.NTAccount]).Value
        $principal = New-ScheduledTaskPrincipal -UserId $acct -LogonType ServiceAccount -RunLevel Limited
        $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 5 -RestartInterval (New-TimeSpan -Minutes 1) -MultipleInstances IgnoreNew
        Register-ScheduledTask -TaskName $taskName -Action $act -Trigger $trg -Settings $settings -Principal $principal | Out-Null
    }
    Start-Hub
 }
 'Start' { Start-Hub }
 'Stop' { Stop-Hub }
 'Restart' { Stop-Hub; Start-Hub }
 'Update' {
    $null = Assert-Task
    if (Run-Git @('status','--porcelain','--untracked-files=no')) { throw 'Commit or set aside tracked local edits before updating.' }
    if ((Run-Git @('branch','--show-current')) -ne 'main') { throw 'Use the main deployment branch.' }
    Run-Git @('fetch','origin','main')
    $old = Run-Git @('rev-parse','HEAD')
    $new = Run-Git @('rev-parse','FETCH_HEAD')
    & git merge-base --is-ancestor $old $new
    if ($LASTEXITCODE -ne 0) { throw 'Update requires a fast-forward.' }
    if ($old -eq $new) { Start-Hub; return }
    Stop-Hub
    try {
        Run-Git @('merge','--ff-only',$new)
        & $python -I -S -B $app --config $config check-config
        if ($LASTEXITCODE -ne 0) { throw 'Updated release failed configuration validation.' }
        Start-Hub
    } catch {
        $cause = $_
        Stop-Hub
        if ((Run-Git @('rev-parse','HEAD')) -eq $new) { Run-Git @('reset','--keep',$old) }
        Start-Hub
        throw $cause
    }
 }
}
