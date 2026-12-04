@echo off
rem One-click release of the backup check for the maintainer (structured-product-workflow #676).
rem 1. Refuses when the working tree is not clean (changed or untracked files).
rem 2. Switches to main and runs git pull --ff-only origin main.
rem 3. Runs scripts\build_backup.ps1 (packages, then releases to SPW_BACKUP_PUBLISH_DIR).
rem 4. Shows the exit code and what it means, then pauses.
rem Arguments are passed on to build_backup.ps1, e.g. -NoPublish or -PublishTo "<release folder>".
rem No release folder is written in this file: it comes from SPW_BACKUP_PUBLISH_DIR or -PublishTo.
setlocal
set "result=1"
cd /d "%~dp0.."
if errorlevel 1 goto no_repo
git rev-parse --is-inside-work-tree >nul 2>nul
if errorlevel 1 goto no_repo

if not "%~1"=="" goto check_clean
if not defined SPW_BACKUP_PUBLISH_DIR goto no_target

:check_clean
set "dirty="
for /f "delims=" %%L in ('git status --porcelain') do set "dirty=1"
if defined dirty goto dirty

rem git switch or git pull may replace this very file. cmd reads a batch file line by line from a
rem saved position, so after that it would read the new file at the old position. cmd reads a whole
rem parenthesized block before running it: everything from here to exit /b is one block, with no
rem goto or call back into the file.
(
    echo Switching to main ...
    git switch main
    if errorlevel 1 (
        echo Could not switch to main ^(see the message above^), so nothing was built or released.
        echo If main is checked out in another worktree, run scripts\publish_backup.cmd from that folder.
    ) else (
        echo Pulling the latest main ^(fast-forward only^) ...
        git pull --ff-only origin main
        if errorlevel 1 (
            echo git pull --ff-only failed ^(see the message above^), so nothing was built or released.
            echo For example there is no network, or local main has commits that are not on origin/main.
        ) else (
            echo Running scripts\build_backup.ps1 %* ...
            powershell.exe -NoProfile -ExecutionPolicy Bypass -File "scripts\build_backup.ps1" %*
            call set "result=%%errorlevel%%"
        )
    )
    setlocal EnableDelayedExpansion
    echo.
    echo Exit code !result!.
    if "!result!"=="0" echo 0 = finished: released and switched, or built only when no release was asked for ^(see above^).
    if "!result!"=="1" echo 1 = not released or not switched ^(see above^); the current version did not change.
    if "!result!"=="2" echo 2 = switched to the new version, but a later step did not finish ^(see above^).
    if "!result!"=="3" echo 3 = not sure how far it got; check the current version with: build\backup-venv\Scripts\python.exe -m sp_workflow.backup_release list --to "<release folder>"
    set "known="
    for %%C in (0 1 2 3) do if "!result!"=="%%C" set "known=1"
    if not defined known echo Unexpected exit code; treat it as 3 and check the current version with list ^(see above^).
    echo.
    pause
    exit /b !result!
)

:no_repo
echo This file must stay in the scripts folder of the git project folder.
echo Nothing was pulled, built or released.
goto done

:no_target
echo SPW_BACKUP_PUBLISH_DIR is not set, so nothing was pulled, built or released.
echo Set it once as your user environment variable, then open a new window:
echo     setx SPW_BACKUP_PUBLISH_DIR "<release folder on the shared drive>"
echo Or give the release folder each time:
echo     scripts\publish_backup.cmd -PublishTo "<release folder>"
echo To build only, without releasing:
echo     scripts\publish_backup.cmd -NoPublish
goto done

:dirty
echo The working tree is not clean, so nothing was pulled, built or released:
git status --short
echo Commit, move or remove these changes first, then run this file again.
goto done

:done
echo.
pause
exit /b %result%
