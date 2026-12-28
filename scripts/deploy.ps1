# 本机一键发布：推到 GitHub，再让服务器拉取并重启
# 用法：powershell -File scripts\deploy.ps1 [-Message "提交说明"]（有未提交改动时先按提示提交）
param([string]$Message = "")
$repo = "D:\eggs"
$server = "root@42.194.201.142"

Push-Location $repo
try {
    if ($Message -ne "") {
        git add -A
        git commit -m $Message
    }
    $dirty = git status --porcelain
    if ($dirty) { Write-Host "有未提交改动，先 git commit 或带 -Message 参数运行" ; Write-Host $dirty; exit 1 }
    git push origin main
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    ssh $server "bash /opt/eggs/scripts/deploy.sh"
    exit $LASTEXITCODE
} finally {
    Pop-Location
}
