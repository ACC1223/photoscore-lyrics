@echo off
setlocal EnableExtensions DisableDelayedExpansion
chcp 65001 >nul
if not defined LYRIC_OCR_URL set "LYRIC_OCR_URL=http://127.0.0.1:8872"

echo 正在检查 OCR 服务...
powershell.exe -NoLogo -NoProfile -NonInteractive -Command "$ErrorActionPreference='Stop'; try { $url=[uri]$env:LYRIC_OCR_URL; if (-not $url.IsAbsoluteUri -or $url.Scheme -notin 'http','https' -or $url.UserInfo -or $url.Query -or $url.Fragment) { exit 1 }; $headers=@{Accept='application/json'}; if ($env:LYRIC_OCR_TOKEN) { $headers.Authorization='Bearer '+$env:LYRIC_OCR_TOKEN }; $reply=Invoke-RestMethod -UseBasicParsing -Uri ($url.AbsoluteUri.TrimEnd('/')+'/health') -Headers $headers -TimeoutSec 4 -MaximumRedirection 0; if ($reply.status -ceq 'ok' -and ($reply.protocol -is [int] -or $reply.protocol -is [long]) -and $reply.protocol -eq 1) { exit 0 } } catch {}; exit 1"
if errorlevel 1 goto ocr_unavailable

set "client=%~dp0app\PhotoScore-Lyrics.exe"
if not exist "%client%" goto client_missing
if "%~1"=="" (
    start "" "%client%"
) else (
    start "" "%client%" "%~1"
)
exit /b %errorlevel%

:ocr_unavailable
echo OCR 服务未就绪，歌词校订器未启动。
echo 服务地址 "%LYRIC_OCR_URL%"
echo 请先按 README.md 的「OCR 启动」启动服务，待模型加载完成后再运行本文件。
pause
exit /b 1

:client_missing
echo 找不到软件本体。请完整解压发布包，保留 app 文件夹和本启动文件在同一目录。
pause
exit /b 2
