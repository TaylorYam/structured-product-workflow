# 把備援核對打包成不必安裝的執行檔資料夾，並發佈到公槽（#612，ADR 0035）。
# 用法（在專案資料夾）：powershell -ExecutionPolicy Bypass -File scripts\build_backup.ps1
# 產物在 dist\<Name>\（不進 Git）。給了發佈資料夾（-PublishTo，或環境變數 SPW_BACKUP_PUBLISH_DIR）時，
# 打包完新增一個版本資料夾到那裡並切換（sp_workflow.backup_release），作業人員雙擊那裡的 FCN備援核對.cmd。
# 只從 main 發佈：打包的 commit 要等於 origin/main 最新的 commit（發佈前 git fetch），否則只打包、不發佈。
# 退回上一版：-UseVersion <版本資料夾名稱>（不打包，只切換）。
# 試驗視窗（第一步）：-Entry src\sp_workflow\backup_pilot.py -Name FCN備援試驗（只打包、不發佈）。
param(
    [string]$Entry = 'src\sp_workflow\backup_package.py',
    [string]$Name = 'FCN備援核對',
    [string]$PublishTo = $env:SPW_BACKUP_PUBLISH_DIR,  # 公槽上的發佈資料夾；不寫死在程式裡
    [switch]$NoPublish,  # 只打包，不發佈
    [string]$UseVersion,  # 不打包，把公槽切換到這個版本（退回）
    [switch]$Clean  # 重建打包用的虛擬環境
)
$ErrorActionPreference = 'Stop'
$repo = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
Set-Location -LiteralPath $repo
try {
    # 打包用的虛擬環境放 build\ 底下（不進 Git），和正式安裝的 .venv 分開，打包時不用關掉 FCN Workflow
    $venv = Join-Path $repo 'build\backup-venv'
    $python = Join-Path $venv 'Scripts\python.exe'
    $fresh = $Clean -or -not (Test-Path -LiteralPath $python)
    if ($fresh) {
        $pythonCommand = Get-Command py -ErrorAction SilentlyContinue
        if ($pythonCommand) { $pythonExe = $pythonCommand.Source; $pythonArgs = @('-3') }
        else { $pythonExe = (Get-Command python -ErrorAction Stop).Source; $pythonArgs = @() }
        & $pythonExe @pythonArgs -c "import sys, tkinter; assert sys.version_info >= (3,11), 'Python 3.11 or later required'"
        if ($LASTEXITCODE -ne 0) { throw '需要 Python 3.11 以上及 Tcl/Tk。' }
        & $pythonExe @pythonArgs -m venv --clear $venv
        if ($LASTEXITCODE -ne 0) { throw '無法建立打包用的虛擬環境。' }
    }
    # 套件與 PyInstaller 的版本都鎖在 constraints.txt；PyInstaller 只在 dev 相依套件。
    # 退回（-UseVersion）只切換版本：虛擬環境已經有了就不重裝（editable 安裝，讀的是專案的原始碼）。
    if ($fresh -or -not $UseVersion) {
        & $python -m pip install --quiet --disable-pip-version-check -c constraints.txt -e '.[dev]'
        if ($LASTEXITCODE -ne 0) { throw '套件安裝失敗。' }
    }

    $release = $Entry -eq 'src\sp_workflow\backup_package.py'  # 只有備援入口會發佈（試驗視窗不發佈）
    if ($UseVersion) {
        if (-not $PublishTo) { throw '要給發佈資料夾（-PublishTo 或環境變數 SPW_BACKUP_PUBLISH_DIR）。' }
        & $python -m sp_workflow.backup_release use $UseVersion --to $PublishTo
        # 結束碼同發佈：1 沒換、2 已換但啟動檔沒寫好、3 不確定（backup_release 的說明）
        if ($LASTEXITCODE -eq 1) { Write-Host '沒有切換（原因見上面；公槽上的目前版本沒有換）。' -ForegroundColor Yellow }
        elseif ($LASTEXITCODE -eq 2) { Write-Host '已切換版本，但有步驟沒做完（原因見上面）。' -ForegroundColor Yellow }
        elseif ($LASTEXITCODE -ne 0) { Write-Host '切換沒有完成、不確定做到哪裡（原因見上面）；用 list 確認公槽上的目前版本。' -ForegroundColor Yellow }
        exit $LASTEXITCODE
    }

    # 版本資訊：commit、有沒有未 commit 的修改、打包時間；視窗標題與核對紀錄用這一份。
    # 版本資料夾名稱 = 打包時間＋短 commit（名稱排序就是時間順序）。有未 commit 的修改時不發佈。
    $commit = 'unknown'; $sha = ''; $dirty = $false
    if (Get-Command git -ErrorAction SilentlyContinue) {
        $head = (& git log -1 --format=%H 2>$null | Out-String).Trim()
        if ($LASTEXITCODE -eq 0 -and $head) {
            $sha = $head
            $commit = $head.Substring(0, 7)
            if ((& git status --porcelain --untracked-files=no | Out-String).Trim()) { $dirty = $true }
        }
    }
    $now = Get-Date
    $version = $now.ToString('yyyyMMdd-HHmmss') + '-' + $commit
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
    $json = @{ version = $version; commit = $commit; sha = $sha; dirty = $dirty; built = $now.ToString('yyyy-MM-dd HH:mm') } | ConvertTo-Json -Compress
    [IO.File]::WriteAllText($info, $json, (New-Object Text.UTF8Encoding $false))

    $dist = Join-Path $repo 'dist'
    # --hidden-import：PyInstaller 看不到的模組（#632），要和 sp_workflow.backup_package 的 HIDDEN_IMPORTS 一致（測試會比對）。
    # win32timezone：寄信草稿把日期寫進 Excel 時 pywin32 才載入它，漏了建草稿就失敗。
    & $python -m PyInstaller --noconfirm --clean --onedir --windowed `
        --name $Name `
        --hidden-import win32timezone `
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
    if ($release) {
        # 打包的執行檔自己載入一次 HIDDEN_IMPORTS（#632）；少了模組就停下，不發佈。執行檔沒有主控台，只看結束碼。
        $smoke = Start-Process -FilePath (Join-Path $out ($Name + '.exe')) -ArgumentList '--check-imports' -Wait -PassThru
        if ($smoke.ExitCode -ne 0) {
            throw '打包的執行檔少了模組（建立 Outlook 草稿會失敗）。檢查本指令的 --hidden-import 與 sp_workflow.backup_package 的 HIDDEN_IMPORTS。'
        }
    }
    $size = (Get-ChildItem -LiteralPath $out -Recurse -File | Measure-Object -Property Length -Sum).Sum
    Write-Host ''
    $mark = ''
    if ($dirty) { $mark = '，有未 commit 的修改' }
    Write-Host ('打包完成（' + $version + $mark + '）：' + $out)
    Write-Host ('大小 {0:N0} MB。' -f ($size / 1MB))
    if (-not $release -or $NoPublish) {
        Write-Host ('沒有發佈；要試用就雙擊 ' + $Name + '.exe。')
    } elseif (-not $PublishTo) {
        Write-Host '沒有給發佈資料夾，只打包。要發佈到公槽：加 -PublishTo <公槽上的發佈資料夾>，或把它設成環境變數 SPW_BACKUP_PUBLISH_DIR。'
    } else {
        # 只從 main 發佈：backup_release 先 git fetch origin main，打包的 commit 要等於 origin/main
        & $python -m sp_workflow.backup_release publish $out --to $PublishTo --repo $repo
        $code = $LASTEXITCODE
        if ($code -eq 1) { Write-Host '只打包、沒有發佈（原因見上面；公槽上的目前版本沒有換）。' -ForegroundColor Yellow }
        elseif ($code -eq 2) { Write-Host '已發佈並切換到新版本，但之後的步驟沒做完（原因見上面）。' -ForegroundColor Yellow }
        elseif ($code -ne 0) { Write-Host '發佈沒有完成、不確定做到哪裡（原因見上面）；用 list 確認公槽上的目前版本。' -ForegroundColor Yellow }
        if ($code -ne 0) { exit $code }
    }
} catch {
    Write-Host ''
    Write-Host ('打包失敗：' + $_.Exception.Message) -ForegroundColor Red
    exit 1
}
