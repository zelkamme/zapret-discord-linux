<#
.SYNOPSIS
  Автоустановщик zapret (Flowseal/zapret-discord-youtube) для Windows с автоподбором рабочей стратегии и установкой службы.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File .\install-windows.ps1
  powershell -ExecutionPolicy Bypass -File .\install-windows.ps1 -Uninstall
#>
[CmdletBinding()]
param(
    [switch]$Uninstall,
    [string]$InstallDir = "C:\zapret-discord",
    [switch]$IncludeGamePorts
)

$ErrorActionPreference = "Stop"
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

function Test-IsAdmin {
    $id = [Security.Principal.WindowsIdentity]::GetCurrent()
    $p = New-Object Security.Principal.WindowsPrincipal($id)
    return $p.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

if (-not (Test-IsAdmin)) {
    Write-Host "[*] Запрашиваем права администратора (UAC)..." -ForegroundColor Yellow
    $argList = @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "`"$PSCommandPath`"")
    if ($Uninstall) { $argList += "-Uninstall" }
    if ($IncludeGamePorts) { $argList += "-IncludeGamePorts" }
    if ($InstallDir -ne "C:\zapret-discord") { $argList += @("-InstallDir", "`"$InstallDir`"") }
    Start-Process powershell.exe -Verb RunAs -ArgumentList $argList
    exit 0
}

function Stop-ZapretAll {
    & sc.exe stop zapret 2>$null | Out-Null
    & sc.exe delete zapret 2>$null | Out-Null
    Get-Process -Name "winws2","winws" -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
    Start-Sleep -Milliseconds 400
    & sc.exe stop WinDivert 2>$null | Out-Null
    & sc.exe delete WinDivert 2>$null | Out-Null
    & sc.exe stop WinDivert14 2>$null | Out-Null
    & sc.exe delete WinDivert14 2>$null | Out-Null
}

if ($Uninstall) {
    Write-Host "[*] Удаляем службу zapret и останавливаем WinDivert..." -ForegroundColor Yellow
    Stop-ZapretAll
    if (Test-Path $InstallDir) {
        Remove-Item -Recurse -Force $InstallDir -ErrorAction SilentlyContinue
    }
    Write-Host "[OK] zapret-discord полностью удалён." -ForegroundColor Green
    exit 0
}

# 1. Включаем TCP timestamps (нужны для ряда стратегий)
Write-Host "[1/5] Включаем TCP timestamps..." -ForegroundColor Cyan
& netsh interface tcp set global timestamps=enabled 2>$null | Out-Null

# 2. Скачиваем свежий Flowseal/zapret-discord-youtube (.zip)
Write-Host "[2/5] Скачиваем свежий релиз Flowseal/zapret-discord-youtube..." -ForegroundColor Cyan
$zipUrl = "https://github.com/Flowseal/zapret-discord-youtube/releases/download/2.0.0/zapret-discord-youtube-2.0.0.zip"
$tag = "2.0.0"
try {
    $rel = Invoke-RestMethod -Uri "https://api.github.com/repos/Flowseal/zapret-discord-youtube/releases/latest" -Headers @{ "User-Agent" = "zapret-discord-installer" } -TimeoutSec 15
    $zipAsset = $rel.assets | Where-Object { $_.name -like "*.zip" } | Select-Object -First 1
    if ($zipAsset) {
        $zipUrl = $zipAsset.browser_download_url
        $tag = $rel.tag_name
    }
} catch {
    Write-Host "  [WARN] GitHub API недоступен, используем прямой URL v$tag" -ForegroundColor Yellow
}

Stop-ZapretAll
$tmpZip = Join-Path $env:TEMP "zapret-discord-$tag.zip"
$tmpExtract = Join-Path $env:TEMP "zapret-discord-extract"
if (Test-Path $tmpExtract) { Remove-Item -Recurse -Force $tmpExtract }

Write-Host "  Загрузка: $zipUrl"
Invoke-WebRequest -Uri $zipUrl -OutFile $tmpZip -UseBasicParsing -TimeoutSec 60
Expand-Archive -Path $tmpZip -DestinationPath $tmpExtract -Force
Remove-Item -Force $tmpZip -ErrorAction SilentlyContinue

# Находим корень распакованного архива (иногда файлы внутри подпапки)
$srcRoot = $tmpExtract
if (-not (Test-Path (Join-Path $srcRoot "bin"))) {
    $sub = Get-ChildItem -Path $tmpExtract -Directory | Where-Object { Test-Path (Join-Path $_.FullName "bin") } | Select-Object -First 1
    if ($sub) { $srcRoot = $sub.FullName }
}
if (-not (Test-Path (Join-Path $srcRoot "bin"))) {
    throw "Не найдена папка bin внутри архива Flowseal/zapret-discord-youtube!"
}

if (Test-Path $InstallDir) {
    Remove-Item -Recurse -Force $InstallDir -ErrorAction SilentlyContinue
}
New-Item -ItemType Directory -Path $InstallDir -Force | Out-Null
Copy-Item -Path (Join-Path $srcRoot "*") -Destination $InstallDir -Recurse -Force
Remove-Item -Recurse -Force $tmpExtract -ErrorAction SilentlyContinue

$binDir = Join-Path $InstallDir "bin"
$exePath = if (Test-Path (Join-Path $binDir "winws2.exe")) { Join-Path $binDir "winws2.exe" } else { Join-Path $binDir "winws.exe" }
$exeName = Split-Path -Leaf $exePath
Write-Host "  Установлено в $InstallDir ($exeName, релиз $tag)" -ForegroundColor Green

# Создаём пустые user-файлы, если их нет (чтобы winws2 не ругался)
$listsDir = Join-Path $InstallDir "lists"
foreach ($uf in @("list-general-user.txt", "list-exclude-user.txt", "ipset-exclude-user.txt")) {
    $up = Join-Path $listsDir $uf
    if (-not (Test-Path $up)) { Set-Content -Path $up -Value "" -Encoding ASCII }
}

function Parse-BatArgs {
    param([string]$BatPath)
    $gameTcp = if ($IncludeGamePorts) { "1024-65535" } else { "12" }
    $gameUdp = if ($IncludeGamePorts) { "1024-65535" } else { "12" }
    $lines = Get-Content -Path $BatPath -Encoding UTF8
    $capture = 0
    $chunks = New-Object System.Collections.Generic.List[string]
    foreach ($raw in $lines) {
        $line = $raw.Trim()
        if ($capture -eq 0 -and $line -match '(?i)^start\s+.*?(winws2?\.exe)"?\s*(.*)$') {
            $line = $Matches[2].Trim()
            $capture = 1
        }
        if ($capture -eq 1) {
            if ($line.EndsWith("^")) {
                $line = $line.Substring(0, $line.Length - 1).Trim()
            } else {
                $capture = 2
            }
            if ($line.Length -eq 0) { continue }
            $line = $line.Replace("%BIN%", ".\")
            $line = $line.Replace("%LISTS%", "..\lists\")
            $line = $line.Replace("%LUA%", "..\lua\")
            $line = $line.Replace("%GameFilterTCP%", $gameTcp)
            $line = $line.Replace("%GameFilterUDP%", $gameUdp)
            $line = $line.Replace("%GameFilter%", $gameTcp)
            $line = $line.Replace("%YoutubeWSOptions%", "")
            $line = $line.Replace("%YoutubeWSProfile%", "")
            # Убираем cmd-экранирование ^! -> !
            $line = $line.Replace("^!", "!")
            $chunks.Add($line)
            if ($capture -eq 2) { break }
        }
    }
    if ($chunks.Count -eq 0) { return $null }
    return ($chunks -join " ")
}

function Test-UrlFast {
    param([string]$Url, [string[]]$OkCodes)
    $out = & curl.exe -4 -sS --connect-timeout 3 --max-time 4 -o NUL -w "%{http_code} %{time_total}" $Url 2>$null
    if (-not $out) { return @{ Ok = $false; Code = "000"; Time = "?" } }
    $p = $out.Trim().Split(" ")
    $code = $p[0]
    $tm = if ($p.Length -gt 1) { $p[1] } else { "?" }
    return @{ Ok = ($OkCodes -contains $code); Code = $code; Time = $tm }
}

# 3. Автоподбор лучшей стратегии под текущего провайдера
Write-Host "[3/5] Автоподбор стратегии (тестируем Discord + CDN + YouTube)..." -ForegroundColor Cyan
Write-Host "  (Если сейчас включён VPN — лучше выключи его на время подбора, или добавь Discord в DIRECT!)" -ForegroundColor DarkGray

$priorityBats = @(
    "general (ALT4).bat",
    "general (ALT6).bat",
    "general.bat",
    "general (ALT2).bat",
    "general (FAKE TLS AUTO).bat",
    "general (ALT).bat",
    "general (SIMPLE FAKE).bat",
    "general (ALT10).bat",
    "general (ALT11).bat",
    "general (ALT8).bat",
    "general (FAKE TLS AUTO ALT).bat",
    "general (SIMPLE FAKE ALT).bat"
)

$candidates = @()
foreach ($b in $priorityBats) {
    $fp = Join-Path $InstallDir $b
    if (Test-Path $fp) { $candidates += $fp }
}

$bestBoth = $null
$bestDiscord = $null

foreach ($bat in $candidates) {
    $name = [IO.Path]::GetFileNameWithoutExtension($bat)
    $parsedArgs = Parse-BatArgs -BatPath $bat
    if (-not $parsedArgs) { continue }

    $proc = $null
    try {
        $proc = Start-Process -FilePath $exePath -ArgumentList $parsedArgs -WorkingDirectory $binDir -WindowStyle Hidden -PassThru
        Start-Sleep -Milliseconds 700
        if ($proc.HasExited) {
            Write-Host "  [SKIP] $name (процесс завершился: $($proc.ExitCode))" -ForegroundColor DarkGray
            continue
        }
        $ds = Test-UrlFast -Url "https://discord.com/api/v10/gateway" -OkCodes @("200")
        $cdn = Test-UrlFast -Url "https://cdn.discordapp.com/" -OkCodes @("200","301","302","403","404")
        $yt = Test-UrlFast -Url "https://www.youtube.com/generate_204" -OkCodes @("204","200")
        Write-Host ("  -> {0,-28} discord={1}({2}s) cdn={3}({4}s) yt={5}({6}s)" -f $name, $ds.Code, $ds.Time, $cdn.Code, $cdn.Time, $yt.Code, $yt.Time)
        if ($ds.Ok -and $cdn.Ok -and $yt.Ok) {
            $bestBoth = @{ Name = $name; Args = $parsedArgs }
            break
        }
        if ($ds.Ok -and $cdn.Ok -and -not $bestDiscord) {
            $bestDiscord = @{ Name = $name; Args = $parsedArgs }
        }
    } finally {
        if ($proc -and -not $proc.HasExited) {
            Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue
        }
        Get-Process -Name "winws2","winws" -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
        Start-Sleep -Milliseconds 300
    }
}

$winner = if ($bestBoth) { $bestBoth } else { $bestDiscord }
if (-not $winner) {
    Write-Host "`n[FAIL] Автотест не нашёл рабочую стратегию среди 12 основных." -ForegroundColor Red
    Write-Host "Попробуй запустить вручную C:\zapret-discord\service.bat (пункт Diagnostics / остальные ALT)." -ForegroundColor Yellow
    exit 1
}

Write-Host "`n[4/5] Устанавливаем службу Windows 'zapret' со стратегией: $($winner.Name)" -ForegroundColor Cyan
Stop-ZapretAll

$svcArgs = "--chdir " + $winner.Args
$escapedArgs = $svcArgs.Replace('"', '\"')
$binPath = "\`"$exePath\`" $escapedArgs"

# Используем sc.exe напрямую через cmd /c чтобы сохранить точное экранирование binPath=
$scCmd = "sc create zapret binPath= `"\`"$exePath\`" $escapedArgs`" DisplayName= `"zapret`" start= auto"
& cmd.exe /c $scCmd | Out-Null
& sc.exe description zapret "Zapret DPI bypass ($($winner.Name))" | Out-Null
& sc.exe start zapret | Out-Null
& reg.exe add "HKLM\System\CurrentControlSet\Services\zapret" /v "zapret-discord-youtube" /t REG_SZ /d $winner.Name /f | Out-Null

Start-Sleep -Seconds 1
$svc = Get-Service -Name "zapret" -ErrorAction SilentlyContinue
if (-not $svc -or $svc.Status -ne "Running") {
    Write-Host "[WARN] Служба не в статусе Running (статус: $($svc.Status)). Проверь: sc query zapret" -ForegroundColor Yellow
} else {
    Write-Host "[5/5] Проверяем работу через службу..." -ForegroundColor Cyan
    $chk = Test-UrlFast -Url "https://discord.com/api/v10/gateway" -OkCodes @("200")
    Write-Host ""
    Write-Host "============================================================" -ForegroundColor Green
    Write-Host "[SUCCESS] zapret установлен в автозапуск Windows!" -ForegroundColor Green
    Write-Host "  Стратегия:  $($winner.Name)"
    Write-Host "  Папка:      $InstallDir"
    Write-Host "  Discord:    HTTP $($chk.Code) ($($chk.Time)s)"
    Write-Host "  Удаление:   powershell -ExecutionPolicy Bypass -File `"$PSCommandPath`" -Uninstall"
    Write-Host "============================================================" -ForegroundColor Green
    Write-Host "Перезапусти Discord полностью (через трей -> Quit Discord) и заходи в голос!" -ForegroundColor Yellow
    Write-Host "Если используешь Clash Verge / VPN — добавь Discord в DIRECT (см. README)." -ForegroundColor Cyan
}
