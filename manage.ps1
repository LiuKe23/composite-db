param(
    [ValidateSet('Install','Configure','Database','Initialize','DemoData','Check','Start','Stop','Status')]
    [string]$Action = 'Check',
    [string]$Python = '',
    [ValidateRange(1024,65535)][int]$Port = 5000
)
$ErrorActionPreference = 'Stop'
$env:PYTHONIOENCODING = 'utf-8'
$env:PYTHONUTF8 = '1'
$projectRoot = $PSScriptRoot
$venvPython = Join-Path $projectRoot '.venv/Scripts/python.exe'
Push-Location -LiteralPath $projectRoot
try {
    if ($Action -eq 'Install') {
        if (-not (Test-Path -LiteralPath $venvPython)) {
            if ($Python) { $candidatePython = $Python }
            else {
                $candidatePython = & py -3.10 -c 'import sys; print(sys.executable)'
                if ($LASTEXITCODE -ne 0) { throw '未找到 Python 3.10，请用 -Python 指定其完整路径。' }
            }
            & $candidatePython -c 'import sys; sys.exit(0 if sys.version_info[:2] == (3,10) else 1)'
            if ($LASTEXITCODE -ne 0) { throw '本次交付要求 Python 3.10。' }
            & $candidatePython -m venv (Join-Path $projectRoot '.venv')
            if ($LASTEXITCODE -ne 0) { throw '无法创建独立虚拟环境，请检查目录权限。' }
        }
        & $venvPython -c 'import sys; sys.exit(0 if sys.version_info[:2] == (3,10) else 1)'
        if ($LASTEXITCODE -ne 0) { throw '已有虚拟环境不是 Python 3.10，未覆盖。' }
        & $venvPython -m pip install --disable-pip-version-check -r requirements.lock.txt
        if ($LASTEXITCODE -ne 0) { throw '依赖安装失败，请检查网络及镜像配置后重试 Install。' }
        & $venvPython -m pip check
        if ($LASTEXITCODE -ne 0) { throw '依赖校验失败。' }
        Write-Host '安装完成。下一步依次执行 Configure、Database、Initialize、DemoData、Start。'
    } else {
        if (-not (Test-Path -LiteralPath $venvPython)) { throw '请先执行 Install。' }
        $command = $Action.ToLowerInvariant()
        if ($Action -eq 'DemoData') { $command = 'demo-data' }
        & $venvPython (Join-Path $projectRoot 'scripts/delivery_windows.py') $command --port $Port
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    }
} catch {
    Write-Host ('操作未完成：' + $_.Exception.Message) -ForegroundColor Red
    exit 1
} finally { Pop-Location }
