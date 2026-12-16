# 交件資料包還原

[文件入口](../README.md) · [安裝與啟動](getting-started.md) · [評審使用指南](usage.md)

交件資料包裡的資料庫匯出與教材檔案須成對還原。資料庫保存帳號、教材與學習紀錄，檔案包保存教材原檔、分析資料與已生成的媒體成品。把 `submission/demo-login.env` 的兩行複製到 `.env`，取代 `STUDYDY_DEMO_LOGIN_EMAIL`、`STUDYDY_DEMO_LOGIN_PASSWORD` 的空白設定行。兩項都有值時，登入頁會顯示 demo Email 與密碼。帳密也可從 `submission/demo-login.txt` 取得。

## 還原 demo

1. 依[乾淨環境試用](getting-started.md#乾淨環境試用)設定新的 Compose 專案，再[初始化資料目錄](getting-started.md#初始化資料目錄)。還原完成後才啟動後端與網站。還原、登入及瀏覽已保存的 demo 成果只需資料庫、後端與前端，無須下載模型權重。後端容器仍需 NVIDIA CDI 裝置。
2. 在程式碼根目錄執行下列命令，進入 `submission/` 核對資料檔的 SHA-256。每項應顯示 `OK`。指令使用 PostgreSQL 自訂格式匯出（`pg_dump -Fc`，含校版 schema、遷移帳本及資料），以及 gzip 壓縮的 tar 檔。tar 內的路徑以成品目錄為根，例如 `objects/…`，解開後直接放進 `artifacts/`。
   ~~~bash
   (cd submission && sha256sum -c SHA256SUMS)
   ~~~

3. 把檔案解到空的成品目錄，再啟動資料庫並匯入。以下以 `.env.example` 的後端 UID 20001、GID 1000 為例。將 `--user` 的 UID 和 GID 對應到 `.env` 的 `STUDYDY_BACKEND_UID` 和 `STUDYDY_GID`。以下命令從程式碼根目錄執行。任一步報錯就停下，重試時使用新的空目標。

~~~bash
docker compose build backend
docker compose run --rm --no-deps -T --user 20001:1000 --entrypoint tar backend \
  --extract --gzip --file=- --directory=/data/artifacts --no-same-owner < submission/artifacts.tar.gz

docker compose up -d --wait postgres
docker compose exec -T postgres sh -c \
  'pg_restore --username="$POSTGRES_USER" --dbname="$POSTGRES_DB" --no-owner --no-acl --exit-on-error --single-transaction' \
  < submission/school.dump
~~~

`pg_restore` 在單一交易中匯入，失敗時回滾。請使用還未由 Studydy 初始化的空資料庫，以免和匯出的初始結構衝突。

4. 在第一次登入前核對匯入結果。依序應看到 1 個帳號、3 份教材及 0 筆登入工作階段。

~~~bash
docker compose exec -T postgres sh -c \
  'psql -X --username="$POSTGRES_USER" --dbname="$POSTGRES_DB" --set=ON_ERROR_STOP=1' <<'SQL'
SELECT count(*) AS accounts FROM learners;
SELECT count(*) AS materials FROM materials;
SELECT count(*) AS login_sessions FROM learner_sessions;
SQL
~~~

5. 依[啟動網站](getting-started.md#啟動網站)執行 `docker compose up -d --build --wait postgres backend frontend`。預期 `init` 正常退出，`postgres` 與 `backend` 健康，`frontend` 持續運行。登入後按[三份示範教材](usage.md#三份示範教材)核對來源預覽、學習紀錄及影音播放。試用 OCR、配音、語音辨識或完整生成時，依[按驗收項目啟動](getting-started.md#按驗收項目啟動)另選服務及模型。

## 製作交件資料包

在隔離的校版資料庫替 demo 設定獨立密碼，並在匯出前停止應用程式寫入、清空該副本的 `learner_sessions`。確認登入工作階段為 0 筆再匯出。評審第一次用新密碼登入時，由校版建立新的工作階段。

把資料庫匯出、對應的成品壓縮檔與 `SHA256SUMS` 放入光碟的 `submission/`。demo Email 與密碼放在 `demo-login.txt`，同一組帳密的兩行環境設定放在 `demo-login.env`。`submission/README.txt` 記錄 Git 標籤 `v1.0.0` 指向的完整提交，和同版的原始驗收輸出位置。從 ZIP 根目錄執行 `sha256sum -c submission/SOURCE-SHA256SUMS` 核對程式碼。
