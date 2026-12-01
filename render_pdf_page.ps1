param(
    [Parameter(Mandatory = $true)][string]$PdfPath,
    [Parameter(Mandatory = $true)][ValidateRange(1, 2147483647)][int]$PageNumber,
    [Parameter(Mandatory = $true)][string]$OutputPath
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
    $scale = [Math]::Min(1800 / $size.Width, 2400 / $size.Height)
    $options = [Windows.Data.Pdf.PdfPageRenderOptions]::new()
    $options.DestinationWidth = [uint32][Math]::Max(1, [Math]::Floor($size.Width * $scale))
    $options.DestinationHeight = [uint32][Math]::Max(1, [Math]::Floor($size.Height * $scale))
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
            $output = [IO.File]::Open($OutputPath, [IO.FileMode]::CreateNew)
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
} finally {
    $page.Dispose()
}
