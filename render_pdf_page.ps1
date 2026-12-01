param(
    [Parameter(Mandatory = $true)][string]$PdfPath,
    [Parameter(Mandatory = $true)][ValidateRange(1, 2147483647)][int]$PageNumber,
    [Parameter(Mandatory = $true)][string]$OutputPath,
    [switch]$Tiles
)

$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
$null = [Windows.Data.Pdf.PdfDocument, Windows.Data.Pdf, ContentType = WindowsRuntime]
$null = [Windows.Data.Pdf.PdfPageRenderOptions, Windows.Data.Pdf, ContentType = WindowsRuntime]
$null = [Windows.Storage.Streams.InMemoryRandomAccessStream, Windows.Storage.Streams, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapEncoder, Windows.Graphics.Imaging, ContentType = WindowsRuntime]

$asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() |
    Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 }
$operationAdapter = $asTask | Where-Object { $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' }
$actionAdapter = $asTask | Where-Object { $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncAction' }

function Wait-Operation($Operation, [Type]$ResultType) {
    $task = $operationAdapter.MakeGenericMethod($ResultType).Invoke($null, @($Operation))
    if (-not $task.Wait(20000)) {
        throw 'Reading the PDF timed out.'
    }
    return $task.Result
}

$pdfFile = Wait-Operation ([Windows.Storage.StorageFile]::GetFileFromPathAsync(
    [IO.Path]::GetFullPath($PdfPath))) ([Windows.Storage.StorageFile])
$pdf = Wait-Operation ([Windows.Data.Pdf.PdfDocument]::LoadFromFileAsync($pdfFile)) ([Windows.Data.Pdf.PdfDocument])
if ($PageNumber -gt $pdf.PageCount) {
    throw 'The requested page is outside the PDF.'
}

$page = $pdf.GetPage([uint32]($PageNumber - 1))
try {
    $size = $page.Size
    if ($size.Width -le 0 -or $size.Height -le 0) {
        throw 'The page dimensions are invalid.'
    }
    $regions = @(@{ X = 0; Y = 0; Share = 1 })
    if ($Tiles) {
        $regions = @(@{ X = 0; Y = 0; Share = 0.56 }, @{ X = 0.44; Y = 0; Share = 0.56 },
                     @{ X = 0; Y = 0.44; Share = 0.56 }, @{ X = 0.44; Y = 0.44; Share = 0.56 })
    }
    $tile = 0
    foreach ($rectangle in $regions) {
        $tile++
        $width = $size.Width * $rectangle.Share
        $height = $size.Height * $rectangle.Share
        $scale = [Math]::Min(1800 / $width, 2400 / $height)
    $options = [Windows.Data.Pdf.PdfPageRenderOptions]::new()
    if ($Tiles) {
        $region = $options.SourceRect
        $region.X = $size.Width * $rectangle.X
        $region.Y = $size.Height * $rectangle.Y
        $region.Width = $width
        $region.Height = $height
        $options.SourceRect = $region
    }
    $options.DestinationWidth = [uint32][Math]::Max(1, [Math]::Floor($width * $scale))
    $options.DestinationHeight = [uint32][Math]::Max(1, [Math]::Floor($height * $scale))
    $options.BitmapEncoderId = [Windows.Graphics.Imaging.BitmapEncoder]::PngEncoderId
    $render = [Windows.Storage.Streams.InMemoryRandomAccessStream]::new()
    try {
        $task = $actionAdapter.Invoke($null, @($page.RenderToStreamAsync($render, $options)))
        if (-not $task.Wait(20000)) {
            throw 'Rendering the PDF page timed out.'
        }
        $render.Seek(0)
        $inputStream = [System.IO.WindowsRuntimeStreamExtensions]::AsStreamForRead($render)
        try {
            $destination = if ($Tiles) { "$OutputPath-$tile.png" } else { $OutputPath }
            $output = [IO.File]::Open($destination, [IO.FileMode]::CreateNew)
            try {
                $inputStream.CopyTo($output)
            } finally {
                $output.Dispose()
            }
        } finally {
            $inputStream.Dispose()
        }
    } finally {
        $render.Dispose()
    }
    }
} finally {
    $page.Dispose()
}
