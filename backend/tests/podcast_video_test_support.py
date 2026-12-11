"""為 runtime.podcast 影片規劃與版面測試建置時間軸和畫面。

主要內容：
- 組合字幕、教學錨點及常用版面。
- 用正式版面編譯器產生可供渲染測試使用的配置。
環境：不需資料庫。
"""

from runtime.podcast.podcast_video_layout import compile_layout

CAPTIONS = [
    "第一句先建立連線。",
    "第二句確認對方收到。",
    "第三句開始傳送資料。",
    "第四句結束並關閉。",
    "第五句保留紀錄。",
    "第六句完成檢查。",
]


def timeline(cues=1, captions=4):
    """每句字幕 2 秒，平均分給 teaching cue；cue 文字即其字幕逐字相接。"""
    per = captions // cues
    return {
        "duration": 2 * captions,
        "segments": [
            {
                "start": 2 * per * c,
                "end": 2 * per * (c + 1),
                "title": f"第{c + 1}段",
                "text": "".join(CAPTIONS[c * per : (c + 1) * per]),
            }
            for c in range(cues)
        ],
        "captions": [
            {"start": 2 * i, "end": 2 * i + 2, "text": CAPTIONS[i]}
            for i in range(captions)
        ],
    }


def design(kind="exchange", count=2, end=0):
    if kind == "exchange":
        nodes = [{"label": f"參與者{i + 1}", "text": ""} for i in range(2)]
        relations = [
            {
                "source": i % 2,
                "target": 1 - i % 2,
                "label": label,
                "anchor": CAPTIONS[i][:5],
                "key_terms": [],
            }
            for i, label in enumerate(("FIN", "ACK", "FIN", "ACK"))
        ]
    else:
        nodes = [
            {
                "label": f"節點{i + 1}",
                "text": "來源支持的必要條件與說明。",
                "anchor": CAPTIONS[i][:5],
                "key_terms": [],
            }
            for i in range(count)
        ]
        relations = []
    return {
        "sections": [
            {
                "start_cue": 0,
                "end_cue": end,
                "pages": [
                    {
                        "layout": kind,
                        "title": "雙方獨立完成傳送",
                        "anchor": "",
                        "nodes": nodes,
                        "relations": relations,
                    }
                ],
            }
        ]
    }


def split(kinds=("flow", "concept"), anchors=("", CAPTIONS[1][:5]), cues=2, captions=4):
    """同一段講稿拆成多頁；第 2 頁起以逐字 anchor 決定換頁位置。"""
    pages = []
    for kind, anchor in zip(kinds, anchors):
        page = design(kind, 2)["sections"][0]["pages"][0]
        page["anchor"] = anchor
        pages.append(page)
    value = {"sections": [{"start_cue": 0, "end_cue": cues - 1, "pages": pages}]}
    measured = timeline(cues, captions)
    return compile_layout(value, [{}] * cues, measured), measured
