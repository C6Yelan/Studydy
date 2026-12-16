# 工具鏈與交付方式

[光碟安裝指南](../readme.txt) · [安裝與啟動](getting-started.md) · [驗收證據](testing.md#交件驗收證據)

## 主機工具與安裝順序

從光碟還原及使用網站時，主機只需安裝下表的工具。版本欄標出交件版指定的版本或支援下限。各容器的精確版本由映像摘要與套件鎖檔固定。

| 順序 | 工具與版本 | 安裝與核對 |
| --- | --- | --- |
| 1 | x86_64 Linux 或 Windows WSL2 | 解壓到支援 Linux 權限及非特權使用者命名空間的檔案系統。Windows 用 `wsl -l -v` 確認發行版為 WSL 2。 [Microsoft 安裝指引](https://learn.microsoft.com/windows/wsl/install) |
| 2 | NVIDIA 驅動，支援 CUDA 13.0 | 原生 Linux 使用 580.65.06 或更新版本。WSL2 在 Windows 安裝對應驅動，由 Linux 環境執行 `nvidia-smi` 核對。 [NVIDIA 驅動下載](https://www.nvidia.com/en-us/drivers/)、[CUDA 13.0 版本說明](https://docs.nvidia.com/cuda/archive/13.0.0/cuda-toolkit-release-notes/)、[WSL2 GPU 安裝指引](https://docs.nvidia.com/cuda/wsl-user-guide/) |
| 3 | Docker Engine 28.3.0 以上、Docker Compose V2 | 在 Linux 環境依發行版官方指引裝 Engine 與 Compose 外掛。啟動 Docker 後以 `docker version` 核對 Client 與 Server，並執行 `docker compose version`。 [Docker Engine 安裝](https://docs.docker.com/engine/install/)、[Compose 外掛安裝](https://docs.docker.com/compose/install/linux/) |
| 4 | NVIDIA Container Toolkit，建議 1.18.2 以上 | 安裝在 Docker daemon 所在的 Linux 環境。執行 `nvidia-ctk --version`，並用 `nvidia-ctk cdi list` 確認 `nvidia.com/gpu=all`。 [Toolkit 安裝](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html)、[NVIDIA CDI 設定](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/cdi-support.html) |
| 5 | Bash、OpenSSL、unzip、GNU coreutils 與瀏覽器 | 用發行版的套件管理員安裝缺少的工具。執行 `openssl version`、`unzip -v`、`sha256sum --version`，再依 [readme.txt](../readme.txt) 核對光碟檔案與啟動網站。 |

CDI 是 Docker 將 GPU 裝置提供給容器的介面。Docker Engine 28.3.0 起預設啟用 CDI，會從主機的 `/etc/cdi` 和 `/var/run/cdi` 讀取裝置設定。若清單缺少 GPU，先確認 `nvidia-smi` 顯示裝置。有 systemd 的主機可用 `sudo systemctl restart nvidia-cdi-refresh.service` 重新產生設定。無 systemd 時依 NVIDIA 指引使用 `sudo nvidia-ctk cdi generate --output=/var/run/cdi/nvidia.yaml`，再執行 `nvidia-ctk cdi list`。 [Docker CDI 設定](https://docs.docker.com/reference/cli/dockerd/#configure-cdi-devices)、[NVIDIA CDI 設定](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/cdi-support.html)

## 容器與開發工具版本

| 用途 | 版本與來源 | 如何核對 |
| --- | --- | --- |
| 後端與 Office 轉檔 | Python 3.12.15、uv 0.13.5、LibreOffice 26.2.5.2。 [後端 Dockerfile](../ops/docker/backend.Dockerfile)、[Python 套件鎖檔](../backend/uv.lock) | 啟動後端後執行 `docker compose exec backend /app/backend/.venv/bin/python --version`、`docker compose exec backend uv --version` 及 `docker compose exec backend libreoffice --version`。 |
| 網站建置及供應 | 建置使用 Node.js 24 映像，網站容器使用 Nginx 1.30.9。 [前端 Dockerfile](../ops/docker/frontend.Dockerfile)、[npm 套件鎖檔](../frontend/package-lock.json) | 比對 Dockerfile 的映像標籤與摘要。啟動前端後執行 `docker compose exec frontend nginx -v`。 |
| 資料庫 | PostgreSQL 18.7，使用 Compose 固定映像。 [Compose](../compose.yaml) | 啟動後執行 `docker compose exec postgres postgres --version`。 |
| 主機開發及自動化測試 | 可用 uv 0.13.5 安裝 Python 3.12.15，使用 Node.js 24 與其 npm。瀏覽器測試使用專案固定的 Playwright 1.64.1。 [uv 安裝](https://docs.astral.sh/uv/getting-started/installation/)、[Python 下載](https://www.python.org/downloads/)、[Node.js 下載](https://nodejs.org/en/download)、[測試環境](testing.md#環境與執行入口) | 執行 `uv --version`、`uv python install 3.12.15`、`uv run --no-project --python 3.12.15 python --version`、`node --version` 和 `npm --version`，再按測試文件安裝鎖定依賴及瀏覽器。 |
| 模型下載與 GitHub 安裝 | 手動下載 Hugging Face 模型可使用 `huggingface_hub` 0.36.2 的 `hf`。GitHub clone 或下載 CosyVoice 原始碼時需 Git。 [Hugging Face CLI 安裝](https://huggingface.co/docs/huggingface_hub/guides/cli)、[Git 安裝](https://git-scm.com/install/) | 執行 `hf --version`，也可用 `uvx --from huggingface_hub==0.36.2 hf --version` 核對。需 Git 時執行 `git --version`。 |

## 模型、權限與硬體

所有模型及權重按固定版本下載，使用指令見各功能的操作連結。下載前確認模型的存取條款。後端和媒體服務透過唯讀掛載讀取權重，容器服務帳號須可讀取檔案及進入父目錄。

| 功能 | 容器及模型 | 硬體與驗收 |
| --- | --- | --- |
| 還原 demo、登入、瀏覽已保存成果及 Office 來源預覽 | PostgreSQL、後端及前端。Office 轉檔所需 LibreOffice、Bubblewrap 及字型在後端映像內。模型權重免下載。 | 後端仍須 NVIDIA CDI 裝置。按[還原與操作指南](submission-restore.md)啟動，核對帳號、教材及來源預覽。 |
| 獨立 OCR | 依鎖檔下載 Unlimited-OCR 到 `data/models/unlimited-ocr`，以 `setfacl` 授予後端 UID 讀取權限。 [下載與權限設定](getting-started.md#建置與下載-ocr)、[模型來源](https://huggingface.co/baidu/Unlimited-OCR) | 使用 GPU，依[載入檢查](getting-started.md#驗證與排錯)確認出現 `OCR model loaded`。 |
| 獨立配音 | 媒體服務使用 CosyVoice、鎖定的 Matcha-TTS 子模組及 CosyVoice3 權重。兩份參考聲音隨程式碼附上。 [下載與版本核對](getting-started.md#準備-cosyvoice)、[模型來源](https://huggingface.co/FunAudioLLM/Fun-CosyVoice3-0.5B-2512) | 使用 GPU。可用[合成講稿](getting-started.md#本機-podcast-provider)核對兩種角色的 WAV。 |
| 獨立語音辨識 | 媒體服務使用 CTranslate2 版 Whisper large-v3-turbo。 [下載與權重核對](getting-started.md#準備-whisper)、[模型來源](https://huggingface.co/dropbox-dash/faster-whisper-large-v3-turbo) | 使用 GPU。用[合成音訊](getting-started.md#語音辨識)確認回應的裝置為 `cuda`，且文字與時間可對照原句。 |
| 完整生成 | 上述模型加上 vLLM 服務中的 Gemma 4 31B。用可存取模型的 Hugging Face 帳號，依[安裝指令](getting-started.md#啟動語意模型)登入並下載指定快照。連網研究另需外部搜尋與下載。 [模型來源](https://huggingface.co/google/gemma-4-31B-it-qat-w4a16-ct) | 需單張 64 GiB 級 NVIDIA GPU、64 GiB RAM、150 GiB SSD。48 GiB 顯存同時載入文字模型、OCR 與語音時偏緊。 [整合檢查](getting-started.md#驗證與排錯)、[真機限制](limitations.md#單機模型依賴) |

第一次建置需能存取容器登錄站、系統套件來源與 Python／npm 套件來源。下載模型另需存取 Hugging Face，CosyVoice 程式與子模組來自 GitHub。請在建置前用 `df -h .` 和 `docker info --format '{{.DockerRootDir}}'` 確認專案和 Docker 儲存所在磁碟有足夠空間，包含解壓教材、映像、建置快取與模型。既有的獨立模型實測環境與觀察結果見[交件驗收證據](testing.md#交件驗收證據)。

## vLLM 映像核對

2026-12-16 已在 [Compose 固定映像](../compose.yaml) `vllm/vllm-openai:v0.28.0` 中實測版本，對照 [runtime-lock.json](../local_ai/runtime-lock.json) 的 `semantic_service.server`。

| 項目 | 容器實測 | 鎖檔 |
| --- | --- | --- |
| Python | 3.12.3 | 3.12 |
| vLLM | 0.28.0 | 0.28.0 |
| torch | 2.13.0+cu130 | 2.13.0+cu130 |
| Transformers | 5.15.1 | 5.15.1 |
| CUDA | 13.0 | 13.0 |

各項符合鎖檔，Python 也符合鎖定的 3.12 系列。重查指令見[驗證與排錯](getting-started.md#驗證與排錯)。Gemma 載入及完整生成的真機驗收狀態另見[單機模型依賴](limitations.md#單機模型依賴)。

## 光碟隨附與自行下載

- 隨附 Studydy 原創程式碼、文件與授權檔。MIT 授權的原創程式可依條款再散布，需保留授權與著作權聲明。隨附的第三方元件依各自的授權通知使用。 [授權](../LICENSE)、[第三方內容](../THIRD_PARTY_CONTENT.md)
- `submission/` 的示範教材、成品、資料庫與 demo 帳密供交件評審使用。另行散布教材與成品須有相應權利。
- 作業系統、NVIDIA 驅動與 Toolkit、Docker、工具安裝程式、容器映像及建置套件，依本頁的官方來源自行安裝或由建置流程下載。模型權重由評審按驗收需求自行下載，含可公開下載的權重。另行散布工具、映像或權重時，依各發行者的授權與模型適用條款確認。
