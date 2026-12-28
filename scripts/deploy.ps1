# 本机一键发布：先自行 git commit，然后运行本脚本推到 GitHub 并让服务器拉取重启
# 用法：powershell -ExecutionPolicy Bypass -File scripts\deploy.ps1
$repo = "D:\eggs"
$server = "root@42.194.201.142"

Push-Location $repo
try {
    $dirty = git status --porcelain
    if ($dirty) { Write-Host "有未提交改动，请先 git add / git commit"; Write-Host ($dirty -join "`n"); exit 1 }
    git push origin main
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    ssh $server "bash /opt/eggs/scripts/deploy.sh"
    exit $LASTEXITCODE
} finally {
    Pop-Location
}
