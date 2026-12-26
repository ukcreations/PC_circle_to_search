$ErrorActionPreference = 'Stop'

Add-Type -AssemblyName System.Runtime.WindowsRuntime
[Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime] | Out-Null
[Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime] | Out-Null
[Windows.Graphics.Imaging.SoftwareBitmap, Windows.Graphics.Imaging, ContentType=WindowsRuntime] | Out-Null
[Windows.Storage.Streams.InMemoryRandomAccessStream, Windows.Storage.Streams, ContentType=WindowsRuntime] | Out-Null
[Windows.Storage.Streams.DataWriter, Windows.Storage.Streams, ContentType=WindowsRuntime] | Out-Null

$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]

function Await-Async($WinRtTask, $ResultType) {
    $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
    $netTask = $asTask.Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    $netTask.Result
}

$b64 = [Console]::In.ReadToEnd().Trim()
if ([string]::IsNullOrEmpty($b64)) {
    exit 0
}
$bytes = [Convert]::FromBase64String($b64)

$stream = New-Object Windows.Storage.Streams.InMemoryRandomAccessStream
$writer = New-Object Windows.Storage.Streams.DataWriter($stream)
try {
    $writer.WriteBytes($bytes)
    $storeTask = $writer.StoreAsync()
    $storeOp = $asTaskGeneric.MakeGenericMethod([uint32]).Invoke($null, @($storeTask))
    $storeOp.Wait(-1) | Out-Null
    $writer.DetachStream() | Out-Null
    $stream.Seek(0)

    $decoder = Await-Async ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
    $bitmap = Await-Async ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
    if ($null -eq $engine) {
        $lang = New-Object Windows.Globalization.Language("en-US")
        $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($lang)
    }
    if ($null -eq $engine) {
        throw "No Windows OCR language pack available."
    }
    $result = Await-Async ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])

    $linesOut = @()
    foreach ($line in $result.Lines) {
        $wordsOut = @()
        foreach ($word in $line.Words) {
            $rect = $word.BoundingRect
            $wordsOut += [ordered]@{
                text = [string]$word.Text
                x    = [double]$rect.X
                y    = [double]$rect.Y
                w    = [double]$rect.Width
                h    = [double]$rect.Height
            }
        }
        if ($wordsOut.Count -gt 0) {
            $linesOut += [ordered]@{
                text  = [string]$line.Text
                words = $wordsOut
            }
        }
    }

    $payload = [ordered]@{
        raw_text = [string]$result.Text
        lines    = $linesOut
    }

    [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
    Write-Output ($payload | ConvertTo-Json -Depth 6 -Compress)
} finally {
    $writer.Dispose()
    $stream.Dispose()
}
