# 把打包好的程序安装/更新到正式位置（默认 D:\万能视频下载器），并建好桌面快捷方式。
# 只复制程序文件；目标里的 data\（设置、登录信息）、下载的视频等用户文件一律不动。
# 用法：.\install.ps1 [-Target D:\万能视频下载器]
param([string]$Target = 'D:\万能视频下载器')
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$name = '万能视频下载器'
$src = "dist\$name"
if (-not (Test-Path "$src\$name.exe")) { throw "没找到 $src\$name.exe，请先运行 build.ps1" }
if (Get-Process | Where-Object { $_.Path -like "$Target\*" }) { throw "$Target 里的程序正在运行，请先关闭" }

New-Item -ItemType Directory -Force $Target | Out-Null
$programItems = @('_internal', "$name.exe", 'ffmpeg', 'ffmpeg.exe', 'ffprobe.exe', '使用说明.txt', '第三方许可证')
foreach ($item in $programItems) {
    $from = Join-Path $src $item
    if (-not (Test-Path $from)) { continue }
    $to = Join-Path $Target $item
    if (Test-Path $to) { Remove-Item $to -Recurse -Force }   # 只删程序自己的文件
    Copy-Item $from $to -Recurse
}
# 旧版本的说明是 .md，现在发的是 .txt：去掉旧文件，免得有两份
if (Test-Path "$Target\使用说明.txt") { Remove-Item "$Target\使用说明.md" -ErrorAction SilentlyContinue }
$desk = [Environment]::GetFolderPath('Desktop')
$lnk = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $desk "$name.lnk"))
$lnk.TargetPath = "$Target\$name.exe"
$lnk.WorkingDirectory = $Target
$lnk.IconLocation = "$Target\$name.exe,0"
$lnk.Save()
Write-Host "已安装到 $Target，桌面快捷方式：$name"
