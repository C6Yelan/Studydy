#!/bin/sh
# 準備每次啟動專用的簽署密鑰，再交給 SearXNG 啟動。
# 主要內容：
# - 以容器的 Python 產生本次執行的密鑰。
# - 將密鑰透過環境變數交給原廠進入點。
# 關係：由 Compose 的 search 服務掛載並執行，依賴映像內的 Python 與 SearXNG。
# 流程位置：Compose 啟動 search → 準備密鑰（本腳本）→ SearXNG 開始接收搜尋請求。
# 用法：由 Compose 啟動 search 服務時執行，無位置參數。
set -eu
# 此服務不公開帳號或 cookie；每次啟動以記憶體內的新密鑰簽署內部狀態。
export SEARXNG_SECRET="$(/usr/local/searxng/.venv/bin/python -c 'import secrets; print(secrets.token_hex(32))')"
exec /usr/local/searxng/entrypoint.sh
