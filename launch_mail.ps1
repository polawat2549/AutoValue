$ErrorActionPreference = 'Stop'
$folder = Join-Path $env:LOCALAPPDATA 'AutoValue'
$path = Join-Path $folder 'gmail.xml'
if ($env:AUTOVALUE_SETUP_GMAIL -eq '1') {
    $sender = (Read-Host 'Gmail address for sending AutoValue OTP').Trim()
    if ($sender -notmatch '^[^\s@,;<>]+@[^\s@,;<>]+\.[^\s@,;<>]+$') { throw 'Invalid email address.' }
    $secret = Read-Host 'Google App Password' -AsSecureString
    $credential = [pscredential]::new($sender, $secret)
    if (($credential.GetNetworkCredential().Password -replace '\s','') -notmatch '^[a-zA-Z0-9]{16}$') { throw 'Expected a 16-character App Password.' }
    if ((Read-Host 'Remember encrypted credentials for this Windows account? [y/N]') -eq 'y') {
        New-Item -ItemType Directory -Force -Path $folder | Out-Null
        $credential | Export-Clixml -LiteralPath $path
    } elseif (Test-Path -LiteralPath $path) {
        Write-Host 'Using this sender once. The previous saved sender remains unchanged.'
    }
} elseif (!$env:SMTP_HOST -and (Test-Path -LiteralPath $path)) {
    try { $credential = Import-Clixml -LiteralPath $path }
    catch { Write-Warning 'Cannot load Gmail. Run START_GMAIL_OTP.bat to configure it again.' }
}
if ($credential -is [pscredential]) {
    $env:SMTP_HOST = 'smtp.gmail.com'
    $env:SMTP_PORT = '587'
    $env:SMTP_USE_SSL = '0'
    $env:SMTP_FROM = $env:SMTP_USER = $credential.UserName
    $env:SMTP_PASSWORD = $credential.GetNetworkCredential().Password -replace '\s',''
}
& '.\.venv\Scripts\python.exe' start.py
exit $LASTEXITCODE
