# 把備援核對打包成不必安裝的執行檔資料夾（#612，ADR 0035）。
# 用法（在專案資料夾）：powershell -ExecutionPolicy Bypass -File scripts\build_backup.ps1
# 產物在 dist\<Name>\（不進 Git），整個資料夾複製到公槽；雙擊裡面的 <Name>.exe 執行。
# 第一步只打包試驗視窗（sp_workflow.backup_pilot）；備援入口完成後（#615）改 -Entry 與 -Name。
param(
    [string]$Entry = 'src\sp_workflow\backup_pilot.py',
    [string]$Name = 'FCN備援試驗',
    [switch]$Clean  # 重建打包用的虛擬環境
)
$ErrorActionPreference = 'Stop'
$repo = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
Set-Location -LiteralPath $repo
try {
    # 打包用的虛擬環境放 build\ 底下（不進 Git），和正式安裝的 .venv 分開，打包時不用關掉 FCN Workflow
    $venv = Join-Path $repo 'build\backup-venv'
    $python = Join-Path $venv 'Scripts\python.exe'
    if ($Clean -or -not (Test-Path -LiteralPath $python)) {
        $pythonCommand = Get-Command py -ErrorAction SilentlyContinue
        if ($pythonCommand) { $pythonExe = $pythonCommand.Source; $pythonArgs = @('-3') }
        else { $pythonExe = (Get-Command python -ErrorAction Stop).Source; $pythonArgs = @() }
        & $pythonExe @pythonArgs -c "import sys, tkinter; assert sys.version_info >= (3,11), 'Python 3.11 or later required'"
        if ($LASTEXITCODE -ne 0) { throw '需要 Python 3.11 以上及 Tcl/Tk。' }
        & $pythonExe @pythonArgs -m venv --clear $venv
        if ($LASTEXITCODE -ne 0) { throw '無法建立打包用的虛擬環境。' }
    }
    # 套件與 PyInstaller 的版本都鎖在 constraints.txt；PyInstaller 只在 dev 相依套件
    & $python -m pip install --quiet --disable-pip-version-check -c constraints.txt -e '.[dev]'
    if ($LASTEXITCODE -ne 0) { throw '套件安裝失敗。' }

    # 版本資訊：commit、有沒有未 commit 的修改、打包日期；試驗視窗與核對紀錄顯示這一份
    $commit = 'unknown'
    if (Get-Command git -ErrorAction SilentlyContinue) {
        $head = (& git log -1 --format=%h 2>$null | Out-String).Trim()
        if ($LASTEXITCODE -eq 0 -and $head) {
            $commit = $head
            if ((& git status --porcelain --untracked-files=no | Out-String).Trim()) { $commit += '+未commit修改' }
        }
    }
    $work = Join-Path $repo 'build\pyinstaller'
    $stage = Join-Path $work 'stage'
    if (Test-Path -LiteralPath $stage) { Remove-Item -LiteralPath $stage -Recurse -Force }
    # 設定檔與資料檔只帶 Git 管理的檔案：不帶本機的 *.bak、沒進 Git 的設定檔、Excel 開著時的 ~$*.xlsx 暫存檔。
    # 檔名有中文，git 輸出要用 UTF-8 讀，core.quotePath=false 才不會變成跳脫字元。
    $bundled = @{ 'config' = 'config'; 'src/fcn_checker/assets' = 'fcn_checker\assets'; 'src/sp_workflow/assets' = 'sp_workflow\assets' }
    $previousEncoding = [Console]::OutputEncoding
    [Console]::OutputEncoding = New-Object Text.UTF8Encoding $false
    try {
        foreach ($source in $bundled.Keys) {
            $target = Join-Path $stage $bundled[$source]
            New-Item -ItemType Directory -Path $target -Force | Out-Null
            $files = @(& git -c core.quotePath=false ls-files -- $source)
            if ($LASTEXITCODE -ne 0 -or $files.Count -eq 0) { throw ('找不到 Git 管理的 ' + $source + '（打包要在 git clone 下來的專案資料夾執行）。') }
            foreach ($file in $files) {
                if ($source -eq 'config' -and -not $file.EndsWith('.toml')) { continue }
                Copy-Item -LiteralPath (Join-Path $repo $file) -Destination $target
            }
        }
    } finally {
        [Console]::OutputEncoding = $previousEncoding
    }
    $info = Join-Path $stage 'build_info.json'
    $json = @{ commit = $commit; built = (Get-Date -Format 'yyyy-MM-dd HH:mm') } | ConvertTo-Json -Compress
    [IO.File]::WriteAllText($info, $json, (New-Object Text.UTF8Encoding $false))

    $dist = Join-Path $repo 'dist'
    & $python -m PyInstaller --noconfirm --clean --onedir --windowed `
        --name $Name `
        --icon (Join-Path $repo 'src\fcn_checker\assets\panel.ico') `
        --paths (Join-Path $repo 'src') `
        --distpath $dist --workpath $work --specpath $work `
        --add-data ((Join-Path $stage 'config') + ';config') `
        --add-data ((Join-Path $stage 'fcn_checker\assets') + ';fcn_checker\assets') `
        --add-data ((Join-Path $stage 'sp_workflow\assets') + ';sp_workflow\assets') `
        --add-data ($info + ';.') `
        (Join-Path $repo $Entry)
    if ($LASTEXITCODE -ne 0) { throw 'PyInstaller 打包失敗。' }

    $out = Join-Path $dist $Name
    $size = (Get-ChildItem -LiteralPath $out -Recurse -File | Measure-Object -Property Length -Sum).Sum
    Write-Host ''
    Write-Host ('打包完成（' + $commit + '）：' + $out)
    Write-Host ('大小 {0:N0} MB；把整個資料夾複製到公槽，雙擊 {1}.exe 執行。' -f ($size / 1MB), $Name)
} catch {
    Write-Host ''
    Write-Host ('打包失敗：' + $_.Exception.Message) -ForegroundColor Red
    exit 1
}
