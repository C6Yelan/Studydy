# 概念卡離線圖庫

前端依卡面設計指定的圖示，從 `frontend/src/features/concept-cards/icons/shapes.json` 取用圖示的 outline 幾何繪製 Canvas。下載 PNG 時沿用同一個畫布。

更新時下載官方 `@tabler/icons` package 並解壓：

```sh
python3 ops/icons/build_catalog.py --tabler /path/to/tabler-package
```

腳本使用 Python 標準庫讀取本機素材，僅接受白名單中的 SVG 幾何。`sources.json` 記錄套件版本與輸入 metadata 的 SHA-256。

驗證入口：`npm --prefix frontend test`、`npm --prefix frontend run build`，以及 `frontend/e2e/mock/concept-cards/concept-cards.spec.ts`。
版本與授權見[第三方內容](../../THIRD_PARTY_CONTENT.md#概念卡圖示)。
