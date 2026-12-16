param([string]$Folder)
Add-Type -AssemblyName System.Drawing
$image = [Drawing.Bitmap]::new(1000,500)
$g = [Drawing.Graphics]::FromImage($image)
$g.Clear([Drawing.Color]::White)
$font = [Drawing.Font]::new('Malgun Gothic',26)
foreach ($card in @(@(60,'그로자','Lv.60'),@(480,'수오미','Lv.1'))) {
    $g.DrawString($card[1],$font,[Drawing.Brushes]::Black,$card[0],100)
    $g.DrawString($card[2],$font,[Drawing.Brushes]::Black,$card[0],163)
}
$image.Save((Join-Path $Folder 'test.png'),[Drawing.Imaging.ImageFormat]::Png)
$font.Dispose()
$g.Dispose()
$image.Dispose()
