$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
python app/automate.py --interval 60
