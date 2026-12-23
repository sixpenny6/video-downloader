# 生成给别人用的发布包：release\万能视频下载器-<版本>-win64.zip
# 只放程序文件，绝不带 data\（里面有本机本机登录信息和个人设置）和下载的视频。
# 用法：.\release.ps1            （会先运行 build.ps1）
#       .\release.ps1 -NoBuild   （直接用现有的 dist）
param([switch]$NoBuild)
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$name = '万能视频下载器'
$version = (Select-String -Path app.py -Pattern '^APP_VERSION = "(.+)"').Matches[0].Groups[1].Value
if (-not $NoBuild) { & .\build.ps1 }
if (-not (Test-Path 'vendor\ffmpeg\ffmpeg.exe')) { throw '缺少精简版 ffmpeg：先运行 .venv\Scripts\python.exe -I tools\fetch_ffmpeg.py' }

$src = "dist\$name"
$stage = "release\$name"
$zip = "release\$name-$version-win64.zip"
Remove-Item $stage, $zip -Recurse -Force -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force $stage | Out-Null
foreach ($item in @('_internal', "$name.exe", 'ffmpeg', '使用说明.txt', '第三方许可证')) {
    if (-not (Test-Path "$src\$item")) { throw "发布包缺少 $item" }
    Copy-Item "$src\$item" "$stage\$item" -Recurse
}

# ---- 发布前检查：不能带私钥、个人设置、本机路径 ----
$bad = Get-ChildItem $stage -Recurse -File | Where-Object {
    $_.Name -like 'mitmproxy-ca*' -or $_.Name -like 'mitmproxy-dhparam*' -or $_.Extension -in '.p12', '.pfx', '.key', '.jsonl', '.log' -or
    $_.Name -in 'config.json', 'wx_debug.log', 'wx_feeds.jsonl' -or
    ($_.Extension -in '.pem', '.cer', '.crt' -and (Select-String -Path $_.FullName -SimpleMatch 'PRIVATE KEY' -Quiet))
}
if ($bad) { throw ('发布包里有不该带的文件：' + ($bad.FullName -join ', ')) }
# 登录凭证（B站、抖音、小红书、微博、YouTube、快手扫码登录的 cookies）绝不能进发布包
$cookieHit = Get-ChildItem $stage -Recurse -File -Include *.txt, *.json, *.cookies, *.sqlite |
    Select-String -SimpleMatch -Pattern 'SESSDATA', 'bili_jct', 'DedeUserID', 'sessionid_ss', 'web_session', 'SSOLoginState', '__Secure-3PSID', 'kuaishou.server' -List
if ($cookieHit) { throw ('发布包里出现了登录凭证：' + ($cookieHit.Path -join ', ')) }
if (Test-Path "$stage\data") { throw '发布包里有 data 文件夹' }
$personal = @($env:USERNAME, $env:COMPUTERNAME) | Where-Object { $_ }
$texts = Get-ChildItem $stage -Recurse -File -Include *.md, *.txt, *.json, *.ini
foreach ($p in $personal) {
    $hit = $texts | Select-String -SimpleMatch $p -List
    if ($hit) { throw "文本文件里出现本机信息「$p」：$($hit.Path -join ', ')" }
}

Compress-Archive -Path $stage -DestinationPath $zip -CompressionLevel Optimal
$mb = [math]::Round((Get-Item $zip).Length / 1MB, 1)
$hash = (Get-FileHash $zip -Algorithm SHA256).Hash
Set-Content "$zip.sha256.txt" "$hash  $(Split-Path $zip -Leaf)" -Encoding utf8
Write-Host "发布包：$zip（$mb MB）"
Write-Host "SHA256：$hash"
