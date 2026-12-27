#!/bin/zsh
set -eu
cd "$(dirname "$0")"
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
URL=http://127.0.0.1:8826
active() {
    /usr/bin/curl -sf --noproxy '*' --max-time 2 "$URL/api/identity" | /usr/bin/grep -q '"app":"FrameTrace"'
}
if active; then
    open "$URL/"
    exit
fi
if [[ ! -x .venv/bin/python ]]; then
    if ! command -v uv >/dev/null; then
        echo '请先安装 uv 与 FFmpeg，参见 README.md。'
        exit 2
    fi
    uv sync --locked --python 3.12
fi
if [[ ! -e client/release/index.html ]]; then
    (cd client && npm ci && npm run build)
fi
echo "镜证制作经验工作台  $URL"
echo "请保留这个窗口，按 Control+C 可停止服务。"
(
    for n in {1..80}; do
        if active; then open "$URL/"; break; fi
        sleep 0.4
    done
) &
exec .venv/bin/python -m uvicorn frametrace.app:app --host 127.0.0.1 --port 8826
