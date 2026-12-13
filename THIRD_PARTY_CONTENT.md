# 素材與第三方內容

## 介面素材

下列 11 張插圖為 AI 生成，由專題作者提供，權利由作者確認。

- [guide_present.png](frontend/public/assets/Studydy_角色素材/引導/guide_present.png)
- [welcome_present.png](frontend/public/assets/Studydy_角色素材/歡迎/welcome_present.png)
- [LT60.png](frontend/public/assets/Studydy_角色素材/鼓勵/小於60_/LT60.png)
- [brand-guide.png](frontend/public/assets/studydy/brand-guide.png)
- [brand-idle.png](frontend/public/assets/studydy/brand-idle.png)
- [brand-welcome.png](frontend/public/assets/studydy/brand-welcome.png)
- [empty-disappointed.png](frontend/public/assets/studydy/empty-disappointed.png)
- [failure-confused.png](frontend/public/assets/studydy/failure-confused.png)
- [processing-laptop.png](frontend/public/assets/studydy/processing-laptop.png)
- [success-jump.png](frontend/public/assets/studydy/success-jump.png)
- [upload-guide.png](frontend/public/assets/studydy/upload-guide.png)

## 介面音效

答題、升級、取得徽章、完成關卡與按鈕點擊的提示音（木琴、水滴、浪聲與鋼鼓音色），由瀏覽器 Web Audio API 即時合成（[feedback-sound.ts](frontend/src/ui/feedback-sound.ts)）；音效為程式合成，無第三方素材，也沒有音檔。

## Podcast 參考聲音與影音測試素材

| 檔案 | 來源與用途 | SHA-256 |
| --- | --- | --- |
| [ops/podcast/voices/host.wav](ops/podcast/voices/host.wav) | 主持人參考聲音。專題作者提供，權利由作者確認。 | `843b46c575f27b9bda5163c877783510687ab13382f47620e5e60aea0b6647ff` |
| [ops/podcast/voices/guest.wav](ops/podcast/voices/guest.wav) | 來賓參考聲音。專題作者提供，權利由作者確認。 | `f63c82e605f76e57440294595ddc4f5f4aa15e4e9f365a15cc8981f6b551df70` |
| [frontend/e2e/fixtures/voice/speech.wav](frontend/e2e/fixtures/voice/speech.wav) | 使用主持人聲線生成的語音輸入測試音檔。AI 生成，由專題作者提供，權利由作者確認。 | |
| [frontend/e2e/fixtures/podcast-video.mp4](frontend/e2e/fixtures/podcast-video.mp4) | Podcast 播放器測試影片。專題作者提供，權利由作者確認。 | |

## 隨附授權檔

| 檔案 | 內容 |
| --- | --- |
| [LICENSE](LICENSE) | Studydy 原創程式碼的 MIT 授權。 |
| [ops/docker/MOBY-LICENSE](ops/docker/MOBY-LICENSE) | Moby profiles 的 Apache License 2.0。 |
| [frontend/public/licenses/tabler-icons.txt](frontend/public/licenses/tabler-icons.txt) | Tabler Icons 的 MIT 通知。 |
| [frontend/public/licenses/concept-icons.txt](frontend/public/licenses/concept-icons.txt) | 概念卡圖示與歷史詞表來源通知。 |
| [frontend/public/voice-assets/LICENSES.txt](frontend/public/voice-assets/LICENSES.txt) | vad-web（ISC）、Silero VAD 及 ONNX Runtime Web（MIT）的授權通知。 |

## 測試文件

[合成文件](backend/tests/fixtures/README.md) 由專案自行建立，用於轉檔、內容保留與來源定位測試。

## 沙箱設定

[Bubblewrap seccomp 設定](ops/docker/bubblewrap-seccomp.json) 改自 [Moby profiles](https://github.com/moby/profiles/blob/65adc7e022c97f55e45c054ff012988027733b87/seccomp/default.json)，增加沙箱所需的 namespace 操作。原作採 Apache License 2.0，授權文字保留於 [MOBY-LICENSE](ops/docker/MOBY-LICENSE)。

## 套件、模型與專案授權

依賴版本見 [Python lock](backend/uv.lock)、[npm lock](frontend/package-lock.json)；模型設定見 [runtime lock](local_ai/runtime-lock.json)。各套件與模型適用其發行者條款。

Studydy 原創程式碼除另有標示外採 [MIT License](LICENSE) 授權。第三方元件、模型與介面素材仍依各自適用條款，不因專案採 MIT License 而改變其原授權狀態。

## 概念卡圖示

[Tabler Icons 3.49.0](https://github.com/tabler/tabler-icons) 幾何資料採 MIT，完整文字在 [Tabler 授權](frontend/public/licenses/tabler-icons.txt)。
交件樹已移除舊版詞表、衍生的圖示選擇目錄與選圖程式。現行圖示檔僅由 Tabler 幾何資料生成。[歷史授權說明](frontend/public/licenses/concept-icons.txt)仍保留 [CC-CEDICT / MDBG](https://www.mdbg.net/chinese/dictionary?page=cc-cedict) 署名。

概念卡開啟時載入圖示幾何，依已保存的設計繪製。版本、來源 hash 及生成方式見 [圖庫維護](ops/icons/README.md)。

## 瀏覽器人聲辨識

語音模式使用 [vad-web 0.0.31](https://github.com/ricky0123/vad)（ISC）、[Silero VAD v6](https://github.com/snakers4/silero-vad)（MIT）與 [ONNX Runtime Web 1.30.0](https://github.com/microsoft/onnxruntime)（MIT）。模型、worklet 與 WASM 從鎖定 npm 套件建置，隨本站發布；[完整授權文字](frontend/public/voice-assets/LICENSES.txt) 同時提供給網站使用者。人聲分類在瀏覽器執行，通過判定的錄音才交給既有 Studydy 語音問答服務。
