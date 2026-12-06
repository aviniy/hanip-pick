@echo off
setlocal
pushd "%~dp0" || exit /b 1
set "runtimeId="
for /f "delims=" %%H in ('powershell.exe -NoProfile -NonInteractive -Command "$stream=[IO.File]::OpenRead('windows/runtime.zip'); $sha=[Security.Cryptography.SHA256]::Create(); try { [BitConverter]::ToString($sha.ComputeHash($stream)).Replace('-','').Substring(0,16) } finally { $sha.Dispose(); $stream.Dispose() }"') do set "runtimeId=%%H"
if not defined runtimeId goto failed
set "HANIP_RUNTIME=.hanip-runtime\%runtimeId%"
if exist "%HANIP_RUNTIME%\python.exe" goto launch

echo Preparing Hanip Pick for the first launch...
powershell.exe -NoProfile -NonInteractive -Command ^
  "$ErrorActionPreference = 'Stop';" ^
  "$target = [IO.Path]::GetFullPath($env:HANIP_RUNTIME);" ^
  "$cache = [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($target));" ^
  "$stage = [IO.Path]::Combine($cache.FullName, [guid]::NewGuid().ToString());" ^
  "$null = [Reflection.Assembly]::LoadWithPartialName('System.IO.Compression.FileSystem');" ^
  "try {" ^
  "  [IO.Compression.ZipFile]::ExtractToDirectory((Get-Item -LiteralPath 'windows/runtime.zip').FullName, $stage);" ^
  "  try { [IO.Directory]::Move($stage, $target) } catch [IO.IOException] { if (-not [IO.File]::Exists([IO.Path]::Combine($target, 'python.exe'))) { throw } }" ^
  "} finally { if ([IO.Directory]::Exists($stage) -and [IO.Path]::GetDirectoryName([IO.Path]::GetFullPath($stage)) -eq $cache.FullName) { [IO.Directory]::Delete($stage, $true) } }"
if errorlevel 1 goto failed

:launch
if /i "%~1"=="--setup-ai" goto setupAI
"%HANIP_RUNTIME%\python.exe" -X utf8 app.py --open %*
if errorlevel 1 goto failed
popd
exit /b 0

:setupAI
"%HANIP_RUNTIME%\python.exe" -X utf8 -m windows.setup_local_ai
if errorlevel 1 goto failed
"%HANIP_RUNTIME%\python.exe" -X utf8 app.py --open
if errorlevel 1 goto failed
popd
exit /b 0

:failed
echo Hanip Pick could not start. Extract the full project ZIP to a writable folder and try again.
popd
pause
exit /b 1
