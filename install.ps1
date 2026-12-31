# Copyright 2026 Xinyu Li (Xinyu-Li-1997) | SPDX-License-Identifier: Apache-2.0
# Antigravity, Codex, Claude Code, DeepSeek Harness & OpenCode Windows 安装入口（自动定位 Python 3.14+）。
$ErrorActionPreference = "Stop"
$PSNativeCommandUseErrorActionPreference = $false
try { [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false) } catch [System.IO.IOException] {} catch [System.Security.SecurityException] {}
$env:PYTHONDONTWRITEBYTECODE = "1"

function Test-Python314 {
    param([string]$ExePath, [string[]]$PrefixArgs = @())
    if (-not $ExePath -or -not (Test-Path -LiteralPath $ExePath -PathType Leaf)) {
        return $false
    }
    $process = [System.Diagnostics.Process]::new()
    try {
        $process.StartInfo.FileName = $ExePath
        $process.StartInfo.Arguments = (@($PrefixArgs) + @(
            '-I', '-B', '-c',
            '"import sys; print(''user-guard-py314-ok''); raise SystemExit(0 if sys.version_info >= (3, 14) else 1)"'
        )) -join ' '
        $process.StartInfo.UseShellExecute = $false
        $process.StartInfo.CreateNoWindow = $true
        $process.StartInfo.RedirectStandardInput = $true
        $process.StartInfo.RedirectStandardOutput = $true
        $process.StartInfo.RedirectStandardError = $true
        $null = $process.Start()
        $process.StandardInput.Close()
        $stdoutTask = $process.StandardOutput.ReadToEndAsync()
        $stderrTask = $process.StandardError.ReadToEndAsync()
        if (-not $process.WaitForExit(5000)) {
            $process.Kill()
            $null = $process.WaitForExit(1000)
            return $false
        }
        if (-not $stdoutTask.Wait(1000) -or -not $stderrTask.Wait(1000)) {
            return $false
        }
        return ($process.ExitCode -eq 0 -and $stdoutTask.Result.Trim() -eq 'user-guard-py314-ok')
    } catch {
        return $false
    } finally {
        $process.Dispose()
    }
}

function Sort-UvPythonDirectories {
    param([object[]]$Items)
    if (-not $Items) { return @() }
    return @(
        $Items | Sort-Object `
            @{ Expression = {
                $n = if ($_ -is [System.IO.FileSystemInfo]) { $_.Name } else { [string]$_ }
                if ($n -match '^cpython-(\d+)\.(\d+)(?:\.(\d+))?(?:(alpha|beta|rc|a|b)(\d+))?(?=-|$)') { [int]$Matches[1] } else { 0 }
            }; Descending = $true }, `
            @{ Expression = {
                $n = if ($_ -is [System.IO.FileSystemInfo]) { $_.Name } else { [string]$_ }
                if ($n -match '^cpython-(\d+)\.(\d+)(?:\.(\d+))?(?:(alpha|beta|rc|a|b)(\d+))?(?=-|$)') { [int]$Matches[2] } else { 0 }
            }; Descending = $true }, `
            @{ Expression = {
                $n = if ($_ -is [System.IO.FileSystemInfo]) { $_.Name } else { [string]$_ }
                if ($n -match '^cpython-(\d+)\.(\d+)(?:\.(\d+))?(?:(alpha|beta|rc|a|b)(\d+))?(?=-|$)') { if ($Matches[3]) { [int]$Matches[3] } else { 0 } } else { 0 }
            }; Descending = $true }, `
            @{ Expression = {
                $n = if ($_ -is [System.IO.FileSystemInfo]) { $_.Name } else { [string]$_ }
                if ($n -match '^cpython-(\d+)\.(\d+)(?:\.(\d+))?(?:(alpha|beta|rc|a|b)(\d+))?(?=-|$)') {
                    switch ($Matches[4]) {
                        'rc'    { 3 }
                        'beta'  { 2 }
                        'b'     { 2 }
                        'alpha' { 1 }
                        'a'     { 1 }
                        default { 4 }
                    }
                } else { 0 }
            }; Descending = $true }, `
            @{ Expression = {
                $n = if ($_ -is [System.IO.FileSystemInfo]) { $_.Name } else { [string]$_ }
                if ($n -match '^cpython-(\d+)\.(\d+)(?:\.(\d+))?(?:(alpha|beta|rc|a|b)(\d+))?(?=-|$)') { if ($Matches[5]) { [int]$Matches[5] } else { 0 } } else { 0 }
            }; Descending = $true }, `
            @{ Expression = { if ($_ -is [System.IO.FileSystemInfo]) { $_.Name } else { [string]$_ } }; Descending = $true }
    )
}

function ConvertTo-NormalizedCliArgs {
    param([object[]]$RawArgs)
    $out = New-Object System.Collections.Generic.List[string]
    if ($null -eq $RawArgs) { return ,$out.ToArray() }
    foreach ($item in $RawArgs) {
        if ($item -is [System.Array]) {
            $joined = ($item | ForEach-Object { [string]$_ }) -join ','
            $out.Add($joined)
        } else {
            $out.Add([string]$item)
        }
    }
    return ,$out.ToArray()
}

function Quote-WindowsArg {
    param([AllowEmptyString()][string]$Value)
    if ($Value.Length -eq 0) { return '""' }
    if ($Value -notmatch '[\s"]') { return $Value }
    $escaped = [regex]::Replace($Value, '(\\*)"', '$1$1\"')
    $escaped = [regex]::Replace($escaped, '(\\+)$', '$1$1')
    return '"' + $escaped + '"'
}

$exePath = $null
$launcherArgs = @()

# 1. 优先探测用户态独立 uv Python 3.14（先按补丁号降序，同补丁号下正式版高于 rc、beta、alpha 预发布版）与常见官方安装位置
$directCandidates = @()
if ($env:APPDATA) {
    $uvRoot = Join-Path $env:APPDATA "uv\python"
    if (Test-Path -LiteralPath $uvRoot -PathType Container) {
        $uvDirs = Get-ChildItem -LiteralPath $uvRoot -Directory -Filter "cpython-3.14*" -ErrorAction SilentlyContinue
        $directCandidates += (Sort-UvPythonDirectories $uvDirs) | ForEach-Object { Join-Path $_.FullName "python.exe" }
    }
}
if ($env:LOCALAPPDATA) {
    $directCandidates += @(
        (Join-Path $env:LOCALAPPDATA "Programs\Python\Python314\python.exe"),
        (Join-Path $env:LOCALAPPDATA "uv\python\cpython-3.14-windows-x86_64-none\python.exe")
    )
}
$directCandidates += "C:\Program Files\Python314\python.exe"

foreach ($cand in $directCandidates) {
    if (Test-Python314 $cand) {
        $exePath = $cand
        break
    }
}

# 2. 检查 PATH 中的 python3.14.exe 与 python.exe（跳过 WindowsApps 商店存根与当前工作目录 CWD 防二进制劫持）
$cwdNorm = ([System.IO.Path]::GetFullPath((Get-Location).ProviderPath)).TrimEnd('\', '/').ToLowerInvariant()
if (-not $exePath) {
    foreach ($name in @("python3.14.exe", "python.exe")) {
        $cmds = Get-Command $name -CommandType Application -All -ErrorAction SilentlyContinue |
            Where-Object {
                if ($_.Source -like "*\Microsoft\WindowsApps\*") { return $false }
                $srcDir = ([System.IO.Path]::GetDirectoryName([System.IO.Path]::GetFullPath($_.Source))).TrimEnd('\', '/').ToLowerInvariant()
                return ($srcDir -ne $cwdNorm)
            }
        foreach ($cmdInfo in $cmds) {
            if (Test-Python314 $cmdInfo.Source) {
                $exePath = $cmdInfo.Source
                break
            }
        }
        if ($exePath) { break }
    }
}

# 3. 备选检查 py.exe -3.14（同样跳过当前工作目录 CWD）
if (-not $exePath) {
    $pyCmd = Get-Command "py.exe" -CommandType Application -All -ErrorAction SilentlyContinue |
        Where-Object {
            $srcDir = ([System.IO.Path]::GetDirectoryName([System.IO.Path]::GetFullPath($_.Source))).TrimEnd('\', '/').ToLowerInvariant()
            return ($srcDir -ne $cwdNorm)
        } |
        Select-Object -First 1
    if ($pyCmd -and (Test-Python314 $pyCmd.Source @("-3.14"))) {
        $exePath = $pyCmd.Source
        $launcherArgs = @("-3.14")
    }
}

if (-not $exePath) {
    Write-Error ('[!] 错误：未找到可执行的 Python 3.14+。请运行 uv python install 3.14 或安装官方 Python 3.14。' + [Environment]::NewLine +
        '[!] Error: Python 3.14+ not found. Run uv python install 3.14 or install Python 3.14.') -ErrorAction Continue
    exit 1
}

$normalizedArgs = ConvertTo-NormalizedCliArgs $args
$fullArgs = @($launcherArgs) + @('-B', '-X', 'utf8', "$PSScriptRoot\install.py") + @($normalizedArgs)
$nonInteractiveFlags = @(
    '--yes', '--dry-run', '--help', '-h',
    '--probe-apps', '--audit-upgrade', '--full-scan', '--verify-charter', '--export-panorama'
)
$isNonInteractiveCall = $false
foreach ($a in $normalizedArgs) {
    if ($nonInteractiveFlags -contains ([string]$a)) {
        $isNonInteractiveCall = $true
        break
    }
}
# 仅在未重定向且需等待人工输入 y/N 确认时继承控制台；其余调用一律重定向并立即关闭 StandardInput 防止子进程挂起。
$inheritConsole = (-not [Console]::IsInputRedirected) -and (-not [Console]::IsOutputRedirected) -and (-not $isNonInteractiveCall)
$installerExitCode = 1
$proc = [System.Diagnostics.Process]::new()
try {
    $proc.StartInfo.FileName = $exePath
    $proc.StartInfo.Arguments = ($fullArgs | ForEach-Object { Quote-WindowsArg ([string]$_) }) -join ' '
    $proc.StartInfo.UseShellExecute = $false
    if ($inheritConsole) {
        $proc.StartInfo.RedirectStandardOutput = $false
        $proc.StartInfo.RedirectStandardError = $false
        $null = $proc.Start()
        $proc.WaitForExit()
    } else {
        $proc.StartInfo.RedirectStandardInput = $true
        $proc.StartInfo.RedirectStandardOutput = $true
        $proc.StartInfo.RedirectStandardError = $true
        $proc.StartInfo.StandardOutputEncoding = [System.Text.UTF8Encoding]::new($false)
        $proc.StartInfo.StandardErrorEncoding = [System.Text.UTF8Encoding]::new($false)
        $null = $proc.Start()
        $proc.StandardInput.Close()
        $stderrTask = $proc.StandardError.ReadToEndAsync()
        $stdoutText = $proc.StandardOutput.ReadToEnd()
        $proc.WaitForExit()
        $stderrText = $stderrTask.GetAwaiter().GetResult()
        if ($stderrText.Length -gt 0) {
            [Console]::Error.Write($stderrText)
        }
        if ($stdoutText.Length -gt 0) {
            Write-Output $stdoutText.TrimEnd("`r", "`n")
        }
    }
    $installerExitCode = $proc.ExitCode
} catch {
    Write-Error "[!] 无法启动 Python 3.14 安装器：$($_.Exception.Message)" -ErrorAction Continue
    $installerExitCode = 1
} finally {
    $proc.Dispose()
}
exit $installerExitCode
