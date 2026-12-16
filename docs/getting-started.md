# 安裝與啟動

[文件入口](../README.md) · [硬體與限制](limitations.md#主機需求) · [驗收證據](testing.md#交件驗收證據)

## 乾淨環境試用

### 光碟 ZIP

把 ZIP 完整解壓到 Linux 檔案系統中可寫入的位置，進入含 `compose.yaml` 的根目錄。光碟附程式碼與 `submission/`，初次建置容器與下載模型仍需網路。依根目錄的 [readme.txt](../readme.txt) 操作，或先從根目錄核對 v1.0.0 程式碼，再按下方共用步驟安裝。核對清單中的每個檔案應顯示 `OK`，完整提交識別碼見 `submission/README.txt`。

~~~bash
sha256sum -c submission/SOURCE-SHA256SUMS
~~~

### GitHub clone

以交件提供的 Git 網址執行下列命令，再從下載的程式庫根目錄繼續。取得光碟的 `submission/` 後可[還原 demo](submission-restore.md)，使用空資料庫則可[註冊帳號](usage.md#首次註冊)。

~~~bash
git clone --branch v1.0.0 "交件程式庫網址" studydy-school
cd studydy-school
git rev-parse HEAD
git rev-parse 'v1.0.0^{commit}'
~~~

兩個 `git rev-parse` 指令輸出的提交應相同。有交件資料包時，再與 `submission/README.txt` 比對。

### 共用安裝步驟

首次下載容器映像、依賴與模型需要連網。環境安裝順序、官方下載及開發用工具見[工具鏈與交付方式](toolchain.md)。主機需備妥 OpenSSL。

- 下載 Hugging Face 模型需 `hf`（`huggingface_hub` 命令列工具）。也可將下方的 `hf` 換成 `uvx --from huggingface_hub==0.36.2 hf`，無須主機系統管理員權限。
- 設定 OCR 權限需 `setfacl`（`acl` 套件）。也可用[臨時容器設定權限](#建置與下載-ocr)，無須在主機安裝套件。

1. 依[主機需求](limitations.md#主機需求)安裝驅動、Docker 和 NVIDIA Container Toolkit。執行下列命令，確認 Docker 可連線且列出 `nvidia.com/gpu=all`。後端容器在瀏覽 demo 時也需要此裝置。表列的顯存、記憶體與磁碟容量適用於完整生成。
2. 完成[設定](#設定)及[初始化資料目錄](#初始化資料目錄)。
3. 從[按驗收項目啟動](#按驗收項目啟動)選擇要驗收的功能，依該列準備模型及啟動服務。使用 demo 時，先在空資料庫[還原交件資料包](submission-restore.md)。

~~~bash
nvidia-smi
docker version
docker compose version
nvidia-ctk --version
nvidia-ctk cdi list
~~~

在 WSL 上，若 `nvidia-smi` 不在 `PATH`，請執行 `/usr/lib/wsl/lib/nvidia-smi`。

## 設定

~~~bash
cp .env.example .env
chmod 600 .env
id -u
id -g
openssl rand -hex 32
~~~

編輯 `.env`。以 `id -u`、`id -g` 的結果分別設定 `STUDYDY_UID`、`STUDYDY_GID`。用三次 `openssl rand -hex 32` 的不同輸出分別填入 `POSTGRES_PASSWORD`、`VLLM_API_KEY`、`STUDYDY_PODCAST_PROVIDER_TOKEN`。媒體服務的 token 至少 32 字元。

| 設定 | 預設與用途 |
| --- | --- |
| `STUDYDY_PORT`、`STUDYDY_PUBLIC_ORIGIN` | 本機入口為 `http://127.0.0.1:4173`。若埠號已使用，兩項一起改。保留 `STUDYDY_SECURE_COOKIE=false` 供本機 HTTP 登入。 |
| `COMPOSE_PROJECT_NAME`、`STUDYDY_DATA_DIR` | 預設為 `studydy`、`./data`。同機已有另一份安裝時，選不同的專案名稱和一個新的資料目錄。 |
| `STUDYDY_BACKEND_UID` | 後端存取教材與成品的容器 UID，預設 20001。 |

還原光碟 demo 時，把 `submission/demo-login.env` 的兩行複製到 `.env`，取代 `STUDYDY_DEMO_LOGIN_EMAIL`、`STUDYDY_DEMO_LOGIN_PASSWORD` 的空白設定行。兩項都有值時，登入頁會顯示 demo Email 與密碼。帳密也可從 `submission/demo-login.txt` 取得。

研究服務的選填設定見[連網研究](limitations.md#連網研究)。將 `.env` 留在本機。

## 初始化資料目錄

以下指令使用預設資料目錄 `./data`。若改過設定，在初始化及模型下載指令中用實際目錄取代。每個新的資料目錄初始化一次。

~~~bash
mkdir -m 700 data
docker compose config --quiet
docker compose build init
docker compose run --rm init
~~~

`init` 建立資料庫、模型及教材檔案的目錄。

## 按驗收項目啟動

在新 Compose 專案依下表選擇。若要從完整生成切換到獨立驗收，先用 `docker compose down` 停止原本啟動的服務，釋放模型占用的資源。持久資料仍留在資料目錄。

| 驗收項目 | 常駐服務 | 模型準備與驗收結果 |
| --- | --- | --- |
| 還原 demo、登入與瀏覽已保存成果 | `postgres`、`backend`、`frontend` | 無須下載模型。先[還原資料包](submission-restore.md)，再[啟動網站](#啟動網站)。資料庫與後端應健康，前端應持續運行。登入後可開啟已保存的教材、練習紀錄與媒體。 |
| 獨立 OCR | `postgres`、`backend` | [建置與下載 OCR](#建置與下載-ocr)，待兩個服務健康後執行[OCR 載入檢查](#驗證與排錯)。預期印出 `OCR model loaded`。 |
| 獨立配音 | `postgres`、`backend`、`podcast-provider` | 準備 [CosyVoice 與兩份參考聲音](#準備-cosyvoice)，待三個服務健康後用[合成講稿驗收配音](#本機-podcast-provider)。預期 WAV 可播放並聽到兩個角色。 |
| 獨立語音辨識 | `postgres`、`backend`、`podcast-provider` | 準備 [Whisper](#準備-whisper)，待三個服務健康後用[合成音訊驗收辨識](#語音辨識)。預期回傳 GPU 辨識的逐段文字與起訖時間。 |
| 完整生成 | `postgres`、`backend`、`frontend`、`vllm`、`podcast-provider`、`research-search` | 準備上述模型與 [Gemma](#啟動語意模型)，再[啟動完整服務](#啟動完整服務)並執行整合模型檢查。 |

Compose 也會執行一次性的 `init`。以 `docker compose ps -a` 核對選用的服務，預期 `init` 正常退出。健康檢查確認服務已就緒，OCR 載入、配音與辨識結果各由對應的驗收指令確認。

## 建置與下載 OCR

以下使用預設資料目錄 `./data` 和後端 UID 20001。若改過設定，用實際值取代。

~~~bash
docker compose build backend
docker compose run --rm --no-deps download-ocr
setfacl -R -m u:20001:rX data/models/unlimited-ocr
~~~

下載工具依[執行設定鎖檔](../local_ai/runtime-lock.json)取得 Unlimited-OCR，後端以唯讀方式載入。最後一行授予後端瀏覽模型目錄與讀取檔案的權限。

若主機沒有 `setfacl`，可用下列臨時容器取代上方的 `setfacl` 指令。

~~~bash
docker run --rm --mount "type=bind,source=$PWD/data/models/unlimited-ocr,target=/models" \
  alpine:3.22 sh -c 'apk add --no-cache acl && setfacl -R -m u:20001:rX /models'
~~~

## 啟動語意模型

完整生成前，先向 Hugging Face 取得 Gemma 模型的存取權，再用 Hugging Face CLI（`hf`）登入並下載。Compose 固定 vLLM `v0.28.0` 的映像摘要與 65,536 tokens 的上下文容量。版本與唯讀掛載設定見 [Compose](../compose.yaml)及[執行設定鎖檔](../local_ai/runtime-lock.json)。

~~~bash
hf auth login
hf download google/gemma-4-31B-it-qat-w4a16-ct --revision 52f3f65bc7a02d555763bc923bd1d9094898219d --local-dir data/models/gemma
~~~

## 準備 CosyVoice

備妥 Hugging Face CLI（`hf`），從專案根目錄執行下列命令。媒體服務帳號須能讀取唯讀掛載中的檔案與穿越目錄。聲音檔已隨專題提供，雜湊見[素材台帳](../THIRD_PARTY_CONTENT.md#podcast-參考聲音與影音測試素材)。

~~~bash
mkdir -p data/models/podcast
git clone https://github.com/QwenAudio/CosyVoice.git data/models/podcast/CosyVoice
git -C data/models/podcast/CosyVoice checkout --detach ace7c47f41bbd303aa6bf1ea80e6f9fbd595cd40
git -C data/models/podcast/CosyVoice submodule update --init --recursive third_party/Matcha-TTS
git -C data/models/podcast/CosyVoice ls-tree HEAD third_party/Matcha-TTS
git -C data/models/podcast/CosyVoice/third_party/Matcha-TTS rev-parse HEAD

hf download FunAudioLLM/Fun-CosyVoice3-0.5B-2512 --revision 29e01c4e8d000f4bcd70751be16fa94bf3d85a18 --local-dir data/models/podcast/cosyvoice3

sha256sum -c <<'EOF'
74d34b01a80c7154670ae75ac372d1b1712c78bceae9f467eb9f1f6f61ec764f  data/models/podcast/cosyvoice3/llm.rl.pt
843b46c575f27b9bda5163c877783510687ab13382f47620e5e60aea0b6647ff  ops/podcast/voices/host.wav
f63c82e605f76e57440294595ddc4f5f4aa15e4e9f365a15cc8981f6b551df70  ops/podcast/voices/guest.wav
EOF
~~~

CosyVoice 使用指定 commit 內記錄的 Matcha-TTS 子模組版本。來源與檔案版本可對照 [CosyVoice 原始碼](https://github.com/QwenAudio/CosyVoice/commit/ace7c47f41bbd303aa6bf1ea80e6f9fbd595cd40)與[權重](https://huggingface.co/FunAudioLLM/Fun-CosyVoice3-0.5B-2512/blob/29e01c4e8d000f4bcd70751be16fa94bf3d85a18/llm.rl.pt)。

## 準備 Whisper

用 Hugging Face CLI 下載 faster-whisper 對應的 CTranslate2 模型快照。媒體服務從唯讀掛載讀取[權重](https://huggingface.co/dropbox-dash/faster-whisper-large-v3-turbo/blob/0c94664816ec82be77b20e824c8e8675995b0029/model.bin)，其帳號須能讀取檔案與穿越目錄。

~~~bash
hf download dropbox-dash/faster-whisper-large-v3-turbo --revision 0c94664816ec82be77b20e824c8e8675995b0029 --local-dir data/models/podcast/whisper
sha256sum -c <<'EOF'
e76620f83d5f5b69efd3d87e3dc180c1bd21df9fbebacfd4335e5e1efcc018da  data/models/podcast/whisper/model.bin
EOF
~~~

## 啟動網站

若要試用 demo，請先完成[資料包還原](submission-restore.md)。

~~~bash
docker compose up -d --build --wait postgres backend frontend
docker compose ps -a
~~~

預期 `init` 正常退出，`postgres` 與 `backend` 健康，`frontend` 持續運行。後端用[交件版初始結構](../backend/migrations/0001_school.sql)初始化空資料庫，或核對還原後的資料庫版本。

開啟 `http://127.0.0.1:4173`，依[評審使用指南](usage.md)操作。使用空資料庫時，可依[首次註冊](usage.md#首次註冊)建立帳號。停止試用時執行 `docker compose down`，持久資料仍留在資料目錄。

## 啟動完整服務

完成 [OCR](#建置與下載-ocr)、[Gemma](#啟動語意模型)、[CosyVoice](#準備-cosyvoice)與 [Whisper](#準備-whisper)的準備後，啟動全部常駐服務。

~~~bash
docker compose up -d --build --wait
docker compose ps -a
~~~

預期 `init` 正常退出，`postgres`、`backend`、`vllm`、`podcast-provider` 與 `research-search` 健康，`frontend` 持續運行。第一次載入 Gemma 需等候模型就緒，再做下節的整合檢查。

## 驗證與排錯

啟動失敗時可用 `docker compose logs --tail 100 init postgres backend vllm podcast-provider` 查看對應服務。後端啟動前會檢查轉檔沙箱、資料庫與版本。

單獨驗證 OCR 時，先[下載權重](#建置與下載-ocr)，再啟動 `postgres` 與 `backend`。兩個服務健康後，在後端空閒時執行載入檢查，核對 OCR 掛載、讀取權限與 GPU 載入。預期印出 `OCR model loaded`。

~~~bash
docker compose up -d --wait postgres backend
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

Gemma 可用時再執行整合檢查。它先查詢語意服務的健康、版本、模型與 tokenizer 容量，成功後才載入 OCR。預期輸出含 `"status": "succeeded"`。

~~~bash
docker compose exec backend /app/backend/.venv/bin/python -m runtime.infra.local_runtime verify
~~~

已核對的 vLLM 套件與 CUDA 版本見[工具鏈](toolchain.md#vllm-映像核對)。以下指令可重查映像與套件。

~~~bash
docker buildx imagetools inspect vllm/vllm-openai:v0.28.0@sha256:61fc8a896b0a4fbbbdc063bc4b0dbc25ce98e02b5050c24aeb7830ac02039b14
docker run --rm --entrypoint python vllm/vllm-openai:v0.28.0@sha256:61fc8a896b0a4fbbbdc063bc4b0dbc25ce98e02b5050c24aeb7830ac02039b14 -c 'import sys, vllm, torch, transformers; print(sys.version, vllm.__version__, torch.__version__, transformers.__version__, torch.version.cuda)'
~~~

乾淨建置媒體映像，記錄套件版本和可見的 GPU。

~~~bash
docker compose build --no-cache podcast-provider
docker compose run --rm --no-deps --entrypoint /opt/media/bin/python podcast-provider -c 'from importlib.metadata import version; import ctranslate2; print(*(version(p) for p in ("ctranslate2", "nvidia-cublas-cu12", "nvidia-cudnn-cu12"))); print(ctranslate2.get_cuda_device_count())'
docker compose run --rm --no-deps --entrypoint /opt/tts/bin/python podcast-provider -c 'import torch, torchaudio, torchcodec; print(torch.__version__, torchaudio.__version__, torchcodec.__version__, torch.cuda.is_available())'
~~~

## 本機 Podcast provider

先[準備 CosyVoice](#準備-cosyvoice)，再啟動 `postgres`、`backend` 與 `podcast-provider`。三個服務健康後，從後端容器送一份合成講稿，核對媒體服務憑證與配音。成功時播放輸出的 WAV，應聽到兩段由不同角色朗讀的句子。

~~~bash
docker compose up -d --build --wait postgres backend podcast-provider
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

## 語音辨識

先[準備 Whisper](#準備-whisper)，再啟動 `postgres`、`backend` 與 `podcast-provider`。三個服務健康後，從後端容器把[合成測試音訊](../frontend/e2e/fixtures/voice/README.md)送到教材音訊辨識入口。預期 JSON 的 `device` 為 `"cuda"`，`segments` 含可對照錄音原句的文字與起訖時間。

~~~bash
docker compose up -d --build --wait postgres backend podcast-provider
docker compose exec -T backend /app/backend/.venv/bin/python -c '
import base64
import json
import os
import sys
from urllib.request import Request, urlopen

request = Request(
    os.environ["STUDYDY_PODCAST_PROVIDER_URL"].rstrip("/") + "/media-transcribe",
    data=json.dumps({"audio": base64.b64encode(sys.stdin.buffer.read()).decode()}).encode(),
    headers={
        "Authorization": "Bearer " + os.environ["STUDYDY_PODCAST_PROVIDER_TOKEN"],
        "Content-Type": "application/json",
    },
)
with urlopen(request) as response:
    print(json.dumps(json.load(response), ensure_ascii=False, indent=2))
' < frontend/e2e/fixtures/voice/speech.wav
~~~
