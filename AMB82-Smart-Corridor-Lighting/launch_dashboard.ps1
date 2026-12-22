param([switch]$Simulate, [string]$SerialPort = '')
$projectDir = $PSScriptRoot
Set-Location -LiteralPath $projectDir
if (-not (Test-Path -LiteralPath "$projectDir/.venv/Scripts/python.exe")) {
    py -3 -m venv "$projectDir/.venv"
    if ($LASTEXITCODE -ne 0) { throw "Python 3 is required." }
}
& "$projectDir/.venv/Scripts/python.exe" -c "import paho.mqtt.client, serial"
if ($LASTEXITCODE -ne 0) {
    & "$projectDir/.venv/Scripts/python.exe" -m pip install -r "$projectDir/requirements.txt"
    if ($LASTEXITCODE -ne 0) { throw "Dependency installation failed." }
}
$dashboardArgs = @("$projectDir/server/app.py")
if ($Simulate -and $SerialPort) { throw "Choose simulation or a Serial port." }
if ($Simulate) { $dashboardArgs += "--simulate" }
if ($SerialPort) { $dashboardArgs += @("--serial-port", $SerialPort) }
& "$projectDir/.venv/Scripts/python.exe" @dashboardArgs

