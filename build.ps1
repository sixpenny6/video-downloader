# 打包成 Windows 程序：dist\万能视频下载器\万能视频下载器.exe
# 用法：在本目录运行  .\build.ps1
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$py = '.venv\Scripts\python.exe'
$name = '万能视频下载器'
$dist = "dist\$name"

if (-not (Test-Path $py)) { throw '缺少 .venv，请先按 README 创建虚拟环境' }
if (-not (Test-Path icon.ico)) { & $py tools\make_icon.py }
if (Get-Process | Where-Object { $_.Path -like "*\$dist\*" }) { throw "$name 正在运行，请先关闭再打包" }

# PyInstaller 会清空 dist\$name：先把用户产生的东西（设置、登录信息、下载的视频等）挪出去，打包后一定放回。
# 暂存目录放在 build\ 之外：PyInstaller --clean 会清掉 build\
$keep = '.user-backup'
$builtNames = @('_internal', "$name.exe", 'ffmpeg', 'ffmpeg.exe', 'ffprobe.exe', '使用说明.md', '使用说明.txt', '第三方许可证')
if (Test-Path $keep) { throw "$keep 已存在：上次打包可能中断了，请先把里面的文件放回 $dist 再打包" }
if (Test-Path $dist) {
    $userItems = @(Get-ChildItem $dist -Force | Where-Object { $builtNames -notcontains $_.Name })
    if ($userItems.Count) {
        New-Item -ItemType Directory $keep | Out-Null
        $userItems | ForEach-Object { Move-Item $_.FullName (Join-Path $keep $_.Name) }
        Write-Host ('已暂存用户文件：' + (($userItems | ForEach-Object Name) -join ', '))
    }
}

try {
    & $py -m PyInstaller --noconfirm --clean --windowed --onedir `
        --name $name --icon icon.ico --add-data 'icon.ico;.' `
        --collect-submodules yt_dlp --collect-data yt_dlp_ejs `
        --exclude-module mutagen --exclude-module PIL `
        --collect-data sv_ttk --hidden-import darkdetect `
        --hidden-import bilibili_login --hidden-import site_login --hidden-import qrcode `
        app.py
    if ($LASTEXITCODE -ne 0) { throw 'PyInstaller 打包失败' }

    # ffmpeg 用于合并高清音视频和转 MP3。优先用 vendor\ffmpeg 里的精简 LGPL 版（tools\fetch_ffmpeg.py 下载）
    $ff = (Get-Command ffmpeg -ErrorAction SilentlyContinue).Source
    if (Test-Path 'vendor\ffmpeg\ffmpeg.exe') {
        Copy-Item 'vendor\ffmpeg' "$dist\ffmpeg" -Recurse
        Write-Host '已附带精简版 ffmpeg（vendor\ffmpeg）'
    } elseif ($ff) {
        $bin = Split-Path $ff
        Copy-Item (Join-Path $bin 'ffmpeg.exe'), (Join-Path $bin 'ffprobe.exe') "$dist\" -ErrorAction SilentlyContinue
        Write-Host "已附带 ffmpeg：$bin"
    } else {
        Write-Warning '本机没找到 ffmpeg，打包结果不含 ffmpeg（高清视频将无法合并音视频）'
    }
    Copy-Item 使用说明.md "$dist\使用说明.txt"  # .txt 双击就能用记事本打开
    & $py tools\collect_licenses.py "$dist\第三方许可证"
    if ($LASTEXITCODE -ne 0) { throw '收集第三方许可证失败' }
}
finally {
    # 不管打包成功与否，都把用户文件放回去
    if (Test-Path $keep) {
        New-Item -ItemType Directory -Force $dist | Out-Null
        Get-ChildItem $keep -Force | ForEach-Object { Move-Item $_.FullName (Join-Path $dist $_.Name) -Force }
        Remove-Item $keep -Force
        Write-Host '已放回用户文件'
    }
}
Write-Host "完成：$dist\$name.exe"
