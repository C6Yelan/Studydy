# 安裝與啟動

[文件入口](../README.md) · [測試](testing.md) · [限制](limitations.md)

Docker 映像提供應用、Python、Node、LibreOffice、字型與 Bubblewrap。第一次安裝請依[乾淨環境試用](#乾淨環境試用)操作。命令在本 repository 根目錄執行。

## 乾淨環境試用

1. 用全新 checkout 依[主機需求](#主機需求)備妥 Docker、Compose、NVIDIA 驅動與 CDI。執行 `nvidia-smi` 和 `nvidia-ctk cdi list`，記錄 GPU 型號、驅動版本並確認 Compose 使用的 `nvidia.com/gpu=all`。**待步 14 實測。**
2. 依[設定](#設定)選唯一的 Compose 專案名稱、未被占用的 loopback 埠、對應 origin、全新資料根及新 DB 密碼。由主機資料管理者建立資料根，見[後端專用 UID](#後端專用-uid)。
3. 依[建置與服務管理](#建置與服務管理)建置映像、初始化、備妥模型與參考錄音並啟動，再執行[獨立 OCR 載入檢查](#驗證與排錯)。**待步 14 實測。**
4. 開啟設定的網址，在網址後加上 `/register` 建立試用帳號，註冊成功後會自動登入。在「新增教材」上傳[合成 sample.docx](../backend/tests/fixtures/sample.docx)，按「上傳並確認來源」，檢查 PDF 預覽及來源頁碼。也可把合成教材的一段清晰文字截成 PNG，上傳檢查預覽。這兩項操作驗證來源轉換。**待步 14 實測。**
5. 媒體服務就緒後，用合成講稿[檢查配音](#本機-podcast-provider)。
6. 依[驗證與排錯](#驗證與排錯)執行整合模型檢查。按「開始分析教材」，從地圖概念回查原文或圖片頁，送出一組練習答案並重開教材核對紀錄。若有部分結果或需複核，照畫面記錄。建立純音訊與含影片的 Podcast，分別檢查播放、逐字稿與影片字幕。**Gemma 真機流程未驗證。**

沒有 GPU 時，base Compose 仍要求 CDI 裝置，可改跑[隔離測試](testing.md#交件驗收證據)。有 GPU 且尚未接語意服務時，可核對登入、來源上傳、轉檔、OCR 載入、獨立配音及既有資料的讀取。新分析、出題、Podcast 講稿與分鏡需語意服務。合成文件試用不需研究服務的選用金鑰。

## 主機需求

- Linux 容器、Docker Engine 28.3 以上與 Docker Compose；適用環境為 x86_64 Linux／WSL2。
- Kernel 允許 unprivileged user namespaces，資料檔案系統支援 Linux owner 與 mode。
- 單卡 64 GiB 級 NVIDIA GPU、64 GiB RAM、150 GiB SSD。48 GiB 顯存同時跑文字、OCR 和語音偏緊。驅動需支援 CUDA 13.0 與 CDI 容器整合。Compose 使用 nvidia.com/gpu=all。

GPU 設定依 [NVIDIA CDI 指引](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/cdi-support.html) 與 [Docker CDI 文件](https://docs.docker.com/reference/cli/dockerd/#configure-cdi-devices) 核對。WSL2 使用 Windows GPU 驅動，不另裝 Linux GPU 驅動。

後端使用 [seccomp 規則](../ops/docker/bubblewrap-seccomp.json) 建立沙箱；能力不足時拒絕啟動，不靜默關閉隔離。

## 設定

~~~bash
cp .env.example .env
chmod 600 .env
~~~

填妥 `POSTGRES_PASSWORD`、`VLLM_API_KEY` 和 `STUDYDY_PODCAST_PROVIDER_TOKEN`。後兩項各用一次 `openssl rand -hex 32` 產生不同的值。請將 .env 及持久資料留在主機。

| 變數 | 用途 |
| --- | --- |
| COMPOSE_PROJECT_NAME | 部署識別，同機多份安裝須唯一 |
| STUDYDY_PORT／STUDYDY_PUBLIC_ORIGIN | 對外 port 與完整 origin，預設 4173／http://127.0.0.1:4173 |
| STUDYDY_SECURE_COOKIE | 本機 HTTP 用 false，HTTPS 用 true |
| STUDYDY_DATA_DIR | 持久資料根目錄，預設 ./data |
| STUDYDY_UID／STUDYDY_GID | 主機資料管理者與 下載工具身分，預設 1000／1000；依本機資料根的管理帳號設定 |
| STUDYDY_BACKEND_UID | 後端與 OCR 子程序的專用 UID，預設 20001 |
| POSTGRES_DB／POSTGRES_USER／POSTGRES_PASSWORD | 本部署資料庫與認證 |
| STUDYDY_PODCAST_PROVIDER_TOKEN | 後端與媒體服務的共用憑證，至少 32 字元 |
| VLLM_API_KEY | 後端與 vLLM 共用的 Bearer token |
| STUDYDY_MATERIAL_WORKERS | 教材處理執行緒數，正整數，預設 1 |
| STUDYDY_NOTES_CHAPTER_CONCURRENCY | 一份完整筆記同時生成的一級章數，正整數，預設 1（逐批依序） |
| STUDYDY_CARD_WORKERS、STUDYDY_PODCAST_WORKERS、STUDYDY_RESEARCH_WORKERS | 卡組、主題研究的背景執行緒數及 Podcast 製作並行數，正整數，預設 1 |
| STUDYDY_VIDEO_WORKERS | Podcast 影片同時渲染的集數，正整數，預設 1 |
| STUDYDY_MATERIAL_REVIEW_CONCURRENCY | 一份教材同時送出的複核批次數，正整數，預設 1 |

## 啟動語意模型

後端透過 `http://vllm:8000` 連線。模型名稱、版本與容量參數見 [runtime-lock.json](../local_ai/runtime-lock.json)。完整 Gemma 真機流程未驗證。


## 建置與服務管理

以下命令使用 [compose.yaml](../compose.yaml)，供初次本機安裝使用。

建置、初始化及 OCR 權重下載**待步 14 實測**。先完成 init，讓它建立下載工具和後端使用的掛載目錄。

~~~bash
docker compose build
docker compose run --rm init
docker compose run --rm --no-deps download-ocr
~~~

download-ocr 下載 runtime lock 指定的 Unlimited-OCR snapshot，不載入模型或覆寫未知目錄。權重保存在資料根的 `models/unlimited-ocr`。啟動前依[後端專用 UID](#後端專用-uid)補後端的穿越與讀取 ACL，例如由模型檔擁有者執行 `setfacl -R -m u:20001:rX "$STUDYDY_DATA_DIR/models/unlimited-ocr"`，其中 shell 變數須指向實際的資料根，UID 須與設定一致。ACL 與唯讀掛載**待步 14 實測**。

**啟動前先備妥其餘模型。** 以下使用預設資料根，請依 `STUDYDY_DATA_DIR` 調整。用有 Gemma 存取權的帳號登入 Hugging Face CLI。模型服務只讀本機檔案。

~~~bash
hf auth login
hf download google/gemma-4-31B-it-qat-w4a16-ct --revision 52f3f65bc7a02d555763bc923bd1d9094898219d --local-dir data/models/gemma
~~~

| 主機路徑 | 容器內唯讀路徑與內容 |
| --- | --- |
| `data/models/gemma` | vLLM 的 `/models/gemma` |
| `data/models/podcast/CosyVoice` | `/models/podcast/CosyVoice`，含 `third_party/Matcha-TTS` |
| `data/models/podcast/cosyvoice3` | `/models/podcast/cosyvoice3`，放 `FunAudioLLM/Fun-CosyVoice3-0.5B-2512` 和相符的 `llm.rl.pt` |
| `data/models/podcast/whisper` | `/models/podcast/whisper`，放 `dropbox-dash/faster-whisper-large-v3-turbo` 的 CTranslate2 快照 |
| `ops/podcast/voices/host.wav`、`ops/podcast/voices/guest.wav` | `/voices/host.wav`、`/voices/guest.wav` |

媒體服務帳號須能讀取掛載的檔案與穿越目錄。從專案根目錄執行下列命令。CosyVoice 與 Matcha-TTS 依上游 Git 快照固定。Whisper 使用 faster-whisper 對應的模型庫，該庫已搬到 `dropbox-dash`。聲音檔已隨專題提供，雜湊見[素材台帳](../THIRD_PARTY_CONTENT.md#podcast-參考聲音與影音測試素材)。

~~~bash
mkdir -p data/models/podcast
git clone https://github.com/QwenAudio/CosyVoice.git data/models/podcast/CosyVoice
git -C data/models/podcast/CosyVoice checkout --detach ace7c47f41bbd303aa6bf1ea80e6f9fbd595cd40
git -C data/models/podcast/CosyVoice submodule update --init --recursive third_party/Matcha-TTS
git -C data/models/podcast/CosyVoice ls-tree HEAD third_party/Matcha-TTS
git -C data/models/podcast/CosyVoice/third_party/Matcha-TTS rev-parse HEAD

hf download FunAudioLLM/Fun-CosyVoice3-0.5B-2512 --revision 29e01c4e8d000f4bcd70751be16fa94bf3d85a18 --local-dir data/models/podcast/cosyvoice3
hf download dropbox-dash/faster-whisper-large-v3-turbo --revision 0c94664816ec82be77b20e824c8e8675995b0029 --local-dir data/models/podcast/whisper

sha256sum -c <<'EOF'
74d34b01a80c7154670ae75ac372d1b1712c78bceae9f467eb9f1f6f61ec764f  data/models/podcast/cosyvoice3/llm.rl.pt
e76620f83d5f5b69efd3d87e3dc180c1bd21df9fbebacfd4335e5e1efcc018da  data/models/podcast/whisper/model.bin
843b46c575f27b9bda5163c877783510687ab13382f47620e5e60aea0b6647ff  ops/podcast/voices/host.wav
f63c82e605f76e57440294595ddc4f5f4aa15e4e9f365a15cc8981f6b551df70  ops/podcast/voices/guest.wav
EOF
~~~

上游公開的 Matcha-TTS 子模組版本為 `dd9105b34bf2be2230f4aa1e4769fb586a3c824e`。該值與上述 CosyVoice commit 的 Git 子模組記錄是否一致仍待核定。下載後用上述兩個 Git 指令比對，子模組以所固定的 CosyVoice commit 內記錄的版本為準。CosyVoice 官方快照已含 `llm.rl.pt`。[CosyVoice 原始碼](https://github.com/QwenAudio/CosyVoice/commit/ace7c47f41bbd303aa6bf1ea80e6f9fbd595cd40) · [Matcha-TTS 子模組](https://github.com/QwenAudio/CosyVoice/tree/main/third_party) · [CosyVoice 權重](https://huggingface.co/FunAudioLLM/Fun-CosyVoice3-0.5B-2512/blob/29e01c4e8d000f4bcd70751be16fa94bf3d85a18/llm.rl.pt) · [Whisper 權重](https://huggingface.co/dropbox-dash/faster-whisper-large-v3-turbo/blob/0c94664816ec82be77b20e824c8e8675995b0029/model.bin)

Compose 採用官方 CUDA 13.0 預設標籤 `v0.28.0`，並固定多架構映像摘要。映像內的 Python、vLLM、torch 與 Transformers 版本是否完全符合 [runtime lock](../local_ai/runtime-lock.json) 仍待核定。請在驗收環境執行下列指令。 [vLLM 發行說明](https://github.com/vllm-project/vllm/releases/tag/v0.28.0) · [Docker Hub 映像摘要](https://hub.docker.com/layers/vllm/vllm-openai/v0.28.0/images/sha256-2a7cde230b59f3ce6cab33dd245ba6bee41aa87b38c9fe84f966ff24016813ce)

~~~bash
docker buildx imagetools inspect vllm/vllm-openai:v0.28.0@sha256:61fc8a896b0a4fbbbdc063bc4b0dbc25ce98e02b5050c24aeb7830ac02039b14
docker run --rm --entrypoint python vllm/vllm-openai:v0.28.0@sha256:61fc8a896b0a4fbbbdc063bc4b0dbc25ce98e02b5050c24aeb7830ac02039b14 -c 'import sys, vllm, torch, transformers; print(sys.version, vllm.__version__, torch.__version__, transformers.__version__)'
~~~

媒體映像的 CTranslate2、CUDA 12 cuBLAS 與 cuDNN 9 精確版號待核定。以下從乾淨建置查實際解析結果，再以同一映像驗證 GPU 辨識。CosyVoice 清單中的 torch 與 torchaudio 也需一併驗證載入和實際合成。

~~~bash
docker compose build --no-cache podcast-provider
docker compose run --rm --no-deps --entrypoint /opt/media/bin/python podcast-provider -c 'from importlib.metadata import version; import ctranslate2; print(*(version(p) for p in ("ctranslate2", "nvidia-cublas-cu12", "nvidia-cudnn-cu12"))); print(ctranslate2.get_cuda_device_count())'
docker compose run --rm --no-deps --entrypoint /opt/tts/bin/python podcast-provider -c 'import torch, torchaudio; print(torch.__version__, torchaudio.__version__, torch.cuda.is_available())'
~~~

版本和掛載確認後，以空快取驗收完整推論。可先執行 `docker compose config --quiet` 檢查設定。

啟動及查看 Compose 狀態**待步 14 實測**。預期 init 正常退出，PostgreSQL 與 backend 通過健康檢查，frontend 持續運行。

~~~bash
docker compose up -d --wait
docker compose ps
~~~

網站：http://127.0.0.1:4173。Nginx 代理同源 /v1 API；[OpenAPI](http://127.0.0.1:4173/v1/openapi.json)提供實際契約。模型、套件與請求設定以 [runtime-lock.json](../local_ai/runtime-lock.json) 為準。

Gemma 的專案預設 context 為 65,536 tokens，包含輸入與輸出；服務端須配置相同的 `--max-model-len 65536`，preflight／tokenize 仍核對服務實際回報。新教材分析採獨立子圖，每批新增輸入目標為 4,096 tokens、最多八路併行，單一原文 block 不截斷。輸出上限維持 32,768，教材至少保留 8,192、評量至少保留 16,384 tokens 的輸出空間。尚未驗證滿載顯存用量。

init 建立資料目錄及權限；後端依序核對 migration checksum、套用待執行版本，再啟動 API 與 worker。重跑不重建已有帳號或清空資料。登入、已保存資料讀取、上傳與轉檔不需語意模型。

交件版以 [0001_school.sql](../backend/migrations/0001_school.sql) 初始化空資料庫。基準發布後固定，後續變更從 0002 起追加 SQL。

查看日誌與停止試用服務的 Compose 指令**待步 14 實測**。

~~~bash
docker compose logs --tail 100 backend
docker compose down
~~~

down 不刪除持久資料。只有另設公開入口時，才需要配置 TLS、正確 origin 與 Secure cookie。

## 資料、備份與還原

STUDYDY_DATA_DIR 包含 artifacts／postgres 及 models/unlimited-ocr。.env須另行安全保存。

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

Gemma 可用時再執行整合檢查。它先查詢語意服務的健康、版本、模型與 tokenizer 容量，成功後才載入 OCR。預期輸出含 `"status": "succeeded"`。**Gemma 真機流程未驗證。**

~~~bash
docker compose exec backend /app/backend/.venv/bin/python -m runtime.infra.local_runtime verify
~~~

不需模型的驗證見[測試](testing.md)。啟動失敗先看 backend／init logs、資料權限、資料庫與沙箱。模型操作失敗時核對服務位址與 runtime lock，並在 artifact root 下的私人 `failures/` 查找[失敗診斷](limitations.md#模型與學習品質)。展開後的 Compose config 可能含有秘密，請勿輸出。

### 補建讀取索引

保存必要備份與實際映像身分後，使用新建的 backend image 執行：

```bash
docker compose run --rm --no-deps backend prepare-read-indexes
```

此命令先套用 migration，再逐版本驗證並補建缺少的導覽、學習與概念讀取索引，同時從 canonical Evidence 補回關係缺少的原文、頁碼與來源位置；可重跑、不呼叫模型，完成後重跑回報 0。教材、revision、原檔及學習紀錄不重寫。不要在一般 GET 交易內補建大型索引；缺少索引的正常讀取回報 `KNOWLEDGE_STRUCTURE_UNAVAILABLE`，不隱式寫入。

## 本機 Podcast provider

Compose 將後端接到 `http://podcast-provider:18010`。媒體容器以 `podcast-work` 磁碟卷保存快取、工作日誌與影音暫存。`/health` 只檢查 HTTP 服務。

從 backend 容器送合成講稿檢查連線、token 和 TTS。成功時開啟輸出的 WAV 聽兩段聲音。字幕、播放與影片由完整流程另外驗收。**待步 14 實測。**

~~~bash
docker compose exec -T backend /app/backend/.venv/bin/python - <<'PYTHON' > "/tmp/podcast-smoke.wav"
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

文字生成僅使用 runtime lock 指定的 Gemma；模型服務離線時 AI 生成不可用，登入、閱讀已存內容及作答仍可使用。已保存內容的模型身分、來源、快照與 hash 保持不變；舊模型工作不得冒用新模型身分續送。

語音問答共用 Podcast 的 CosyVoice TTS；本機 STT 使用 faster-whisper large-v3-turbo（CPU int8）。provider 以 `STUDYDY_STT_PYTHON`、`STUDYDY_STT_MODEL_DIR` 指定獨立環境與模型；錄音在 worker 處理後清除；回答音訊保存在資料庫，經需登入的問答音訊端點讀取。問答與研究各有獨立 worker；TTS、STT／對齊依 provider 的鎖排程，取消須傳至在途子程序，失敗如實回報。

教材的音訊、影片音軌與沒有上傳者字幕的 YouTube 也用同一個 STT 環境與模型，由 provider 的 `/media-transcribe` 啟動 [transcribe_media.py](../ops/podcast/transcribe_media.py)：顯示卡 `int8_float16`、批次 8，與 CosyVoice 共用 GPU 鎖，不佔用語音問答的 CPU 辨識鎖。音訊在 provider 暫存目錄處理完即刪除。後端以 base64 傳送 16 kHz Opus（2 小時約 40 MB），provider 對此路徑接受最大 66 MB 請求。

問答分為文字與語音模式。新文字問題在教材回答完成後即可閱讀，不產生 TTS；新錄音辨識完成後自動回答、產生語音，無須再次送出，辨識文字保留在對話中。新回答整份核對完成才切句配音；第一句完成即可播放，完整音訊等全部句子完成後才提供。失敗或取消不跳過句子假裝完成。畫面顯示實際工作階段；只有本次錄音或明確重試的語音回答會嘗試自動播放。瀏覽器阻擋播放時保留完成的文字與音訊，提示「語音回答已完成，點擊播放」。切換模式、路由、帳號或取消會停止播放及清除自動播放意圖；重新載入不自動播放歷史回答。

[0001_school.sql](../backend/migrations/0001_school.sql) 建立語音對話、問答與 nullable `voice_turns.mode`／`context` 欄位，新問題由文字／錄音入口決定模式。工程測試不代表真實 STT／TTS、麥克風或各裝置播放品質已驗收。

## 後端專用 UID

後端與 OCR 子程序使用 `STUDYDY_BACKEND_UID`，與主機開發工作分開計算 NPROC。`STUDYDY_UID/GID` 保留給資料管理者及下載工具。Podcast provider 與 backend 透過 HTTP JSON／bytes/base64 交接，不直接共用 artifacts。

首次啟動前，由 `STUDYDY_UID/GID` 對應的主機資料管理者建立資料根，mode 設為 0700，避免 Docker 以 root 建立綁定目錄。init 保留既有資料根、模型與 PostgreSQL 目錄權限，設定 artifacts 根為後端 UID、0700。主機管理者可經 API 或用後端服務身分的受控命令存取 artifacts。

OCR 權重保留下載工具的 owner 與唯讀掛載，只授予後端 UID 所需的穿越與讀取 ACL。重下載後重新核對 ACL。
