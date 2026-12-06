param([switch]$Production,[switch]$Login)
$ErrorActionPreference='Stop'
$pulseRoot=Split-Path $PSScriptRoot -Parent
$pulseRuntime=Join-Path $env:USERPROFILE '.cache/codex-runtimes/codex-primary-runtime/dependencies'
$pulsePython=Join-Path $pulseRuntime 'python/python.exe'
$pulseNode=Join-Path $pulseRuntime 'node/bin/node.exe'
if(-not(Test-Path -LiteralPath $pulsePython)){$pulsePython=(Get-Command python -ErrorAction Stop).Source}
if(-not(Test-Path -LiteralPath $pulseNode)){$pulseNode=(Get-Command node -ErrorAction Stop).Source}
$pulseNpm=Join-Path $pulseRoot '.deps/vercel-cli/node_modules/vercel/dist/index.js'
$pulseInstalledCli=Join-Path $env:LOCALAPPDATA 'Vercel/runtime/node_modules/vercel/dist/index.js'
if(Test-Path -LiteralPath $pulseInstalledCli){$pulseNpm=$pulseInstalledCli}
if(-not(Test-Path -LiteralPath $pulseNpm)){throw 'Install Vercel CLI using the command in DEPLOYMENT.md.'}
if($Login){& $pulseNode $pulseNpm login;if($LASTEXITCODE -ne 0){throw 'Vercel sign-in did not finish'};return}
& $pulsePython (Join-Path $PSScriptRoot 'build_vercel.py')
if($LASTEXITCODE -ne 0){throw 'Deployment package could not be built'}
$pulseDeploy=Join-Path $pulseRoot 'deploy-source'
if($Production){& $pulseNode $pulseNpm deploy --cwd $pulseDeploy --prod --yes}
else{& $pulseNode $pulseNpm deploy --cwd $pulseDeploy --yes}
if($LASTEXITCODE -ne 0){throw 'Deployment did not finish. Fix the reported Vercel issue and rerun this script.'}
