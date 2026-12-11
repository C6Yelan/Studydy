/**
 * 啟動 Studydy 的瀏覽器前端。
 *
 * 主要內容：載入全站樣式及回饋動畫、安裝互動音效、掛載 App。
 * 關係：由 index.html 載入，React 掛載到 #root。
 * 流程位置：HTML → 前端初始化 → App。
 */

import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import "./styles.css";
import "./ui/feedback-motion.css";
import { installSound } from "./ui/feedback-sound";

installSound();

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
