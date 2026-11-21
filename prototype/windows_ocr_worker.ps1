# UTF-8 JSON-lines bridge to the built-in Windows OCR engine. No network access.
$ErrorActionPreference = 'Stop'
[Console]::InputEncoding = New-Object System.Text.UTF8Encoding($false)
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.SoftwareBitmap, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
$null = [Windows.Storage.Streams.IRandomAccessStreamWithContentType, Windows.Storage.Streams, ContentType=WindowsRuntime]
$asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1
} | Select-Object -First 1
function Await-WinRT($operation, $resultType) {
    $task = $asTask.MakeGenericMethod($resultType).Invoke($null, @($operation))
    $task.Wait()
    return $task.Result
}
function Send-Json($value) {
    [Console]::WriteLine(($value | ConvertTo-Json -Compress -Depth 8))
}
try {
    $languages = @([Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages | ForEach-Object { $_.LanguageTag })
    $language = New-Object Windows.Globalization.Language('zh-Hans-CN')
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($language)
    if ($null -eq $engine) { throw 'Chinese OCR language is not installed.' }
    Send-Json @{ kind='ready'; languages=$languages; language=$engine.RecognizerLanguage.LanguageTag }
} catch {
    Send-Json @{ kind='error'; error='ocr_unavailable'; detail=$_.Exception.Message }
    exit 1
}
while ($null -ne ($line = [Console]::ReadLine())) {
    $request = $null
    $stream = $null
    $bitmap = $null
    $reply = $null
    try {
        $request = $line | ConvertFrom-Json
        if ($request.action -eq 'close') { break }
        $file = Await-WinRT ([Windows.Storage.StorageFile]::GetFileFromPathAsync([string]$request.path)) ([Windows.Storage.StorageFile])
        $stream = Await-WinRT ($file.OpenReadAsync()) ([Windows.Storage.Streams.IRandomAccessStreamWithContentType])
        $decoder = Await-WinRT ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
        $bitmap = Await-WinRT ($decoder.GetSoftwareBitmapAsync([Windows.Graphics.Imaging.BitmapPixelFormat]::Bgra8, [Windows.Graphics.Imaging.BitmapAlphaMode]::Premultiplied)) ([Windows.Graphics.Imaging.SoftwareBitmap])
        $result = Await-WinRT ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
        $lines = @($result.Lines | ForEach-Object { $_.Text })
        $details = @($result.Lines | ForEach-Object {
            $recognizedLine = $_
            $boxes = @($recognizedLine.Words | ForEach-Object {
                $rect = $_.BoundingRect
                [pscustomobject]@{ text=$_.Text; x=[double]$rect.X; y=[double]$rect.Y; width=[double]$rect.Width; height=[double]$rect.Height;
                    right=[double]($rect.X+$rect.Width); bottom=[double]($rect.Y+$rect.Height) }
            })
            if ($boxes.Count -gt 0) {
                $left = ($boxes | Measure-Object -Property x -Minimum).Minimum
                $top = ($boxes | Measure-Object -Property y -Minimum).Minimum
                $right = ($boxes | Measure-Object -Property right -Maximum).Maximum
                $bottom = ($boxes | Measure-Object -Property bottom -Maximum).Maximum
                @{ text=$recognizedLine.Text; box=@($left,$top,($right-$left),($bottom-$top)); words=$boxes }
            }
        })
        $reply = @{ kind='result'; id=$request.id; text=$result.Text; lines=$lines; line_details=$details;
            image_width=$bitmap.PixelWidth; image_height=$bitmap.PixelHeight; confidence=$null }
    } catch {
        $reply = @{ kind='error'; id=$request.id; error='recognition_failed'; detail=$_.Exception.Message }
    } finally {
        if ($null -ne $bitmap) { $bitmap.Dispose() }
        if ($null -ne $stream) { $stream.Dispose() }
    }
    Send-Json $reply
}
