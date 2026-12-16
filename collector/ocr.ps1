
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime]
$null = [Windows.Storage.Streams.IRandomAccessStream,Windows.Storage.Streams,ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics.Imaging,ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
$null = [Windows.Globalization.Language,Windows.Globalization,ContentType=WindowsRuntime]
$asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
} | Select-Object -First 1
function Wait-OcrResult($Operation, $Type) {
    $task = $asTask.MakeGenericMethod($Type).Invoke($null, @($Operation))
    $task.GetAwaiter().GetResult()
}
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage([Windows.Globalization.Language]::new('ko'))
$english = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage([Windows.Globalization.Language]::new("en-US"))
if (!$engine -or !$english) { throw 'Windows Korean and English OCR required' }
Add-Type -AssemblyName System.Drawing
function Read-Panel($path, $grid = $false) {
    $source = [Drawing.Bitmap]::new($path)
    $height = if ($grid) { 320 } else { 148 }
    $label = [Drawing.Bitmap]::new(660,$height)
    $g = [Drawing.Graphics]::FromImage($label)
    try {
        $g.Clear([Drawing.Color]::Black)
        $sx = $source.Width/3264
        $sy = $source.Height/1836
        if ($grid) {
            for ($row=0; $row -lt 4; $row++) {
                $g.DrawImage($source,[Drawing.Rectangle]::new(0,(80*$row+18),660,42),
                    [int](125*$sx),[int]((471+285.5*$row)*$sy),[int](660*$sx),[int](42*$sy),[Drawing.GraphicsUnit]::Pixel)
            }
        } else {
            $g.DrawImage($source,[Drawing.Rectangle]::new(0,0,660,133),
                     [int](2520*$sx),[int](300*$sy),[int](660*$sx),[int](111*$sy),[Drawing.GraphicsUnit]::Pixel)
        }
        $rect = [Drawing.Rectangle]::new(0,0,660,$height)
        $bits = $label.LockBits($rect,[Drawing.Imaging.ImageLockMode]::ReadOnly,[Drawing.Imaging.PixelFormat]::Format32bppArgb)
        $pixels = [byte[]]::new($bits.Stride*$height)
        [Runtime.InteropServices.Marshal]::Copy($bits.Scan0,$pixels,0,$pixels.Length)
        $label.UnlockBits($bits)
        for ($i=0; $i -lt 660*$height*4; $i+=4) {
            $v = if ($pixels[$i+2] -gt 135) { 0 } else { 255 }
            $pixels[$i] = $pixels[$i+1] = $pixels[$i+2] = $v
        }
        $buf = [System.Runtime.InteropServices.WindowsRuntime.WindowsRuntimeBufferExtensions]::AsBuffer($pixels)
        $img = [Windows.Graphics.Imaging.SoftwareBitmap]::CreateCopyFromBuffer($buf,[Windows.Graphics.Imaging.BitmapPixelFormat]::Bgra8,660,$height,[Windows.Graphics.Imaging.BitmapAlphaMode]::Ignore)
        try {
            $reader = if ($grid) { $english } else { $engine }
            $ocr = Wait-OcrResult ($reader.RecognizeAsync($img)) ([Windows.Media.Ocr.OcrResult])
            if ($grid) {
                foreach ($line in $ocr.Lines) {
                    foreach ($word in $line.Words) {
                        $r = $word.BoundingRect
                        [pscustomobject]@{text=$word.Text;x=$r.X;y=$r.Y}
                    }
                }
            } else { return $ocr.Text }
        } finally { $img.Dispose() }
    } finally { $g.Dispose(); $label.Dispose(); $source.Dispose() }
}

[Console]::InputEncoding = [Text.UTF8Encoding]::new($false)
(ConvertFrom-Json -InputObject ([Console]::In.ReadToEnd())) | ForEach-Object {
    $imagePath = $_
    $file = Wait-OcrResult ([Windows.Storage.StorageFile]::GetFileFromPathAsync($imagePath)) ([Windows.Storage.StorageFile])
    $stream = Wait-OcrResult ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
    try {
        $decoder = Wait-OcrResult ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
        $bitmap = Wait-OcrResult ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
        try {
            $page = @{}
            foreach ($reader in @($engine,$english)) {
                $result = Wait-OcrResult ($reader.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
                $words = foreach ($line in $result.Lines) {
                    foreach ($word in $line.Words) {
                        $r = $word.BoundingRect
                        [pscustomobject]@{text=$word.Text;x=$r.X;y=$r.Y;w=$r.Width;h=$r.Height}
                    }
                }
                $page[$reader.RecognizerLanguage.LanguageTag] = @($words)
            }
            if (($page["en-US"].text -match "^Lv\.\d+/\d+$") -and [Math]::Abs($bitmap.PixelWidth/$bitmap.PixelHeight-16/9) -lt 0.01) {
                $page.detailName = Read-Panel $imagePath
                if (($page.ko.text -join "") -match "보유한인형" ) {
                    $page.grid = @(Read-Panel $imagePath $true)
                }
                $page.width = $bitmap.PixelWidth
                $page.height = $bitmap.PixelHeight
            }
            ConvertTo-Json -InputObject $page -Depth 4 -Compress
        } finally { $bitmap.Dispose() }
    } finally { $stream.Dispose() }
}
