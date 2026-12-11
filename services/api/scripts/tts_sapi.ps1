param(
    [Parameter(Mandatory=$true)][string]$ManifestPath,
    [Parameter(Mandatory=$true)][string]$OutDir
)

# System.Speech TTS -> WAV fragments (Microsoft Irina, ru-RU).

Add-Type -AssemblyName System.Speech
$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
$synth.SelectVoice("Microsoft Irina Desktop")
$synth.Rate = 0

$items = Get-Content -Path $ManifestPath -Encoding UTF8 | ConvertFrom-Json
foreach ($item in $items) {
    $out = Join-Path $OutDir ($item.id + ".wav")
    $synth.SetOutputToWaveFile($out)
    $synth.Speak($item.text)
    $synth.SetOutputToNull()
    Write-Host ("tts ok: " + $item.id)
}
$synth.Dispose()
