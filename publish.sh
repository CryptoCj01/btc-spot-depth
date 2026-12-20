#!/bin/bash
# 把最新数据推到 GitHub Pages 仓库。collector 在每个 10 分钟时段落盘后自动调用（BTC_DEPTH_PUBLISH=1），也可手动执行。
set -u
cd "$(dirname "$0")" || exit 1
[ -d .git ] || { echo "publish: not a git repo"; exit 1; }
git remote get-url origin >/dev/null 2>&1 || { echo "publish: no remote origin"; exit 1; }
[ -n "$(git config user.email)" ] || { echo "publish: git user.email 未设置"; exit 1; }
if git diff --quiet && git diff --cached --quiet && [ -z "$(git ls-files --others --exclude-standard)" ]; then
  echo "publish: nothing to commit"; exit 0
fi
git add -A
git commit -q -m "data $(date '+%Y-%m-%d %H:%M')" || { echo "publish: commit failed"; exit 1; }
# 本仓库直连 github.com 推送：忽略全局 insteadOf（它会把 github.com 改写到 gh-proxy 镜像，镜像会拿到 token），
# 凭据与代理来自仓库级配置（credential.https://github.com.helper / http.proxy）。
if GIT_CONFIG_GLOBAL=/dev/null git push -q origin HEAD 2>/tmp/btc-depth-push.err; then
  echo "publish: pushed $(date '+%H:%M')"
else
  echo "publish: push failed: $(head -c 200 /tmp/btc-depth-push.err)"; exit 1
fi
