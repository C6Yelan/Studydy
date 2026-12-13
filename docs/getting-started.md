# 安裝與啟動

[文件入口](../README.md) · [測試](testing.md) · [限制](limitations.md)

Docker 映像提供應用、Python、Node、LibreOffice、字型與 Bubblewrap。第一次安裝請依[乾淨環境試用](#乾淨環境試用)操作。除語意服務指令外，命令在本 repository 根目錄執行。

## 乾淨環境試用

1. 用全新 checkout 依[主機需求](#主機需求)備妥 Docker、Compose、NVIDIA 驅動與 CDI。執行 `nvidia-smi` 和 `nvidia-ctk cdi list`，記錄 GPU 型號、驅動版本並確認 Compose 使用的 `nvidia.com/gpu=all`。**待步 14 實測。**
2. 依[設定](#設定)選唯一的 Compose 專案名稱、未被占用的 loopback 埠、對應 origin、全新資料根及新 DB 密碼。由主機資料管理者建立資料根，見[後端專用 UID](#後端專用-uid)。
3. 依[建置與服務管理](#建置與服務管理)建置映像、初始化、下載 OCR 權重並啟動，再執行[獨立 OCR 載入檢查](#驗證與排錯)。**待步 14 實測。**
4. 開啟設定的網址，在網址後加上 `/register` 建立試用帳號，註冊成功後會自動登入。在「新增教材」上傳[合成 sample.docx](../backend/tests/fixtures/sample.docx)，按「上傳並確認來源」，檢查 PDF 預覽及來源頁碼。也可把合成教材的一段清晰文字截成 PNG，上傳檢查預覽。這兩項操作驗證來源轉換。**待步 14 實測。**
5. 依[主機 provider](#本機-podcast-provider)安裝媒體服務，用合成講稿單獨測試配音。**待步 14 實測。**
6. 設備足夠時依[啟動語意模型](#啟動語意模型)接上 Gemma 並執行整合模型檢查。按「開始分析教材」，從地圖概念回查原文或圖片頁，送出一組練習答案並重開教材核對紀錄。若有部分結果或需複核，照畫面記錄。建立純音訊與含影片的 Podcast，分別檢查播放、逐字稿與影片字幕。**待 64 GiB 級環境補驗。**

沒有 GPU 時，base Compose 仍要求 CDI 裝置，可改跑[隔離測試](testing.md#交件驗收證據)。有 GPU 且尚未接語意服務時，可核對登入、來源上傳、轉檔、OCR 載入、獨立配音及既有資料的讀取。新分析、出題、Podcast 講稿與分鏡需語意服務。直連服務允許無認證時可留空 `VLLM_API_KEY`。合成文件試用不需研究服務的選用金鑰。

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

填妥 `POSTGRES_PASSWORD`。初次只驗基礎服務可留空 `COMPOSE_PROFILES`。接上語意服務時再設定模型服務位址。請將 .env、私鑰及持久資料留在主機。

| 變數 | 用途 |
| --- | --- |
| COMPOSE_PROJECT_NAME | 部署識別，同機多份安裝須唯一 |
| STUDYDY_PORT／STUDYDY_PUBLIC_ORIGIN | 對外 port 與完整 origin，預設 4173／http://127.0.0.1:4173 |
| STUDYDY_SECURE_COOKIE | 本機 HTTP 用 false，HTTPS 用 true |
| STUDYDY_DATA_DIR | 持久資料根目錄，預設 ./data |
| STUDYDY_UID／STUDYDY_GID | 主機資料管理者與 bridge／tunnel／下載工具身分，預設 1000／1000；依本機資料根的管理帳號設定 |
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

以下範例讓 SSH 通道從模型主機的 loopback 連入。私有網路直連時，將發布位址換成後端能到達的主機私網位址，並在後端填入相應 origin。固定映像拉取、Gemma 權重下載、GPU 載入及連線均**待 64 GiB 級環境補驗**。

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

從乾淨環境驗收時用一個新的模型快取 volume 名稱。完整 Gemma 真機驗收需 64 GiB 級的 GPU 環境。驗收主機若無足夠容量，分別登錄 Compose、OCR 載入、獨立配音及隔離測試的實際結果。容量和回應以[模型檢查](#驗證與排錯)為準。

## 建置與服務管理

以下命令使用 [compose.yaml](../compose.yaml)，供初次本機安裝使用。既有站台的更新見[正式部署流程](deployment.md)。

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

查看日誌與停止試用服務的 Compose 指令**待步 14 實測**。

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

切換連線方式前先用原設定停止服務，再修改 .env 並啟動。連線覆寫不改已保存的模型快照、binding 或 hash。既有站台的主機切換方式見[部署說明](deployment.md#切換語意模型主機)。

## 資料、備份與還原

STUDYDY_DATA_DIR 包含 artifacts／postgres 及 models/unlimited-ocr。.env 與 SSH 認證須另行安全保存。

Evidence 的無損 JSONB codec 僅在遇到 U+0000 時使用可逆字串編碼，讀回後完整還原，再驗證 canonical document 與 hash。既有文件、頁碼、區塊、Evidence／Claim 身分及原始 PDF 不改寫；相同處理涵蓋保存來源文字的 Podcast、問答與題組欄位。這解決儲存限制，不代表特殊公式的呈現或教學解讀已驗收。

1. 備份前確認沒有進行中的工作並停止產品寫入；以 pg_dump 備份 PostgreSQL，同步保存 artifact store、私有設定、檔案權限及程式／映像版本。不要複製正在運行的 PGDATA 代替資料庫備份。
2. 還原至明確命名的空白產品還原目標，使用相符的 PostgreSQL 與程式版本。以 pg_restore --no-owner --no-acl --exit-on-error --single-transaction 還原 dump，artifact 解到獨立私人目錄。
3. 核對資料、檔案 hash、權限及 migration 帳本後再切換。保留原資料直到確認還原完成；不要覆蓋現行 DB、刪除帳本或改 checksum，也不要用測試 DB 取代產品資料。

## 驗證與排錯

已有 OCR 權重且後端容器已啟動時，可在空閒的試用環境單獨檢查 OCR。下列命令沿用教材分析的鎖與產品載入器，在容器中讀取唯讀權重、載入 GPU 並關閉子程序。成功時印出 `OCR model loaded`。此項涵蓋掛載、讀取權限及載入，圖片辨識和端到端分析另行驗收。**待步 14 實測。**

~~~bash
docker compose exec -T backend /app/backend/.venv/bin/python - <<'PYTHON'
import os
from pathlib import Path

from pdf_evidence.local_ai_process import start_ocr_process
from pdf_evidence.material_pipeline import material_analysis_lock
from runtime.infra.local_ai_config import read_local_ai_config_from_environment

config = read_local_ai_config_from_environment(os.environ)
with material_analysis_lock(Path(config["private_runtime_root"])):
    start_ocr_process(config).close()
print("OCR model loaded")
PYTHON
~~~

Gemma 可用時再執行整合檢查。它先查詢語意服務的健康、版本、模型與 tokenizer 容量，成功後才載入 OCR。預期輸出含 `"status": "succeeded"`。**待 64 GiB 級環境補驗。**

~~~bash
docker compose exec backend /app/backend/.venv/bin/python -m runtime.infra.local_runtime verify
~~~

不需模型的驗證見[測試](testing.md)。啟動失敗先看 backend／init logs、資料權限、資料庫與沙箱。模型操作失敗時核對服務位址、runtime lock 及 SSH 設定，並在 artifact root 下的私人 `failures/` 查找[失敗診斷](limitations.md#模型與學習品質)。展開後的 Compose config 可能含有秘密，請勿輸出。

## 本機 Podcast provider

在後端容器可達的 Linux 或 WSL 主機，以啟動服務的普通帳號操作。以下以 checkout 下的 `data/podcast` 存放主機設定與環境。主機已有同名 user service 時，使用自己的試用帳號安裝。站台更新見[正式部署配套](deployment.md#前後端provider-與-migration-的配套)，媒體流程見 [Podcast 技術說明](podcast.md)。

### 建立 Python 環境

準備 Git、uv、systemd user manager、FFmpeg 4～8 及其共享函式庫，以及 Noto Sans CJK 字型。CosyVoice 配音使用 NVIDIA GPU。教材影音辨識另需 CUDA 12 的 cuBLAS 和 cuDNN 9，依 [faster-whisper 的 GPU 需求](https://github.com/SYSTRAN/faster-whisper#gpu) 安裝，並準備其 library 目錄的絕對路徑。語音問答與字幕對齊使用 CPU 辨識。建立環境及安裝依賴**待步 14 實測**。

~~~bash
REPO_ROOT="$(pwd -P)"
PODCAST_ROOT="$REPO_ROOT/data/podcast"
umask 077
mkdir -p "$PODCAST_ROOT"/{models,voices,normalizer,tmp,video-work}

for runtime in runtime tts-runtime stt-runtime video-runtime; do
  uv venv --python 3.12 "$PODCAST_ROOT/$runtime"
done
uv pip install --python "$PODCAST_ROOT/tts-runtime/bin/python" --no-deps \
  -r ops/podcast/requirements.txt
uv pip install --python "$PODCAST_ROOT/tts-runtime/bin/python" --no-deps \
  --index-url https://download.pytorch.org/whl/cpu "torchcodec==0.15.0+cpu"
uv pip install --python "$PODCAST_ROOT/stt-runtime/bin/python" \
  -r ops/podcast/stt-requirements.txt
uv pip install --python "$PODCAST_ROOT/video-runtime/bin/python" \
  -r ops/podcast/video-render-requirements.txt
~~~

HTTP 入口使用 Python 標準函式庫。配音使用 repo 的鎖定環境，包含 torch 2.14.1、torchaudio 2.11.0、onnxruntime-gpu 1.23.2 和 WeTextProcessing 1.2.0。TorchAudio 讀取參考 WAV 需要 TorchCodec。上面的 CPU 版只負責解碼參考音，配音仍用 GPU。見 [TorchCodec 相容版本與 FFmpeg 需求](https://github.com/meta-pytorch/torchcodec/tree/v0.15.0#installing-torchcodec)。辨識清單固定 faster-whisper 1.2.1、PyAV 19.0.1、pypinyin 0.55.0，渲染清單固定 Pillow 13.0.0、imageio-ffmpeg 0.6.0。

### 準備模型與參考音

從 [CosyVoice 官方原始碼](https://github.com/QwenAudio/CosyVoice)取得程式及 Matcha-TTS submodule。下載 [Fun-CosyVoice3-0.5B-2512](https://huggingface.co/FunAudioLLM/Fun-CosyVoice3-0.5B-2512/tree/main) 完整 snapshot，內含推論使用的 `llm.rl.pt`。辨識下載 [faster-whisper large-v3-turbo](https://huggingface.co/dropbox-dash/faster-whisper-large-v3-turbo) 的 CTranslate2 格式。請記錄驗收所用的原始碼 commit 與模型修訂版。原始碼及權重下載**待步 14 實測**。

~~~bash
git clone --recurse-submodules https://github.com/QwenAudio/CosyVoice.git \
  "$PODCAST_ROOT/cosyvoice-source"
git -C "$PODCAST_ROOT/cosyvoice-source" rev-parse HEAD
"$PODCAST_ROOT/tts-runtime/bin/python" -c \
  'import sys; from huggingface_hub import snapshot_download; snapshot_download("FunAudioLLM/Fun-CosyVoice3-0.5B-2512", local_dir=sys.argv[1])' \
  "$PODCAST_ROOT/models/cosyvoice3"
"$PODCAST_ROOT/stt-runtime/bin/python" -c \
  'import sys; from faster_whisper.utils import download_model; download_model("large-v3-turbo", output_dir=sys.argv[1])' \
  "$PODCAST_ROOT/models/faster-whisper-large-v3-turbo"
~~~

將兩段有權使用、取樣率至少 16 kHz、各不超過 30 秒的清晰人聲 WAV 分別放在 `$PODCAST_ROOT/voices/host.wav` 和 `$PODCAST_ROOT/voices/guest.wav`。單人節目用 host，雙人節目使用兩段。自行試裝可用自己的參考錄音。專題的 host／guest 參考音將隨獨立交件版提供，本分支須自行準備。權重與映像依本頁取得。

### 設定並啟動主機服務

在前述目錄建立 `$PODCAST_ROOT/provider.env`，以 `chmod 600 "$PODCAST_ROOT/provider.env"` 限制為服務帳號可讀寫。將 `<PODCAST_ROOT>` 換成上面的絕對路徑，並填入自己的位址、埠、CUDA library 路徑與 token。可用 `openssl rand -hex 32` 產生 token。預設監聽 loopback，容器連線須以 `STUDYDY_PODCAST_BIND` 指定可達的主機 bridge 位址。用防火牆將該埠限制在試用的 Docker 網路。

~~~dotenv
STUDYDY_PODCAST_BIND=<HOST_BRIDGE_IP>
STUDYDY_PODCAST_PORT=<PROVIDER_PORT>
STUDYDY_PODCAST_PROVIDER_TOKEN=<TOKEN>
STUDYDY_PODCAST_TTS_PYTHON=<PODCAST_ROOT>/tts-runtime/bin/python
STUDYDY_COSYVOICE_SOURCE_DIR=<PODCAST_ROOT>/cosyvoice-source
STUDYDY_COSYVOICE_MODEL_DIR=<PODCAST_ROOT>/models/cosyvoice3
STUDYDY_COSYVOICE_VOICES_DIR=<PODCAST_ROOT>/voices
STUDYDY_COSYVOICE_NORMALIZER_CACHE=<PODCAST_ROOT>/normalizer
STUDYDY_STT_PYTHON=<PODCAST_ROOT>/stt-runtime/bin/python
STUDYDY_STT_MODEL_DIR=<PODCAST_ROOT>/models/faster-whisper-large-v3-turbo
LD_LIBRARY_PATH=<CUDA_12_CUBLAS_LIB_DIR>:<CUDA_12_CUDNN_9_LIB_DIR>
STUDYDY_VIDEO_PYTHON=<PODCAST_ROOT>/video-runtime/bin/python
STUDYDY_VIDEO_WORK_DIR=<PODCAST_ROOT>/video-work
STUDYDY_VIDEO_WORKERS=1
~~~

`STUDYDY_VIDEO_WORKERS` 與 Compose 設相同值。影片暫存目錄可用 `STUDYDY_VIDEO_MIN_FREE_BYTES` 設定最低可用容量，也可加上 `STUDYDY_VIDEO_HOST_FREE_PATH` 檢查宿主磁碟。影片預設以 `libx264` 編碼。可選 `STUDYDY_VIDEO_ENCODER=h264_nvenc`，並以 `STUDYDY_VIDEO_FFMPEG` 指向支援 NVENC 的 FFmpeg。WSL 用 NVENC 時將 `/usr/lib/wsl/lib` 加入 `LD_LIBRARY_PATH`。服務和子程序共用下方 unit 的 `TMPDIR`，請使用磁碟上的 checkout。

在試用 checkout 的 Compose 設定填下列兩項。若 `host-gateway` 解析到 provider 監聽的位址，`<PROVIDER_HOST>` 可填 `host.docker.internal`，也可填容器確實可達的主機私有位址。兩處 token 必須相同，至少 32 字元。

~~~dotenv
STUDYDY_PODCAST_PROVIDER_URL=http://<PROVIDER_HOST>:<PROVIDER_PORT>
STUDYDY_PODCAST_PROVIDER_TOKEN=<TOKEN>
~~~

先建立使用者的 systemd 設定目錄。

~~~bash
mkdir -p "$HOME/.config/systemd/user"
~~~

將下方內容存成自己的 `~/.config/systemd/user/studydy-podcast.service`。把每個 `/absolute/path/to/Studydy` 手動換成自己的 checkout 絕對路徑（上面的 `REPO_ROOT` 值）。保留 `Environment`、`ExecStartPre` 和 `ExecStart` 的雙引號。`WorkingDirectory` 和 `EnvironmentFile` 各自讀取整行路徑，直接填入即可。

~~~ini
[Unit]
Description=Studydy local Podcast provider
After=network-online.target

[Service]
Type=simple
WorkingDirectory=/absolute/path/to/Studydy
EnvironmentFile=/absolute/path/to/Studydy/data/podcast/provider.env
Environment="TMPDIR=/absolute/path/to/Studydy/data/podcast/tmp"
ExecStartPre=/usr/bin/mkdir -p "/absolute/path/to/Studydy/data/podcast/tmp"
ExecStart="/absolute/path/to/Studydy/data/podcast/runtime/bin/python" "/absolute/path/to/Studydy/ops/podcast/provider.py"
Restart=on-failure
RestartSec=5
KillMode=control-group
TimeoutStopSec=10
UMask=0077
StandardOutput=null
StandardError=null

[Install]
WantedBy=default.target
~~~

啟動 user unit，再用更新後的 Compose 設定重新建立試用的 backend 容器。啟動與容器連線**待步 14 實測**。

~~~bash
systemctl --user daemon-reload
systemctl --user enable --now studydy-podcast.service
systemctl --user status studydy-podcast.service
docker compose up -d --wait backend
~~~

從 backend 容器送合成講稿檢查連線、token 和 TTS。成功時開啟輸出的 WAV 聽兩段聲音。主機工作失敗可查看 `$PODCAST_ROOT/job-events.jsonl` 的工作 ID 與錯誤碼。字幕、播放與影片由完整流程另外驗收。**待步 14 實測。**

~~~bash
docker compose exec -T backend /app/backend/.venv/bin/python - <<'PYTHON' > "$PODCAST_ROOT/podcast-smoke.wav"
import json
import os
import sys
from urllib.request import Request, urlopen

turns = [
    {"speaker": "host", "text": "歡迎收聽，這是一段合成測試。"},
    {"speaker": "guest", "text": "我們正在確認第二個說話角色。"},
]
request = Request(
    os.environ["STUDYDY_PODCAST_PROVIDER_URL"].rstrip("/") + "/audio",
    data=json.dumps({"script": {"segments": [{"turns": turns}]}}).encode(),
    headers={
        "Authorization": "Bearer " + os.environ["STUDYDY_PODCAST_PROVIDER_TOKEN"],
        "Content-Type": "application/json",
    },
)
with urlopen(request) as response:
    sys.stdout.buffer.write(response.read())
PYTHON
~~~

未設定 provider 或服務不可達時，新語音與媒體生成會失敗，既有內容仍可讀取。

## 模型可用性與語音問答

文字生成僅使用 runtime lock 指定的 Gemma；GPU 主機離線時 AI 生成不可用，登入、閱讀已存內容及作答仍可使用。已保存內容的模型身分、來源、快照與 hash 保持不變；舊模型工作不得冒用新模型身分續送。

語音問答共用 Podcast 的 CosyVoice TTS；本機 STT 使用 faster-whisper large-v3-turbo（CPU int8）。provider.env 以 `STUDYDY_STT_PYTHON`、`STUDYDY_STT_MODEL_DIR` 指定獨立環境與模型；錄音在 worker 處理後清除；回答音訊保存在資料庫，經需登入的問答音訊端點讀取。問答與研究各有獨立 worker；TTS、STT／對齊依 provider 的鎖排程，取消須傳至在途子程序，失敗如實回報。

教材的音訊、影片音軌與沒有上傳者字幕的 YouTube 也用同一個 STT 環境與模型，由 provider 的 `/media-transcribe` 啟動 [transcribe_media.py](../ops/podcast/transcribe_media.py)：顯示卡 `int8_float16`、批次 8，與 CosyVoice 共用 GPU 鎖，不佔用語音問答的 CPU 辨識鎖。子程序使用主機 provider 設定中的 CUDA `LD_LIBRARY_PATH`。音訊在 provider 暫存目錄處理完即刪除。後端以 base64 傳送 16 kHz Opus（2 小時約 40 MB），provider 對此路徑接受最大 66 MB 請求。

問答分為文字與語音模式。新文字問題在教材回答完成後即可閱讀，不產生 TTS；新錄音辨識完成後自動回答、產生語音，無須再次送出，辨識文字保留在對話中。新回答整份核對完成才切句配音；第一句完成即可播放，完整音訊等全部句子完成後才提供。失敗或取消不跳過句子假裝完成。畫面顯示實際工作階段；只有本次錄音或明確重試的語音回答會嘗試自動播放。瀏覽器阻擋播放時保留完成的文字與音訊，提示「語音回答已完成，點擊播放」。切換模式、路由、帳號或取消會停止播放及清除自動播放意圖；重新載入不自動播放歷史回答。

[0005_cards_and_media.sql](../backend/migrations/0005_cards_and_media.sql) 建立語音對話、問答與 nullable `voice_turns.mode`／`context` 欄位，新問題由文字／錄音入口決定模式。工程測試不代表真實 STT／TTS、麥克風或各裝置播放品質已驗收。

## 後端專用 UID

後端與 OCR 子程序使用 `STUDYDY_BACKEND_UID`，與主機開發工作分開計算 NPROC。`STUDYDY_UID/GID` 保留給資料管理者及低執行緒的 bridge、tunnel、下載工具；Podcast user service 由主機服務帳號執行，與 backend 透過 HTTP JSON／bytes/base64 交接，不直接共用 artifacts。

首次啟動前，由 `STUDYDY_UID/GID` 對應的主機資料管理者建立資料根，mode 設為 0700，避免 Docker 以 root 建立綁定目錄。init 保留既有資料根、模型與 PostgreSQL 目錄權限，設定 artifacts 根為後端 UID、0700。主機管理者可經 API 或用後端服務身分的受控命令存取 artifacts。

OCR 權重保留下載工具的 owner 與唯讀掛載，只授予後端 UID 所需的穿越與讀取 ACL。重下載後重新核對 ACL。既有站台遷移見[部署說明](deployment.md#後端身分)。
