Studydy 學校交件版 v1.0.0
光碟安裝、資料還原與展示指南

請在 x86_64 Linux 或 WSL2 的 Bash 終端機操作。先將光碟 ZIP 完整解壓
到 Linux 檔案系統中可寫入的位置（例如 WSL2 的 ~/studydy-school），
再進入含 compose.yaml 與本檔的目錄。以下指令從該目錄執行。
光碟安裝不需要 Git。首次建置及下載套件或模型需要網路。

1. 各資料夾用途
   backend/      網站 API、教材處理、資料庫結構與後端測試。
   frontend/     網站介面、靜態素材與瀏覽器測試。
   local_ai/     本機模型整合與版本鎖定設定。
   ops/          容器建置、搜尋、媒體服務與驗收工具。
   docs/         安裝、操作、架構、工具與驗收文件。
   .github/      GitHub 自動化測試流程。
   submission/   光碟交件資料與驗收紀錄。
     README.txt         交件版本與資料說明。
     school.dump        PostgreSQL 資料庫匯出。
     artifacts.tar.gz   原始教材、分析資料與媒體成品。
     SHA256SUMS         交件資料檔的雜湊清單。
     SOURCE-SHA256SUMS  從程式碼根目錄核對的雜湊清單。
     demo-login.txt     可直接閱讀的展示帳密。
     demo-login.env     加入 .env 的兩行展示設定。
     verification/      交件驗收的原始紀錄。
   data/         安裝時建立，存放資料庫、教材成品及另行下載的模型。

2. 軟硬體需求
   主機須支援 Linux 檔案權限及非特權使用者命名空間，並有 NVIDIA GPU、
   支援 CUDA 13.0 的驅動、Docker Engine 28.3.0 以上、Docker Compose V2 和
   NVIDIA Container Toolkit（建議 1.18.2 以上）。原生 Linux 驅動可依 580.65.06 以上準備。
   還原及瀏覽 demo 仍需要 NVIDIA 容器裝置，權重則免下載。
   完整生成需單張 64 GiB 級 NVIDIA GPU、64 GiB RAM、150 GiB SSD。
   48 GiB 顯存同時載入文字模型、OCR 與語音時偏緊。獨立 OCR、配音、
   語音辨識與完整生成的模型及服務需求見 docs/toolchain.md。

3. 開發軟體安裝順序
   (1) 準備原生 Linux 或依 Microsoft 文件安裝及更新 WSL2。
   (2) 安裝 NVIDIA 驅動。WSL2 由 Windows 安裝支援 CUDA 的驅動。
   (3) 在 Linux 環境裝 Docker Engine 與 Compose 外掛，再裝 NVIDIA
       Container Toolkit。準備瀏覽器、OpenSSL、unzip 和 GNU coreutils
       （含 sha256sum）。
   (4) 按第 4 節確認 Docker 與 GPU 裝置就緒。官方下載連結、固定的容器
       版本與開發測試工具見 docs/toolchain.md。Python、Node.js 及
       PostgreSQL 由容器提供，主機版工具依開發或測試需要另外安裝。

4. Docker 及 NVIDIA 環境設定與版本核對
   確認目前使用的 Docker daemon 在已安裝 Toolkit 的 Linux 環境中運行。
   依 docs/toolchain.md 的 NVIDIA CDI 指引讓 Docker 讀取 GPU 裝置設定。

     nvidia-smi
     docker version
     docker compose version
     nvidia-ctk --version
     nvidia-ctk cdi list

   在 WSL2 找不到 nvidia-smi 時，執行 /usr/lib/wsl/lib/nvidia-smi。
   docker version 應列出 Client 和 Server，CDI 清單應有 nvidia.com/gpu=all。
   從 compose.yaml 所在目錄驗證光碟 v1.0.0 的程式碼，每個檔案應顯示 OK。

     sha256sum -c submission/SOURCE-SHA256SUMS

   交件對應的完整 Git 提交識別碼見 submission/README.txt。

5. .env 初始化
   以下用全新的資料目錄示範。若同機已有 Studydy，請先在 .env 選用另一個
   COMPOSE_PROJECT_NAME 和空的 STUDYDY_DATA_DIR。使用替代目錄時，第 6 節
   的 mkdir 也要用該目錄。

     cp .env.example .env
     chmod 600 .env
     id -u
     id -g
     openssl rand -hex 32
     openssl rand -hex 32
     openssl rand -hex 32

   用文字編輯器開啟 .env。把 id -u 與 id -g 的結果填入 STUDYDY_UID 與
   STUDYDY_GID。把三次 OpenSSL 產生的不同值依序填入 POSTGRES_PASSWORD、
   VLLM_API_KEY、STUDYDY_PODCAST_PROVIDER_TOKEN。
   開啟 submission/demo-login.env，把兩行完整複製到 .env，取代其中
   STUDYDY_DEMO_LOGIN_EMAIL 和 STUDYDY_DEMO_LOGIN_PASSWORD 的空白設定行。
   只在隔離的展示環境加入這兩行。本機展示保留
   STUDYDY_SECURE_COOKIE=false，網站預設只在本機連線。

6. 資料庫及教材還原
   先核對資料檔雜湊，每項應顯示 OK。出錯時停止，重新取得完整的交件 ZIP。

     (cd submission && sha256sum -c SHA256SUMS)

   下列步驟使用尚未啟動網站的新安裝。資料庫和教材成品必須成對還原。

     mkdir -m 700 data
     docker compose config --quiet
     docker compose build init
     docker compose run --rm init
     docker compose build backend

   下方 --user 的 20001 是預設 STUDYDY_BACKEND_UID。1000 必須換成
   第 5 節填入的 STUDYDY_GID（若同為 1000 可直接執行）。

     docker compose run --rm --no-deps -T --user 20001:1000 --entrypoint tar backend \
       --extract --gzip --file=- --directory=/data/artifacts --no-same-owner \
       < submission/artifacts.tar.gz
     docker compose up -d --wait postgres
     docker compose exec -T postgres sh -c \
       'pg_restore --username="$POSTGRES_USER" --dbname="$POSTGRES_DB" --no-owner --no-acl --exit-on-error --single-transaction' \
       < submission/school.dump

   如需在首次登入前核對帳號、教材及登入工作階段的筆數
   （依序為 1、3、0），見 docs/submission-restore.md。

7. 網站啟動
     docker compose up -d --build --wait postgres backend frontend
     docker compose ps -a

   用瀏覽器開啟 http://127.0.0.1:4173。要驗收 OCR、配音、語音辨識或
   完整生成，依 docs/getting-started.md「按驗收項目啟動」準備權重及服務。

8. 展示帳密取得位置
   在網站點「登入」。第 5 節的兩項展示設定都有值時，登入頁會顯示
   demo Email 與密碼。相同的帳密也可從 submission/demo-login.txt 取得。

9. 安裝成功驗證
   docker compose ps -a 應顯示 init 正常退出，postgres 與 backend
   健康，frontend 持續運行。用展示帳號登入後開啟「我的群島」，應有
   三份教材。選一份教材，打開「原始檔案」、知識地圖的來源及已保存的
   Podcast，確認可預覽檔案、回查引用及播放。逐份操作見 docs/usage.md。
   真機操作與自動化測試證據見 submission/verification/ 和 docs/testing.md。
   Gemma 完整生成的真機驗收狀態見 docs/limitations.md。

10. 常見問題排除
   Docker 無法連線：用 docker version 確認 daemon 已啟動且目前使用者
   有權限。找不到 GPU 裝置時回到第 4 節檢查驅動、Toolkit 與 CDI。
   服務未就緒：執行 docker compose logs --tail 100 init postgres backend frontend。
   4173 已被占用：同步更改 .env 的 STUDYDY_PORT 及 STUDYDY_PUBLIC_ORIGIN，
   重新執行第 7 節，並改用新的網址。
   匯入失敗：確認使用空資料庫、空成品目錄及同一套交件資料。重試時使用
   新的空目標；成品權限錯誤時核對第 6 節的 UID 與 GID。
   登入頁未顯示帳密：核對 .env 中的兩項展示設定，再執行第 7 節重建
   服務設定。畫面有提示但登入失敗時，核對帳密與已還原的資料庫。

11. 關閉及重新啟動方式
   關閉服務，保留資料目錄中的資料。

     docker compose down

   重新啟動 demo，沿用原專案名稱及原資料目錄。

     docker compose up -d --wait postgres backend frontend

   若曾設定完整生成，依 docs/getting-started.md「啟動完整服務」重新啟動。
