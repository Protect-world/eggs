#!/usr/bin/env bash
# 服务器端一键发布：拉取 GitHub 最新代码并重启服务（config.toml 与 data/ 不在仓库里，不会被覆盖）
set -e
cd /opt/eggs
git pull --ff-only origin main
systemctl restart eggs
sleep 3
systemctl is-active --quiet eggs && echo "deploy ok: $(git rev-parse --short HEAD)"
