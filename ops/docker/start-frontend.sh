#!/bin/sh
# 套用後端共用的上傳大小限制後啟動前端 Nginx。
# 主要內容：
# - 核對 STUDYDY_UPLOAD_MAX_BYTES，填入站台設定範本。
# - 從容器暫存目錄載入產生的設定並啟動 Nginx。
# 關係：由前端映像進入點執行，讀取 ops/docker/nginx.conf 安裝後的範本。
# 流程位置：容器環境變數與範本 → 設定展開（本腳本）→ Nginx 接收前端請求。
# 用法：容器執行本腳本，接受 STUDYDY_UPLOAD_MAX_BYTES 環境變數，無位置參數。
set -eu
# 與 backend 共用 bytes 設定；拒絕無效值，避免 Nginx 的 0 代表無上限。
: "${STUDYDY_UPLOAD_MAX_BYTES:=104857600}"
case "$STUDYDY_UPLOAD_MAX_BYTES" in ''|*[!0-9]*) exit 1 ;; esac
[ "$STUDYDY_UPLOAD_MAX_BYTES" -ge 1 ] && [ "$STUDYDY_UPLOAD_MAX_BYTES" -le 104857600 ]
export STUDYDY_UPLOAD_MAX_BYTES
envsubst '${STUDYDY_UPLOAD_MAX_BYTES}' < /etc/nginx/studydy.conf.template > /tmp/studydy.conf
sed 's@include /etc/nginx/conf.d/\*.conf;@include /tmp/studydy.conf;@' /etc/nginx/nginx.conf > /tmp/nginx.conf
exec nginx -c /tmp/nginx.conf -g 'daemon off;'
