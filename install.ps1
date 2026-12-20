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
        $process.StartInfo.RedirectStandardOutput = $true
        $process.StartInfo.RedirectStandardError = $true
        $null = $process.Start()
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

$exePath = $null
$launcherArgs = @()

# 1. 优先探测用户态独立 uv Python 3.14 与常见官方安装位置
$directCandidates = @()
if ($env:APPDATA) {
    $uvRoot = Join-Path $env:APPDATA "uv\python"
    if (Test-Path -LiteralPath $uvRoot -PathType Container) {
        $directCandidates += Get-ChildItem -LiteralPath $uvRoot -Directory -Filter "cpython-3.14*" -ErrorAction SilentlyContinue |
            Sort-Object `
                @{ Expression = { if ($_.Name -match '^cpython-(\d+\.\d+(?:\.\d+)?)') { [version]$Matches[1] } else { [version]'0.0' } }; Descending = $true }, `
                @{ Expression = 'Name'; Descending = $true } |
            ForEach-Object { Join-Path $_.FullName "python.exe" }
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

# 2. 检查 PATH 中的 python.exe / python3.14.exe（跳过 WindowsApps 商店存根）
if (-not $exePath) {
    foreach ($name in @("python3.14.exe", "python.exe")) {
        $cmds = Get-Command $name -CommandType Application -All -ErrorAction SilentlyContinue |
            Where-Object { $_.Source -notlike "*\Microsoft\WindowsApps\*" }
        foreach ($cmdInfo in $cmds) {
            if (Test-Python314 $cmdInfo.Source) {
                $exePath = $cmdInfo.Source
                break
            }
        }
        if ($exePath) { break }
    }
}

# 3. 备选检查 py.exe -3.14
if (-not $exePath) {
    $pyCmd = Get-Command "py.exe" -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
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

function Quote-WindowsArg {
    param([AllowEmptyString()][string]$Value)
    if ($Value.Length -eq 0) { return '""' }
    if ($Value -notmatch '[\s"]') { return $Value }
    $escaped = [regex]::Replace($Value, '(\\*)"', '$1$1\"')
    $escaped = [regex]::Replace($escaped, '(\\+)$', '$1$1')
    return '"' + $escaped + '"'
}

$fullArgs = @($launcherArgs) + @('-B', '-X', 'utf8', "$PSScriptRoot\install.py") + @($args)
$jsonOutputFlags = @(
    '--probe-apps', '--audit-upgrade', '--full-scan', '--verify-charter', '--export-panorama'
)
$capturesJsonOutput = $false
foreach ($a in $args) {
    if ($jsonOutputFlags -contains ([string]$a)) {
        $capturesJsonOutput = $true
        break
    }
}
# 仅输出 JSON 的子命令截获标准输出；安装与预演在交互终端中直接继承控制台，实时显示进度。
$inheritConsole = (-not [Console]::IsInputRedirected) -and (-not [Console]::IsOutputRedirected) -and (-not $capturesJsonOutput)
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
