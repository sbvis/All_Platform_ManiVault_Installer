param(
    [Parameter(Mandatory = $true)][string]$OutputDirectory,
    [Parameter(Mandatory = $true)][string]$Title,
    [string]$LogoPath = '',
    [string]$SidebarSource = '',
    [string]$HeaderSource = ''
)

$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Drawing
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class NativeIcon {
    [DllImport("user32.dll", SetLastError=true)]
    public static extern bool DestroyIcon(IntPtr handle);
}
'@

New-Item -ItemType Directory -Force -Path $OutputDirectory | Out-Null
$titleText = $Title
if ([System.String]::IsNullOrWhiteSpace($titleText)) { $titleText = 'Application Setup' }

function Draw-CroppedImage($graphics, [string]$path, [int]$width, [int]$height) {
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { return $false }
    $image = [System.Drawing.Image]::FromFile($path)
    try {
        $scale = [Math]::Max($width / [double]$image.Width, $height / [double]$image.Height)
        $sourceWidth = $width / $scale
        $sourceHeight = $height / $scale
        $sourceX = ($image.Width - $sourceWidth) / 2
        $sourceY = ($image.Height - $sourceHeight) / 2
        $graphics.DrawImage($image, [System.Drawing.Rectangle]::new(0, 0, $width, $height),
            [System.Drawing.Rectangle]::new([int]$sourceX, [int]$sourceY, [int]$sourceWidth, [int]$sourceHeight),
            [System.Drawing.GraphicsUnit]::Pixel)
        return $true
    } finally { $image.Dispose() }
}

function New-Sidebar {
    $width, $height = 164, 314
    $bitmap = [System.Drawing.Bitmap]::new($width, $height, [System.Drawing.Imaging.PixelFormat]::Format24bppRgb)
    $graphics = [System.Drawing.Graphics]::FromImage($bitmap)
    try {
        $graphics.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::AntiAlias
        $graphics.TextRenderingHint = [System.Drawing.Text.TextRenderingHint]::ClearTypeGridFit
        if ($SidebarSource) {
            [void](Draw-CroppedImage $graphics $SidebarSource $width $height)
            $overlay = [System.Drawing.SolidBrush]::new([System.Drawing.Color]::FromArgb(172, 12, 47, 82))
            $graphics.FillRectangle($overlay, 0, 0, $width, $height); $overlay.Dispose()
        } else {
            $gradient = [System.Drawing.Drawing2D.LinearGradientBrush]::new(
                [System.Drawing.Rectangle]::new(0, 0, $width, $height),
                [System.Drawing.Color]::FromArgb(13, 45, 80), [System.Drawing.Color]::FromArgb(38, 112, 174), 35)
            $graphics.FillRectangle($gradient, 0, 0, $width, $height); $gradient.Dispose()
            $shape = [System.Drawing.SolidBrush]::new([System.Drawing.Color]::FromArgb(34, 255, 255, 255))
            $points = [System.Drawing.Point[]]@([System.Drawing.Point]::new(0, 188), [System.Drawing.Point]::new(164, 128), [System.Drawing.Point]::new(164, 236), [System.Drawing.Point]::new(0, 286))
            $graphics.FillPolygon($shape, $points); $shape.Dispose()
        }
        if ($LogoPath -and (Test-Path -LiteralPath $LogoPath -PathType Leaf)) {
            $logo = [System.Drawing.Image]::FromFile($LogoPath)
            try { $graphics.DrawImage($logo, [System.Drawing.Rectangle]::new(52, 27, 60, 60)) } finally { $logo.Dispose() }
        }
        $line = [System.Drawing.Pen]::new([System.Drawing.Color]::FromArgb(150, 255, 255, 255), 1)
        $graphics.DrawLine($line, 25, 106, 139, 106); $line.Dispose()
        $titleFont = [System.Drawing.Font]::new('Segoe UI Semibold', 15, [System.Drawing.FontStyle]::Bold)
        $titleBrush = [System.Drawing.SolidBrush]::new([System.Drawing.Color]::White)
        $format = [System.Drawing.StringFormat]::new()
        $format.Alignment = [System.Drawing.StringAlignment]::Center
        $format.LineAlignment = [System.Drawing.StringAlignment]::Near
        $format.Trimming = [System.Drawing.StringTrimming]::EllipsisWord
        $graphics.DrawString($titleText, $titleFont, $titleBrush, [System.Drawing.RectangleF]::new(16, 126, 132, 95), $format)
        $subFont = [System.Drawing.Font]::new('Segoe UI', 9, [System.Drawing.FontStyle]::Regular)
        $subBrush = [System.Drawing.SolidBrush]::new([System.Drawing.Color]::FromArgb(235, 239, 246))
        $graphics.DrawString('A guided installation', $subFont, $subBrush, [System.Drawing.RectangleF]::new(15, 272, 134, 24), $format)
        $format.Dispose(); $titleFont.Dispose(); $titleBrush.Dispose(); $subFont.Dispose(); $subBrush.Dispose()
        $bitmap.Save((Join-Path $OutputDirectory 'welcome-finish.bmp'), [System.Drawing.Imaging.ImageFormat]::Bmp)
    } finally { $graphics.Dispose(); $bitmap.Dispose() }
}

function New-Header {
    $width, $height = 150, 57
    $bitmap = [System.Drawing.Bitmap]::new($width, $height, [System.Drawing.Imaging.PixelFormat]::Format24bppRgb)
    $graphics = [System.Drawing.Graphics]::FromImage($bitmap)
    try {
        $graphics.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::AntiAlias
        if ($HeaderSource) { [void](Draw-CroppedImage $graphics $HeaderSource $width $height) }
        else {
            $graphics.Clear([System.Drawing.Color]::White)
            if ($LogoPath -and (Test-Path -LiteralPath $LogoPath -PathType Leaf)) {
                $logo = [System.Drawing.Image]::FromFile($LogoPath)
                try { $graphics.DrawImage($logo, [System.Drawing.Rectangle]::new(8, 8, 40, 40)) } finally { $logo.Dispose() }
            }
            $font = [System.Drawing.Font]::new('Segoe UI Semibold', 10, [System.Drawing.FontStyle]::Bold)
            $brush = [System.Drawing.SolidBrush]::new([System.Drawing.Color]::FromArgb(23, 49, 77))
            $graphics.DrawString($titleText, $font, $brush, [single]58, [single]12)
            $font.Dispose(); $brush.Dispose()
        }
        $bitmap.Save((Join-Path $OutputDirectory 'header.bmp'), [System.Drawing.Imaging.ImageFormat]::Bmp)
    } finally { $graphics.Dispose(); $bitmap.Dispose() }
}

function New-InstallerIcon {
    if (-not $LogoPath -or -not (Test-Path -LiteralPath $LogoPath -PathType Leaf)) { return }
    $bitmap = [System.Drawing.Bitmap]::new(256, 256, [System.Drawing.Imaging.PixelFormat]::Format32bppArgb)
    $graphics = [System.Drawing.Graphics]::FromImage($bitmap)
    $handle = [IntPtr]::Zero
    try {
        $graphics.Clear([System.Drawing.Color]::Transparent)
        $graphics.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::HighQuality
        $image = [System.Drawing.Image]::FromFile($LogoPath)
        try {
            $scale = [Math]::Min(224 / [double]$image.Width, 224 / [double]$image.Height)
            $drawWidth = [int]($image.Width * $scale); $drawHeight = [int]($image.Height * $scale)
            $graphics.DrawImage($image, [System.Drawing.Rectangle]::new((256 - $drawWidth) / 2, (256 - $drawHeight) / 2, $drawWidth, $drawHeight))
        } finally { $image.Dispose() }
        $handle = $bitmap.GetHicon()
        $icon = [System.Drawing.Icon]::FromHandle($handle)
        $stream = [System.IO.File]::Create((Join-Path $OutputDirectory 'application.ico'))
        try { $icon.Save($stream) } finally { $stream.Dispose(); $icon.Dispose() }
    } finally {
        if ($handle -ne [IntPtr]::Zero) { [void][NativeIcon]::DestroyIcon($handle) }
        $graphics.Dispose(); $bitmap.Dispose()
    }
}

New-Sidebar
New-Header
New-InstallerIcon
