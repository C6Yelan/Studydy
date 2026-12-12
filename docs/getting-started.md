# 安裝與啟動

[文件入口](../README.md) · [測試](testing.md) · [限制](limitations.md)

Docker 映像提供應用、Python、Node、LibreOffice、字型與 Bubblewrap。第一次安裝請依[乾淨環境試用](#乾淨環境試用)操作。除語意服務指令外，命令在本 repository 根目錄執行。

## 乾淨環境試用

1. 用一份全新 checkout 依[主機需求](#主機需求)備妥 Docker、Compose、NVIDIA 驅動與 CDI。在主機執行 `nvidia-smi` 和 `nvidia-ctk cdi list`，確認 GPU 型號、驅動版本及 Compose 使用的 `nvidia.com/gpu=all` 裝置。**待步 14 實測。**
2. 在語意模型主機依[啟動語意模型](#啟動語意模型)啟動固定版本的 Gemma。可走私有網路直連或依[選用 SSH 連線](#選用-ssh-連線)配置。**待步 14 實測。**
3. 在試用 checkout 依[設定](#設定)建立新設定。選唯一的 Compose 專案名稱、未被占用的 loopback 埠、對應 origin、全新資料目錄及新 DB 密碼。讓主機資料管理者建立資料根，見[後端專用 UID](#後端專用-uid)。直連時留空 `COMPOSE_PROFILES`，填模型 origin 及服務要求的 token。SSH 時由遠端 shell 提供 token。
4. 依[建置與服務管理](#建置與服務管理)建置映像、初始化目錄、下載 OCR 權重並啟動，再依[驗證與排錯](#驗證與排錯)執行模型檢查。切換 GPU 或驅動後，記下實際型號、版本及檢查輸出。**待步 14 實測。**
5. 開啟設定的網址，註冊試用帳號。在「新增教材」選擇[合成 sample.docx](../backend/tests/fixtures/sample.docx)，按「上傳並確認來源」。確認能開 PDF 預覽與看到來源頁碼，再按「開始分析教材」。完成後開知識地圖，點概念並從來源頁碼回到原文。按「開始挑戰」，送出一組答案，離開並重開教材，確認作答紀錄可讀。若分析只發布部分結果或顯示需複核，照畫面記錄。**待步 14 實測。**
6. 另將合成教材預覽的一小段清晰文字截成 PNG 上傳，確認圖片來源可轉換、分析並從概念回查圖片所在頁。語音與媒體功能依[主機 provider](#本機-podcast-provider)另外配置，試播後記下音訊、字幕與可選影片各自的結果。**待步 14 實測。**

沒有 GPU 時，base Compose 仍要求 CDI 裝置，可改跑[隔離測試](testing.md#交件驗收證據)。有 GPU 但未接可用的語意服務時，可核對登入、來源上傳、轉檔與既有資料的讀取。新分析與出題需要語意服務。直連服務允許無認證時可留空 `VLLM_API_KEY`。沒有研究服務的選用金鑰仍可試用合成文件流程。

## 主機需求

- Linux 容器、Docker Engine 28.3 以上與 Docker Compose；適用環境為 x86_64 Linux／WSL2。
- Kernel 允許 unprivileged user namespaces，資料檔案系統支援 Linux owner 與 mode。
- NVIDIA GPU、驅動及 CDI 容器整合，供本機 OCR 使用。Compose 使用 nvidia.com/gpu=all。

GPU 設定依 [NVIDIA CDI 指引](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/cdi-support.html) 與 [Docker CDI 文件](https://docs.docker.com/reference/cli/dockerd/#configure-cdi-devices) 核對。WSL2 使用 Windows GPU 驅動，不另裝 Linux GPU 驅動。

後端使用 [seccomp 規則](../ops/docker/bubblewrap-seccomp.json) 建立沙箱；能力不足時拒絕啟動，不靜默關閉隔離。

## 設定

~~~bash
cp .env.example .env
chmod 600 .env
~~~

填妥 POSTGRES_PASSWORD 與模型服務位址；.env、私鑰及持久資料不得提交 Git。

| 變數 | 用途 |
| --- | --- |
| COMPOSE_PROJECT_NAME | 部署識別，同機多份安裝須唯一 |
| STUDYDY_PORT／STUDYDY_PUBLIC_ORIGIN | 對外 port 與完整 origin，預設 4173／http://127.0.0.1:4173 |
| STUDYDY_SECURE_COOKIE | 本機 HTTP 用 false，HTTPS 用 true |
| STUDYDY_DATA_DIR | 持久資料根目錄，預設 ./data |
| STUDYDY_UID／STUDYDY_GID | 主機資料管理者與 bridge／tunnel／下載工具身分，預設 1000；GID 維持 1000 |
| STUDYDY_BACKEND_UID | 後端與 OCR 子程序的專用 UID，預設 20001 |
| POSTGRES_DB／POSTGRES_USER／POSTGRES_PASSWORD | 本部署資料庫與認證 |
| STUDYDY_SEMANTIC_BASE_URL | 模型 origin，不含 /v1、帳密、query 或 fragment |
| VLLM_API_KEY | 選用模型 Bearer token；空值不送 Authorization |
| STUDYDY_MATERIAL_WORKERS | 教材處理執行緒數，正整數，預設 1 |
| STUDYDY_NOTES_CHAPTER_CONCURRENCY | 一份完整筆記同時生成的一級章數，正整數，預設 1（逐批依序） |
| STUDYDY_CARD_WORKERS、STUDYDY_PODCAST_WORKERS、STUDYDY_RESEARCH_WORKERS | 卡組、主題研究的背景執行緒數及 Podcast 製作並行數，正整數，預設 1 |
| STUDYDY_VIDEO_WORKERS | Podcast 影片同時渲染的集數，正整數，預設 1；provider.env 設相同值 |
| STUDYDY_MATERIAL_REVIEW_CONCURRENCY | 一份教材同時送出的複核批次數，正整數，預設 1 |
| COMPOSE_PROFILES | 直接 HTTP／HTTPS 留空；使用 SSH 設 ssh |

容器的 127.0.0.1 指向自己。模型在主機時可使用 host.docker.internal，但服務須監聽容器可達介面；其他容器或遠端服務使用其可達 origin。

## 啟動語意模型

在有足夠 GPU 記憶體的模型主機執行，服務映像、模型名稱、revision 與容量參數對照 [runtime-lock.json](../local_ai/runtime-lock.json)。模型下載如需存取授權，先在模型發行端取得權限，並在該主機私下匯出 `HF_TOKEN`。需要 Bearer 認證時也先私下匯出 `VLLM_API_KEY`。

以下範例讓 SSH 通道從模型主機的 loopback 連入。私有網路直連時，將發布位址換成後端能到達的主機私網位址，並在後端填入相應 origin。固定映像拉取、Gemma 權重下載、GPU 載入及連線均**待步 14 實測**。

~~~bash
docker run --rm --device nvidia.com/gpu=all --shm-size=8g \
  -p 127.0.0.1:18000:18000 -e HF_TOKEN -e VLLM_API_KEY \
  -v studydy-gemma-cache:/root/.cache/huggingface \
  vllm/vllm-openai:v0.28.0 \
  google/gemma-4-31B-it-qat-w4a16-ct \
  --revision 52f3f65bc7a02d555763bc923bd1d9094898219d \
  --host 0.0.0.0 --port 18000 --gpu-memory-utilization 0.90 \
  --max-model-len 65536 --max-num-seqs 1 --reasoning-parser gemma4 \
  --default-chat-template-kwargs '{"enable_thinking":true}' \
  --structured-outputs-config '{"backend":"xgrammar","disable_any_whitespace":true}'
~~~

從乾淨環境驗收時用一個新的模型快取 volume 名稱。完整 Gemma 真機驗收需 64 GiB 級的 GPU 環境。驗收主機若無足夠容量，記錄已驗證的 Compose、OCR 與隔離測試結果，Gemma 分析及出題留待補驗。容量和回應以[模型檢查](#驗證與排錯)為準。

## 建置與服務管理

已上線的 studydy.net 請依 [canonical 部署流程](deployment.md)從本 checkout rebuild／redeploy，
保留 `compose.yaml`＋`compose.tunnel.yaml`。以下 base-only 命令供初次本機安裝使用。

建置、初始化及 OCR 權重下載**待步 14 實測**。先完成 init，讓它建立下載工具和後端使用的掛載目錄。

~~~bash
docker compose build
docker compose run --rm init
docker compose run --rm --no-deps download-ocr
~~~

download-ocr 下載 runtime lock 指定的 Unlimited-OCR snapshot，不載入模型或覆寫未知目錄。權重保存在資料根的 `models/unlimited-ocr`。啟動前依[後端專用 UID](#後端專用-uid)補後端的穿越與讀取 ACL，例如由模型檔擁有者執行 `setfacl -R -m u:20001:rX "$STUDYDY_DATA_DIR/models/unlimited-ocr"`，其中 shell 變數須指向實際的資料根，UID 須與設定一致。ACL 與唯讀掛載**待步 14 實測**。

啟動及查看 Compose 狀態**待步 14 實測**。預期 init 正常退出，PostgreSQL 與 backend 通過健康檢查，frontend 持續運行。

~~~bash
docker compose up -d --wait
docker compose ps
~~~

網站：http://127.0.0.1:4173。Nginx 代理同源 /v1 API；[OpenAPI](http://127.0.0.1:4173/v1/openapi.json)提供實際契約。模型、套件與請求設定以 [runtime-lock.json](../local_ai/runtime-lock.json) 為準。

Gemma 的專案預設 context 為 65,536 tokens，包含輸入與輸出；服務端須配置相同的 `--max-model-len 65536`，preflight／tokenize 仍核對服務實際回報。新教材分析採獨立子圖，每批新增輸入目標為 4,096 tokens、最多八路併行，單一原文 block 不截斷。輸出上限維持 32,768，教材至少保留 8,192、評量至少保留 16,384 tokens 的輸出空間。這是專案容量設定，不代表遠端 GPU 已重啟或 VRAM 滿載驗收通過。

init 建立資料目錄及權限；後端依序核對 migration checksum、套用待執行版本，再啟動 API 與 worker。重跑不重建已有帳號或清空資料。登入、已保存資料讀取、上傳與轉檔不需語意模型。

0001–0007 為初始化 baseline，後續以 [migration 目錄](../backend/migrations/) 為準。

新初始化 prefix 一經發布便固定，後續 Schema 變更繼續追加 SQL。

~~~bash
docker compose logs --tail 100 backend
docker compose down
~~~

down 不刪除持久資料。公開服務需另外配置 TLS、正確 origin 與 Secure cookie。

## 選用 SSH 連線

直接連線不需啟用此服務。使用 SSH 時設定：

~~~dotenv
COMPOSE_PROFILES=ssh
STUDYDY_SEMANTIC_BASE_URL=http://model-bridge:18000
STUDYDY_SSH_HOST=user@host
STUDYDY_SSH_PORT=22
STUDYDY_SSH_MODEL_PORT=18000
~~~

在 STUDYDY_DATA_DIR/ssh 放置 model_key 與已核對 fingerprint 的 known_hosts，權限 0600、owner 與 STUDYDY_UID 相符；也可用 STUDYDY_SSH_KEY_FILE／STUDYDY_SSH_KNOWN_HOSTS_FILE 指定現有檔案的絕對路徑。容器只唯讀掛載這兩份檔案，不自動接受未知主機。

遠端須提供互動式 POSIX shell 與 Python 3。通道只轉送固定模型路由，從遠端 VLLM_API_KEY 取得 Bearer token；健康檢查不呼叫模型，結果不明的請求不自動重播。

切換連線方式前先用原設定停止服務，再修改.env 並啟動。連線覆寫不改已保存的模型快照、binding 或 hash。

### 切換語意模型主機

同樣走 SSH 連線、只換遠端主機時（例如 RunPod 與另一台自有 GPU 電腦），用切換指令改.env 的 STUDYDY_SSH_HOST／PORT／MODEL_PORT／KEY_FILE／KNOWN_HOSTS_FILE 並重建 model-bridge，backend 不重啟：

~~~bash
ops/semantic-target status   # 目前是哪一邊、model-bridge 狀態、模型是否回應
ops/semantic-target pc       # 切到自有電腦
ops/semantic-target runpod   # 切回 RunPod
~~~

兩邊的值存在 data/semantic-target/pc.env 與 runpod.env（權限 0600，不進版控），內容是上述五個鍵的 .env 行，例如：

~~~dotenv
STUDYDY_SSH_HOST=user@172.17.0.1
STUDYDY_SSH_PORT=2222
STUDYDY_SSH_MODEL_PORT=18000
STUDYDY_SSH_KEY_FILE=/absolute/path/data/ssh/pc_model_key
STUDYDY_SSH_KNOWN_HOSTS_FILE=/absolute/path/data/ssh/pc_known_hosts
~~~

pc.env 需手動建立；每次切換後指令在同一目錄的 current 記下目前是哪一邊，從 runpod 執行 pc 時會先把.env 目前的值存成 runpod.env，切回時還原的就是最近一次的 RunPod 設定。指令只改這五個鍵，其餘內容、順序與換行格式不動，也不採用 shell 已匯出的同名變數；model-bridge 90 秒內未就緒時以非 0 結束，就緒後經 backend 呼叫 model-bridge 的 /v1/models，核對 runtime lock 的 model_id 後印出「已切到 X，模型回應正常／未回應」。

- 切換會中斷 model-bridge，正在處理的語意請求會失敗，須在沒有進行中工作時切換。
- 指令不啟動遠端模型；切過去之前，那一邊的 vLLM 要先啟動，並以 VLLM_API_KEY 要求 Bearer，SSH 登入的 shell 也要有同一個值。
- 遠端只能從主機的 127.0.0.1 連到時（例如反向通道），容器連不到該位址，須在主機以使用者層級轉接到 Docker gateway（例如 systemd user socket 搭配 systemd-socket-proxyd，只監聽 172.17.0.1），known_hosts 以實際連線的位址與 port 記錄並核對 fingerprint。
- 比賽或 Demo 前一天先執行 ops/semantic-target runpod，並實跑一次語意功能確認回應正常。

## 資料、備份與還原

STUDYDY_DATA_DIR 包含 artifacts／postgres 及 models/unlimited-ocr。.env 與 SSH 認證須另行安全保存。

Evidence 的無損 JSONB codec 僅在遇到 U+0000 時使用可逆字串編碼，讀回後完整還原，再驗證 canonical document 與 hash。既有文件、頁碼、區塊、Evidence／Claim 身分及原始 PDF 不改寫；相同處理涵蓋保存來源文字的 Podcast、問答與題組欄位。這解決儲存限制，不代表特殊公式的呈現或教學解讀已驗收。

1. 備份前確認沒有進行中的工作並停止產品寫入；以 pg_dump 備份 PostgreSQL，同步保存 artifact store、私有設定、檔案權限及程式／映像版本。不要複製正在運行的 PGDATA 代替資料庫備份。
2. 還原至明確命名的空白產品還原目標，使用相符的 PostgreSQL 與程式版本。以 pg_restore --no-owner --no-acl --exit-on-error --single-transaction 還原 dump，artifact 解到獨立私人目錄。
3. 核對資料、檔案 hash、權限及 migration 帳本後再切換。保留原資料直到確認還原完成；不要覆蓋現行 DB、刪除帳本或改 checksum，也不要用測試 DB 取代產品資料。

## 驗證與排錯

不需模型的驗證見[測試](testing.md)。以下檢查會從後端查詢語意服務的健康、版本、模型與 tokenizer 容量，再載入容器內的 OCR。預期輸出含 `"status": "succeeded"`。**待步 14 實測。**

~~~bash
docker compose exec backend /app/backend/.venv/bin/python -m runtime.infra.local_runtime verify
~~~

啟動失敗先看 backend／init logs、資料權限、資料庫與沙箱。模型操作失敗時核對服務位址、runtime lock 及 SSH 設定，並在 artifact root 下的私人 `failures/` 查找[失敗診斷](limitations.md#模型與學習品質)。展開後的 Compose config 可能含有秘密，請勿輸出。

## 本機 Podcast provider

主機服務的設定與啟動見下方。分集、講稿、配音、時間軸與影片的契約見 [Podcast 技術說明](podcast.md)。

FFmpeg 優先使用本機 executable 或 imageio-ffmpeg，否則由既有 `STUDYDY_VIDEO_PYTHON` 找到 renderer 的 FFmpeg；不需更換 TTS 模型或修改共用 venv。

provider 使用 `data/podcast/runtime/`；語音使用 `data/podcast/cosyvoice-b-runtime/`，其 `.pth` 沿用唯讀的原 `cosyvoice-runtime` 依賴並加入 [requirements.txt](../ops/podcast/requirements.txt) 的 B 正規化套件，不修改兩版共用 `backend/.venv`。權重、官方 source、B 參考聲線與正規化快取位於 `data/models/podcast/` 的 `cosyvoice3/`、`cosyvoice-source/`、`cosyvoice-b-voices/`、`normalizer/`。模型與 source 來源：[CosyVoice 官方 repository](https://github.com/QwenAudio/CosyVoice)。

私有 `data/podcast/provider.env` 設定 `STUDYDY_PODCAST_TTS_PYTHON`（保留 venv Python 入口）、`STUDYDY_COSYVOICE_SOURCE_DIR`、`STUDYDY_COSYVOICE_MODEL_DIR`、`STUDYDY_COSYVOICE_VOICES_DIR`、`STUDYDY_COSYVOICE_NORMALIZER_CACHE` 及主機 CUDA 12.8 的 `LD_LIBRARY_PATH`。

主機服務設定見 [studydy-podcast.service](../ops/podcast/studydy-podcast.service)，載入私有 `data/podcast/provider.env`。服務啟動前建立 `data/podcast/tmp/`，以 `TMPDIR` 指向此硬碟目錄；provider 與其子程序的音訊、講稿、STT 及對齊暫存共用此設定，避免 WSL 的 `/tmp` tmpfs 佔用記憶體。正式版 `.env` 的 `STUDYDY_PODCAST_PROVIDER_URL` 指向 `http://host.docker.internal:18010`，`STUDYDY_PODCAST_PROVIDER_TOKEN` 與主機服務的 token 相同；至少 32 字元。provider 只監聽 Docker gateway `172.17.0.1`，不公開 port，也不經過 Cloudflare。不同主機須核對 gateway 與 service 中的絕對路徑。

既有安裝更新此 service 時，將檔案更新至 `~/.config/systemd/user/studydy-podcast.service`，保留現有 drop-in（包含部署 bundle 的 `ExecStart`），執行 `systemctl --user daemon-reload`。取得部署放行並等待進行中的工作清空後，才重啟 provider；僅更新 repo 內檔案不會改變正在執行的服務。

渲染環境依賴見 `ops/podcast/video-render-requirements.txt`，字型為 Noto Sans CJK。provider.env 設定 `STUDYDY_VIDEO_PYTHON`（獨立渲染環境）、`STUDYDY_VIDEO_WORK_DIR`（暫存目錄）、`STUDYDY_VIDEO_MIN_FREE_BYTES`（最低可用容量）及可選的 `STUDYDY_VIDEO_HOST_FREE_PATH`（宿主磁碟容量檢查）。`STUDYDY_VIDEO_ENCODER` 選擇 `libx264`（預設）或 `h264_nvenc`；後者需要設定 `STUDYDY_VIDEO_FFMPEG` 指向含 NVENC 的 FFmpeg，以及可用的 NVIDIA 驅動。WSL 主機的 `LD_LIBRARY_PATH` 須包含 `/usr/lib/wsl/lib`。編碼器失敗直接回報，不靜默退回 CPU。

```bash
systemctl --user status studydy-podcast.service
systemctl --user restart studydy-podcast.service
```

未設定 provider 或服務不可達時，新生成會失敗，既有內容仍可讀取。主機端排查可查看 `data/podcast/job-events.jsonl` 的工作 ID 與錯誤碼。已上線站台的更新須遵守[正式部署配套](deployment.md#前後端provider-與-migration-的配套)。

## 模型可用性與語音問答

文字生成僅使用 runtime lock 指定的 Gemma；GPU 主機離線時 AI 生成不可用，登入、閱讀已存內容及作答仍可使用。已保存內容的模型身分、來源、快照與 hash 保持不變；舊模型工作不得冒用新模型身分續送。

語音問答共用 Podcast 的 CosyVoice TTS；本機 STT 使用 faster-whisper large-v3-turbo（CPU int8）。provider.env 以 `STUDYDY_STT_PYTHON`、`STUDYDY_STT_MODEL_DIR` 指定獨立環境與模型；錄音在 worker 處理後清除；回答音訊保存在資料庫，經需登入的問答音訊端點讀取。問答與研究各有獨立 worker；TTS、STT／對齊依 provider 的鎖排程，取消須傳至在途子程序，失敗如實回報。

教材的音訊、影片音軌與沒有上傳者字幕的 YouTube 也用同一個 STT 環境與模型，由 provider 的 `/media-transcribe` 啟動 [transcribe_media.py](../ops/podcast/transcribe_media.py)：顯示卡 `int8_float16`、批次 8，與 CosyVoice 共用 GPU 鎖，不佔用語音問答的 CPU 辨識鎖。子程序需要 provider.env 既有的 CUDA `LD_LIBRARY_PATH`。音訊在 provider 暫存目錄處理完即刪除。後端以 base64 傳送 16 kHz Opus（2 小時約 40 MB），provider 對此路徑接受最大 66 MB 請求。

問答分為文字與語音模式。新文字問題在教材回答完成後即可閱讀，不產生 TTS；新錄音辨識完成後自動回答、產生語音，無須再次送出，辨識文字保留在對話中。新回答整份核對完成才切句配音；第一句完成即可播放，完整音訊等全部句子完成後才提供。失敗或取消不跳過句子假裝完成。畫面顯示實際工作階段；只有本次錄音或明確重試的語音回答會嘗試自動播放。瀏覽器阻擋播放時保留完成的文字與音訊，提示「語音回答已完成，點擊播放」。切換模式、路由、帳號或取消會停止播放及清除自動播放意圖；重新載入不自動播放歷史回答。

`0005_cards_and_media.sql` 建立語音對話、問答與 nullable `voice_turns.mode`／`context` 欄位，新問題由文字／錄音入口決定模式。工程測試不代表真實 STT／TTS、麥克風或各裝置播放品質已驗收。

## 後端專用 UID

後端與 OCR 子程序使用 `STUDYDY_BACKEND_UID`，與主機開發工作分開計算 NPROC。`STUDYDY_UID/GID` 保留給資料管理者及低執行緒的 bridge、tunnel、下載工具；Podcast user service 亦維持原主機身分，與 backend 透過 HTTP JSON／bytes/base64 交接，不直接共用 artifacts。

首次啟動前，若 `STUDYDY_DATA_DIR` 不存在，先由 `STUDYDY_UID/GID` 對應的主機管理者建立為0700；既有目錄不重設 owner／mode，不依賴 Docker 自動建立 root-owned bind source。init 不重設既有資料根、模型或 PostgreSQL 目錄的權限，只設定 artifacts 根為後端 UID、0700。既有 artifact 子樹須依核定部署步驟另行遷移 owner，不能以 init 代替遞迴遷移。檔案仍保留原0600／0400模式；jerry 必須使用 API 或服務 UID 的受控命令存取，GID1000不授予直接讀寫。

正式版模型維持原 owner、內容及唯讀掛載，部署時只授後端 UID 必要的目錄穿越／讀取 ACL；init 不應清除既有 ACL。模型新增或重下載後須重新核對此讀取權限。不要更動 PostgreSQL 的999身分、共用開發 `.venv` 或主機分析資料。
