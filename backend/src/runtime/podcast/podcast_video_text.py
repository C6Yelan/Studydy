"""讓 Podcast 影片排版與繪製使用相同的字型及文字量測。

主要內容：
- 載入儲存於主機的字型並按字級快取。
- 依字型實際寬度換行，提供文字行距。
關係：podcast_video_layout 在編譯時量測文字，podcast_video_render 驗證版面並用相同字型繪製。
流程位置：節點文字、字級及可用寬度 → 換行與量測 → 圖形排版和影格文字。
"""

from functools import lru_cache
import os
import re


@lru_cache
def font(size):
    from PIL import ImageFont

    return ImageFont.truetype(
        os.environ.get(
            "STUDYDY_VIDEO_FONT",
            "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        ),
        size,
    )


@lru_cache(maxsize=512)
def lines(text, size, width):
    # 自動換行時，句末標點跟隨前文、開括號跟隨後文；明示換行仍保留。
    closing = "，。！？；：、％）］｝〉》」』】〕…,.!?;:%)]}"
    opening = "（［｛〈《「『【〔([{"

    def units(tokens):
        result = []
        for token in tokens:
            if (
                result
                and token != "\n"
                and result[-1] != "\n"
                and (token[0] in closing or result[-1][-1] in opening)
            ):
                result[-1] += token
            else:
                result.append(token)
        return result

    result = []
    line = ""
    tokens = units(re.findall(r"[A-Za-z0-9][A-Za-z0-9_./+-]*|\n|.", text))
    for token in tokens:
        if token == "\n":
            result.append(line)
            line = ""
            continue
        # 縮寫、單位與識別符能放入一行時整詞移動；過長時才逐字拆分。
        parts = [token] if font(size).getlength(token) <= width else units(token)
        for part in parts:
            if line and font(size).getlength(line + part) > width:
                result.append(line)
                line = ""
            line += part
    result.append(line)
    return result


def line_step(size):
    """大字卡片用 1.5 倍行距。"""
    return size + size // 2
