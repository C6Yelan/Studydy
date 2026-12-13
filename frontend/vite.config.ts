/**
 * 設定前端開發伺服器和發行產物。
 *
 * 主要內容：React 整合、語音模型與 WASM 的同站發布、開發環境 API 代理。
 * 關係：由 Vite 讀取，前端錄音透過語音資源路徑載入本機偵測模型。
 * 流程位置：Vite 啟動 → 載入設定 → 開發伺服器或發行檔。
 */

import react from "@vitejs/plugin-react";
import { defineConfig, loadEnv, type Plugin } from "vite";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join } from "node:path";

const require = createRequire(import.meta.url);
const vadRoot = dirname(require.resolve("@ricky0123/vad-web/package.json"));
const ortDist = dirname(require.resolve("onnxruntime-web/wasm"));
const vadVersion = JSON.parse(readFileSync(join(vadRoot, "package.json"), "utf8")).version;
const ortVersion = JSON.parse(readFileSync(join(ortDist, "../package.json"), "utf8")).version;
// 語音執行器和模型使用含套件版本的路徑，升級後瀏覽器會請求與本次應用程式相符的資源。
const voiceAssetBase = `/voice-assets/vad-${vadVersion}-ort-${ortVersion}/`;

// 與應用程式一同發布，模型與 WASM 不向 CDN 請求，也不把錄音送到外部辨識服務。
function voiceAssets(): Plugin {
  const files = new Map([
    ["silero_vad_v6.onnx", join(vadRoot, "dist/silero_vad_v6.onnx")],
    ["vad.worklet.bundle.min.js", join(vadRoot, "dist/vad.worklet.bundle.min.js")],
    ["ort-wasm-simd-threaded.wasm", join(ortDist, "ort-wasm-simd-threaded.wasm")],
    ["ort-wasm-simd-threaded.mjs", join(ortDist, "ort-wasm-simd-threaded.mjs")],
  ]);
  return {
    name: "self-hosted-voice-assets",
    generateBundle() {
      for (const [name, path] of files) {
        this.emitFile({type: "asset", fileName: voiceAssetBase.slice(1) + name, source: readFileSync(path)});
      }
    },
    configureServer(server) {
      server.middlewares.use((request, response, next) => {
        const path = files.get(request.url?.split("?")[0].replace(voiceAssetBase, "") ?? "");
        if (!request.url?.startsWith(voiceAssetBase) || !path) return next();
        response.setHeader("Content-Type", path.endsWith(".wasm") ? "application/wasm" : path.endsWith(".onnx") ? "application/octet-stream" : "text/javascript");
        response.end(readFileSync(path));
      });
    },
  };
}

export default defineConfig(({ mode }) => {
  const environment = loadEnv(mode, ".", "STUDYDY_E2E_");
  return {
    plugins: [react(), voiceAssets()],
    define: { __VOICE_ASSET_BASE__: JSON.stringify(voiceAssetBase) },
    server: {
      proxy: {
        "/v1": {
          // 開發時保留瀏覽器的同站 API 路徑，測試啟動器可把代理指向它啟動的後端。
          target: environment.STUDYDY_E2E_API_ORIGIN ?? "http://127.0.0.1:8209",
          changeOrigin: false,
        },
      },
    },
  };
});
