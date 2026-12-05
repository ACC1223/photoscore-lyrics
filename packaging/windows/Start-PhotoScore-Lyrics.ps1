param([string]$Score)

$ErrorActionPreference = 'Stop'
if (!$env:LYRIC_OCR_URL) { $env:LYRIC_OCR_URL = 'http://127.0.0.1:8872' }
$address = $env:LYRIC_OCR_URL
Write-Host "正在检查 OCR 服务 $address ..."

try {
    $url = [uri]$address
    if (!$url.IsAbsoluteUri -or $url.Scheme -notin 'http', 'https' -or
        $url.UserInfo -or $url.Query -or $url.Fragment) {
        throw 'Invalid OCR service URL'
    }
    $headers = @{Accept = 'application/json, text/plain'}
    if ($env:LYRIC_OCR_TOKEN) { $headers.Authorization = 'Bearer ' + $env:LYRIC_OCR_TOKEN }
    $health = Invoke-WebRequest -UseBasicParsing -Uri ($url.AbsoluteUri.TrimEnd('/') + '/health') `
        -Headers $headers -TimeoutSec 4 -MaximumRedirection 0
}
catch {
    Write-Host "无法访问 OCR 健康检查，歌词校订器未启动。"
    Write-Host "请按 README.md 的「OCR 启动」启动服务，或检查服务地址。"
    exit 1
}

$body = $health.Content
if ($body -is [byte[]]) { $body = [Text.Encoding]::UTF8.GetString($body) }
$body = ([string]$body).Trim()
$ready = $body -cmatch '^ok\s+\S+\s+\S+\s+lyrics=\S+$'
if (!$ready) {
    try {
        $reply = ConvertFrom-Json -InputObject $body
        $ready = $reply.status -ceq 'ok' -and ($reply.protocol -is [int] -or $reply.protocol -is [long]) -and
                 $reply.protocol -eq 1
    }
    catch {
        $ready = $false
    }
}
if (!$ready) {
    Write-Host "OCR 端口已连接，但服务尚未就绪或接口不兼容。"
    Write-Host "请启动本项目的 OCR 服务，或使用带歌词模型的 Audiveris-Bandscore OCR 服务。"
    exit 1
}

$client = Join-Path $PSScriptRoot 'app/PhotoScore-Lyrics.exe'
if (!(Test-Path -LiteralPath $client -PathType Leaf)) {
    Write-Host "找不到软件本体。请完整解压发布包，保留 app 文件夹和两个启动文件在同一目录。"
    exit 2
}
if ($Score) {
    Start-Process -FilePath $client -ArgumentList ('"{0}"' -f $Score)
} else {
    Start-Process -FilePath $client
}
