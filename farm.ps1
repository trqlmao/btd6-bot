# Starts the farming bot from this checkout, without installing it.
#   .\farm.ps1                 interactive menu
#   .\farm.ps1 run --hours 1   farm with the saved settings
param([Parameter(ValueFromRemainingArguments)]$Rest)

$env:PYTHONPATH = Join-Path $PSScriptRoot 'src'
# Skip the Microsoft Store stub that Windows puts on PATH as "python".
$python = Get-Command python, py -ErrorAction Ignore |
    Where-Object Source -NotMatch 'WindowsApps' |
    Select-Object -First 1 -ExpandProperty Source
if (-not $python) {
    $python = Get-ChildItem (Join-Path $env:LOCALAPPDATA 'Programs\Python\Python3*\python.exe') -ErrorAction Ignore |
        Sort-Object FullName -Descending | Select-Object -First 1 -ExpandProperty FullName
}
if (-not $python) { throw 'Python 3.11+ not found. Install it from python.org.' }
& $python -m btd6_farm @Rest
