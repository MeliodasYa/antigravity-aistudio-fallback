param(
    [string]$TargetDir = (Join-Path $env:USERPROFILE ".gemini\config\plugins\aistudio-fallback"),
    [string]$PythonExe = ""
)

$ErrorActionPreference = "Stop"

$sourceDir = (Resolve-Path (Split-Path -Parent $MyInvocation.MyCommand.Path)).Path
$targetFull = [System.IO.Path]::GetFullPath($TargetDir)

function Resolve-Python3 {
    param([string]$Preferred)
    if ($Preferred -and (Test-Path $Preferred)) {
        return (Resolve-Path $Preferred).Path
    }

    $candidates = @()
    foreach ($cmdName in @("python", "python3")) {
        $cmd = Get-Command $cmdName -ErrorAction SilentlyContinue
        if ($cmd -and $cmd.Source -and ($cmd.Source -notlike "*\WindowsApps\*")) {
            $candidates += $cmd.Source
        }
    }

    $pyLauncher = Get-Command "py" -ErrorAction SilentlyContinue
    if ($pyLauncher) {
        try {
            $pyPath = & py -3 -c "import sys; print(sys.executable)" 2>$null
            if ($pyPath -and (Test-Path $pyPath.Trim())) {
                $candidates += $pyPath.Trim()
            }
        } catch {}
    }

    $searchRoots = @(
        (Join-Path $env:LOCALAPPDATA "Programs\Python"),
        "C:\Program Files",
        "C:\"
    )
    foreach ($root in $searchRoots) {
        if ($root -and (Test-Path $root)) {
            Get-ChildItem -Path $root -Directory -Filter "Python3*" -ErrorAction SilentlyContinue |
                Sort-Object Name -Descending |
                ForEach-Object {
                    $exe = Join-Path $_.FullName "python.exe"
                    if (Test-Path $exe) { $candidates += $exe }
                }
        }
    }

    foreach ($cand in ($candidates | Select-Object -Unique)) {
        try {
            $ver = & $cand -c "import sys; print(sys.version_info[0])" 2>$null
            if ($ver -and $ver.Trim() -eq "3") {
                return $cand
            }
        } catch {}
    }

    return "python"
}

function Copy-PluginFiles {
    param([string]$Src, [string]$Dst)

    $skipDirs = @(".git", "data", "node_modules", "__pycache__")
    $skipExts = @(".pyc", ".pyo", ".zip")

    New-Item -ItemType Directory -Path $Dst -Force | Out-Null

    Get-ChildItem -Path $Src -Force | ForEach-Object {
        $item = $_
        if ($item.PSIsContainer) {
            if ($skipDirs -contains $item.Name) { return }
            Copy-PluginFiles -Src $item.FullName -Dst (Join-Path $Dst $item.Name)
        } else {
            if ($skipExts -contains $item.Extension.ToLowerInvariant()) { return }
            Copy-Item -Path $item.FullName -Destination (Join-Path $Dst $item.Name) -Force
        }
    }
}

$sameDir = $sourceDir.TrimEnd('\').Equals($targetFull.TrimEnd('\'), [System.StringComparison]::OrdinalIgnoreCase)
if (-not $sameDir) {
    Write-Host "正在安装插件到: $targetFull"
    Copy-PluginFiles -Src $sourceDir -Dst $targetFull
} else {
    Write-Host "源目录与目标目录一致，跳过文件复制，仅更新本机运行配置..."
}

$resolvedPython = Resolve-Python3 -Preferred $PythonExe
Write-Host "检测到 Python 3: $resolvedPython"

$mcpScript = Join-Path $targetFull "scripts\mcp_server.py"
$mcpConfig = [ordered]@{
    mcpServers = [ordered]@{
        "aistudio-fallback" = [ordered]@{
            command = $resolvedPython
            args    = @("-u", $mcpScript, "--data-dir=`${PLUGIN_DATA}")
            env     = [ordered]@{
                PYTHONIOENCODING = "utf-8"
                PYTHONUTF8       = "1"
            }
        }
    }
}

$hookCmd = if ($resolvedPython -match "\s") {
    "`"$resolvedPython`" -u scripts\stop_hook.py"
} else {
    "$resolvedPython -u scripts\stop_hook.py"
}

$hooksConfig = [ordered]@{
    "aistudio-quota-handoff" = [ordered]@{
        Stop = @(
            [ordered]@{
                type    = "command"
                command = $hookCmd
                timeout = 10
            }
        )
    }
}

$utf8NoBom = New-Object System.Text.UTF8Encoding($false)
[System.IO.File]::WriteAllText(
    (Join-Path $targetFull "mcp_config.json"),
    (($mcpConfig | ConvertTo-Json -Depth 6) + "`n"),
    $utf8NoBom
)
[System.IO.File]::WriteAllText(
    (Join-Path $targetFull "hooks.json"),
    (($hooksConfig | ConvertTo-Json -Depth 6) + "`n"),
    $utf8NoBom
)

Write-Host ""
Write-Host "✅ AI Studio Fallback 安装完成！"
Write-Host "   安装目录: $targetFull"
Write-Host "   Python  : $resolvedPython"
Write-Host "   提示    : 请在 Antigravity 的 Customizations 中确认已启用 aistudio-fallback 插件（若已开启可直接使用）。"
