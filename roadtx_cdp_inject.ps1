<#
.SYNOPSIS
    Deploy an Azure AD (Entra ID) session into Chrome on this Windows machine using a
    Primary Refresh Token (PRT) obtained with roadtx, injected over the Chrome
    DevTools Protocol (CDP). For AUTHORIZED tenant administrators on machines they own.

.DESCRIPTION
    Roadmap of what this script does:
      1. Ensures Python 3 and the roadtools ("roadtx") toolkit are installed (silent
         install via winget / pip when missing).
      2. Ensures a device keypair (device.pem/device.key) exists — required by roadtx
         to request a PRT. A self-signed (unregistered) keypair is generated; this works
         for the deviceless PRT flow. For Conditional Access scenarios that require a
         real registered device, register one first with `roadtx device` and point
         -DeviceCertPem/-DeviceKeyPem at the registered pair.
      3. Obtains a PRT once per machine (stored in roadtx.prt):
           - with -Password: password flow (`roadtx prt -u -p -c -k`)
           - without -Password (recommended): device-code flow
             (`roadtx gettokens --device-code -c broker` -> approve on another device,
              then `roadtx prt -r file -c -k`). No password is ever typed on this machine.
      4. Injects the Azure AD session into a dedicated Chrome profile via raw CDP
         (cdp_inject.py): launches Chrome with --remote-debugging-port, uses the CDP
         Fetch domain to add the x-ms-RefreshTokenCredential header (fresh PRT cookie,
         KDF v2) to every login.microsoftonline.com authorize/login/kmsi/reprocess/
         resume request, then waits until Azure AD plants ESTSAUTH/ESTSAUTHPERSISTENT
         cookies in the profile. Those cookies are the persistent session — after this
         runs once, all Microsoft web apps SSO in that profile.
      5. Idempotent: skips PRT acquisition if roadtx.prt exists; skips injection if the
         Chrome profile already has an ESTSAUTH session (unless -Force).
      6. Logs everything to roadtx-cdp.log.

    Injection method note: roadtx's own browser commands (browserprtauth /
    browserprtinject) are Firefox/selenium-wire based, so for Chrome this script uses
    the raw CDP approach. cdp_inject.py mirrors the exact roadtx interceptor logic
    (same header name, same cookie minting, same Edge user agent).

.PARAMETER UserName
    User Principal Name to sign in as, e.g. admin@contoso.com (mandatory).

.PARAMETER Tenant
    Tenant domain or ID. Defaults to the domain part of -UserName.

.PARAMETER Password
    Optional password for the `roadtx prt -u -p` flow. If omitted, the script runs the
    device-code flow: you approve the sign-in on another device (microsoft.com/devicelogin).
    Recommended: omit this so no password is typed/stored on the machine.

.PARAMETER ChromeProfilePath
    Dedicated Chrome profile directory to inject into. Default:
    %LOCALAPPDATA%\roadtx-cdp\chrome-profile. Must not be the default Chrome profile
    while Chrome is running (Chrome locks profiles).

.PARAMETER TargetUrl
    URL to open after injection (default: https://myapps.microsoft.com).

.PARAMETER WorkingDir
    Directory for roadtx.prt, device certs, .roadtools_auth and logs.
    Default: %LOCALAPPDATA%\roadtx-cdp.

.PARAMETER HelperPath
    Path to cdp_inject.py. Default: same folder as this script, then -WorkingDir.

.PARAMETER TimeoutSeconds
    How long to wait for the sign-in to complete after injection (default 240).

.PARAMETER Force
    Re-obtain the PRT and re-inject even if roadtx.prt / an ESTSAUTH session already exist.

.PARAMETER KeepOpen
    Leave the Chrome window open after the session is established (useful for first
    run, or when interactive MFA is required to finish the sign-in).

.PARAMETER PrtJson
    Supply the roadtx.prt content as an inline JSON string (e.g. copied from the
    RoadRecon Android app's "Copy JSON" button). When set, local PRT acquisition
    (device-code flow) is skipped and the phone PRT is used directly.

.EXAMPLE
    .\roadtx_cdp_inject.ps1 -UserName admin@contoso.com
    # device-code approval flow, then injects into the default dedicated profile

.EXAMPLE
    .\roadtx_cdp_inject.ps1 -UserName admin@contoso.com -Password '...' -Force

.EXAMPLE
    .\roadtx_cdp_inject.ps1 -UserName admin@contoso.com -ChromeProfilePath
        "$env:LOCALAPPDATA\Google\Chrome\User Data\Profile 2" -KeepOpen

.NOTES
    Authorized use only. PRTs are long-lived (renewable) credentials — protect
    roadtx.prt like a password. See README.md for security notes and troubleshooting.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$UserName,

    [string]$Tenant = '',

    [string]$Password = '',

    [string]$ChromeProfilePath = '',

    [string]$TargetUrl = 'https://myapps.microsoft.com',

    [string]$WorkingDir = '',

    [string]$HelperPath = '',

    [int]$TimeoutSeconds = 240,

    [switch]$Force,

    [switch]$KeepOpen,

    [string]$PrtJson = ''
)

Set-StrictMode -Version 2.0
$ErrorActionPreference = 'Stop'

# ---------------------------------------------------------------------------
# Logging helpers
# ---------------------------------------------------------------------------
$script:LogFile = $null

function Write-Log {
    param([string]$Msg, [string]$Level = 'INFO')
    $stamp = Get-Date -Format 'yyyy-MM-dd HH:mm:ss'
    $line = "[$stamp] [$Level] $Msg"
    Write-Host $line
    if ($script:LogFile) {
        try { Add-Content -Path $script:LogFile -Value $line -Encoding UTF8 } catch { }
    }
}

function Exit-Fail {
    param([string]$Msg, [int]$Code = 1)
    Write-Log $Msg 'ERROR'
    Write-Log "Log file: $script:LogFile" 'INFO'
    exit $Code
}

# ---------------------------------------------------------------------------
# Resolve paths / defaults
# ---------------------------------------------------------------------------
if (-not $WorkingDir) {
    $base = if ($env:LOCALAPPDATA) { $env:LOCALAPPDATA } else { $HOME }
    $WorkingDir = Join-Path $base 'roadtx-cdp'
}
$WorkingDir = [System.IO.Path]::GetFullPath($WorkingDir)
New-Item -ItemType Directory -Path $WorkingDir -Force | Out-Null
$script:LogFile = Join-Path $WorkingDir 'roadtx-cdp.log'

if (-not $ChromeProfilePath) { $ChromeProfilePath = Join-Path $WorkingDir 'chrome-profile' }
$ChromeProfilePath = [System.IO.Path]::GetFullPath($ChromeProfilePath)

if (-not $Tenant) {
    if ($UserName -notmatch '@') {
        Exit-Fail "UserName must be a UPN like user@contoso.com (got: '$UserName')"
    }
    $Tenant = $UserName.Split('@')[1]
}
if ($UserName -notmatch '@') {
    Exit-Fail "UserName must be a UPN like user@contoso.com (got: '$UserName')"
}

$PrtFile = Join-Path $WorkingDir 'roadtx.prt'
$CertPem = Join-Path $WorkingDir 'device.pem'
$KeyPem = Join-Path $WorkingDir 'device.key'

Write-Log "============================================================"
Write-Log "roadtx CDP session injector"
Write-Log "  User        : $UserName"
Write-Log "  Tenant      : $Tenant"
Write-Log "  WorkingDir  : $WorkingDir"
Write-Log "  PRT file    : $PrtFile"
Write-Log "  Chrome prof : $ChromeProfilePath"
Write-Log "  Target URL  : $TargetUrl"
Write-Log "============================================================"

# ---------------------------------------------------------------------------
# 1. Python
# ---------------------------------------------------------------------------
$Py = $null
foreach ($cand in @('py', 'python', 'python3')) {
    try {
        $v = & $cand -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>$null
        if ($LASTEXITCODE -eq 0 -and $v) {
            $Py = $cand
            Write-Log "Python found: $cand $v"
            break
        }
    } catch { }
}
if (-not $Py) {
    Write-Log 'Python 3 not found — attempting silent install via winget...'
    $winget = Get-Command winget -ErrorAction SilentlyContinue
    if (-not $winget) {
        Exit-Fail 'winget not available. Install Python 3.12 from https://www.python.org/downloads/ (tick "Add to PATH") and re-run.'
    }
    & winget install --id Python.Python.3.12 --silent --accept-package-agreements --accept-source-agreements 2>&1 | Out-Null
    if ($LASTEXITCODE -ne 0) {
        Exit-Fail 'winget install of Python failed. Install Python 3.12 manually and re-run.'
    }
    # Refresh PATH for this session (new installs update the registry, not our env)
    $env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' + [Environment]::GetEnvironmentVariable('Path', 'User')
    foreach ($cand in @('py', 'python')) {
        try {
            $v = & $cand -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>$null
            if ($LASTEXITCODE -eq 0 -and $v) { $Py = $cand; Write-Log "Python installed: $cand $v"; break }
        } catch { }
    }
    if (-not $Py) { Exit-Fail 'Python still not on PATH after install. Reopen the shell or log off/on, then re-run.' }
}

# ---------------------------------------------------------------------------
# 2. roadtx + websocket-client
# ---------------------------------------------------------------------------
$roadtxOk = $false
try {
    & $Py -c 'import roadtools.roadtx.main, websocket' 2>$null
    if ($LASTEXITCODE -eq 0) { $roadtxOk = $true }
} catch { }
if (-not $roadtxOk) {
    Write-Log 'roadtools/websocket-client not found — installing via pip...'
    & $Py -m pip install --disable-pip-version-check roadtx websocket-client 2>&1 | Out-Null
    if ($LASTEXITCODE -ne 0) {
        Write-Log 'pip install (user site) failed — retrying with --user...'
        & $Py -m pip install --user --disable-pip-version-check roadtx websocket-client 2>&1 | Out-Null
    }
    & $Py -c 'import roadtools.roadtx.main, websocket' 2>$null
    if ($LASTEXITCODE -ne 0) {
        Exit-Fail 'Could not install roadtx/websocket-client. Run manually: python -m pip install roadtx websocket-client'
    }
}
Write-Log 'roadtx + websocket-client OK'

# Invoke roadtx through the module so PATH issues never matter
function Invoke-Roadtx {
    param([Parameter(ValueFromRemainingArguments = $true)][string[]]$RoadtxArgs)
    Push-Location $WorkingDir
    try {
        & $Py -m roadtools.roadtx.main @RoadtxArgs
        return $LASTEXITCODE
    } finally {
        Pop-Location
    }
}

# ---------------------------------------------------------------------------
# 3. Device keypair (self-signed, unregistered) — required to request a PRT
# ---------------------------------------------------------------------------
if ((Test-Path $CertPem) -and (Test-Path $KeyPem) -and -not $Force) {
    Write-Log "Device keypair exists: $CertPem / $KeyPem (reuse)"
} else {
    Write-Log 'Generating self-signed device keypair (deviceless PRT flow)...'
    $genScript = @'
import datetime, sys
from cryptography import x509
from cryptography.x509.oid import NameOID
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
cert_out, key_out = sys.argv[1], sys.argv[2]
key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, u"roadtx-cdp")])
now = datetime.datetime.now(datetime.timezone.utc)
cert = (x509.CertificateBuilder()
        .subject_name(name).issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=3650))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .sign(key, hashes.SHA256()))
with open(cert_out, "wb") as f:
    f.write(cert.public_bytes(serialization.Encoding.PEM))
with open(key_out, "wb") as f:
    f.write(key.private_bytes(serialization.Encoding.PEM,
                              serialization.PrivateFormat.TraditionalOpenSSL,
                              serialization.NoEncryption()))
print("Wrote", cert_out, "and", key_out)
'@
    & $Py -c $genScript $CertPem $KeyPem 2>&1 | ForEach-Object { Write-Log $_ }
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path $CertPem) -or -not (Test-Path $KeyPem)) {
        Exit-Fail 'Device keypair generation failed (is the "cryptography" package present? It ships with roadtx).'
    }
}

# ---------------------------------------------------------------------------
# 4. PRT (once per machine) — skipped entirely when -PrtJson is supplied
# ---------------------------------------------------------------------------
$needPrt = -not $PrtJson -and ($Force -or -not (Test-Path $PrtFile))
if ($PrtJson) {
    Write-Log 'Using PRT supplied via -PrtJson (imported from phone) — skipping local PRT acquisition.'
} elseif (-not $needPrt) {
    Write-Log "PRT exists: $PrtFile (reuse; renew with: roadtx prt -a renew)"
} else {
    if ($Password) {
        Write-Log 'Requesting PRT with username+password flow...'
        $rc = Invoke-Roadtx prt -u $UserName -p $Password -c $CertPem -k $KeyPem
        if ($rc -ne 0) { Exit-Fail 'roadtx prt (password flow) failed. Check credentials / MFA policy. See log above.' }
    } else {
        Write-Log 'Requesting PRT via device-code flow (no password on this machine)...'
        Write-Log '>>> A code + URL will be printed above. Open the URL on ANY device, sign in as'
        Write-Log ">>>   $UserName"
        Write-Log '>>> and enter the code. This script waits until you approve.'
        $rc = Invoke-Roadtx gettokens --device-code -c broker -u $UserName
        if ($rc -ne 0) { Exit-Fail 'roadtx gettokens (device code) failed. See log above.' }
        Write-Log 'Device code approved. Exchanging refresh token for a PRT...'
        $rc = Invoke-Roadtx prt -r file -c $CertPem -k $KeyPem
        if ($rc -ne 0) { Exit-Fail 'roadtx prt (refresh token) failed. See log above.' }
    }
    if (-not (Test-Path $PrtFile)) { Exit-Fail 'PRT file was not created. See log above.' }
}

# Sanity-check the PRT (either the local file or the -PrtJson string)
try {
    $prtJson = if ($PrtJson) { $PrtJson | ConvertFrom-Json } else { Get-Content -Raw $PrtFile | ConvertFrom-Json }
    if (-not $prtJson.refresh_token -or -not $prtJson.session_key) {
        Exit-Fail 'roadtx.prt is missing refresh_token/session_key. Re-obtain the PRT (PRTv4 files have no session key and are not supported).'
    }
} catch {
    Exit-Fail "Could not parse the PRT as JSON: $_"
}

# ---------------------------------------------------------------------------
# 5. Locate the CDP helper
# ---------------------------------------------------------------------------
if (-not $HelperPath) {
    $candidates = @(
        (Join-Path $PSScriptRoot 'cdp_inject.py'),
        (Join-Path $WorkingDir 'cdp_inject.py')
    )
    foreach ($c in $candidates) { if (Test-Path $c) { $HelperPath = $c; break } }
}
if (-not $HelperPath -or -not (Test-Path $HelperPath)) {
    Exit-Fail 'cdp_inject.py not found. Place it next to this script or in the working dir (or pass -HelperPath).'
}
Write-Log "CDP helper: $HelperPath"

# ---------------------------------------------------------------------------
# 6. Idempotency check: is the Chrome profile already signed in?
# ---------------------------------------------------------------------------
if (-not $Force) {
    Write-Log 'Checking whether the Chrome profile already has an Azure AD session...'
    & $Py $HelperPath --check-only --prt-file $PrtFile --user-data-dir $ChromeProfilePath 2>&1 | ForEach-Object { Write-Log $_ }
    $rc = $LASTEXITCODE
    if ($rc -eq 0) {
        Write-Log 'Profile already signed in — nothing to do (use -Force to re-inject).'
        Write-Log "DONE. Profile: $ChromeProfilePath"
        exit 0
    }
    if ($rc -eq 3) {
        Write-Log 'Profile not signed in yet — proceeding with injection.'
    } else {
        Write-Log "check-only exited with code $rc — proceeding anyway (helper may have failed to launch Chrome)."
    }
}

# ---------------------------------------------------------------------------
# 7. Inject
# ---------------------------------------------------------------------------
Write-Log 'Injecting Azure AD session into Chrome via CDP...'
Write-Log '>>> A Chrome window will open and sign in automatically using the PRT.'
Write-Log '>>> If MFA is required you will see the prompt — complete it in the window.'
$helperArgs = @(
    '--prt-file', $PrtFile,
    '--user-data-dir', $ChromeProfilePath,
    '--target-url', $TargetUrl,
    '--timeout', "$TimeoutSeconds",
    '--log-file', $script:LogFile
)
if ($PrtJson) { $helperArgs = @('--prt-json', $PrtJson) + $helperArgs }
if ($KeepOpen) { $helperArgs += '--keep-open' }
if ($Force) { $helperArgs += '--force' }
& $Py $HelperPath @helperArgs 2>&1 | ForEach-Object { Write-Log $_ }
$rc = $LASTEXITCODE

Write-Log "============================================================"
if ($rc -eq 0) {
    Write-Log "SUCCESS. Azure AD session injected into:"
    Write-Log "  $ChromeProfilePath"
    Write-Log "Open Chrome with: chrome.exe --user-data-dir=`"$ChromeProfilePath`""
    Write-Log "or use the shortcut/launcher of your choice. Log file: $script:LogFile"
} else {
    Write-Log "Injection finished with code $rc — see messages above. If MFA was required,"
    Write-Log 're-run with -KeepOpen and complete the sign-in manually in the browser window.'
    Write-Log "Log file: $script:LogFile"
}
Write-Log "============================================================"
exit $rc
