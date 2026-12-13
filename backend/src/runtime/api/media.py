"""授權後的私人媒體串流；音訊與影片共用單段 Range 行為。

- 判斷請求的位元組區間並設定回應標頭。
- 回傳記憶體內的音訊，或串流已核對的媒體檔案。
關係：Podcast、影片、小幫手和原檔媒體路由先確認存取權，再使用本模組。
流程位置：已授權的音訊或影片 → 範圍回應 → 瀏覽器播放或下載。
"""

import re
from fastapi import Response
from fastapi.responses import StreamingResponse


def _range_headers(request, size):
    headers = {
        "Accept-Ranges": "bytes",
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
    }
    start, end, status = 0, size - 1, 200
    requested = request.headers.get("range")
    if requested:
        match = re.fullmatch(r"bytes=(\d*)-(\d*)", requested)
        try:
            if not match or not any(match.groups()):
                raise ValueError()
            left, right = match.groups()
            if not left:
                # 省略起點時，右側表示要從檔尾取多少位元組。
                length = int(right)
                if length <= 0:
                    raise ValueError()
                start = max(0, size - length)
            else:
                start = int(left)
                end = min(size - 1, int(right)) if right else size - 1
            if start >= size or start > end:
                raise ValueError()
            status = 206
            headers["Content-Range"] = f"bytes {start}-{end}/{size}"
        except ValueError:
            # 無法提供該區間時仍回傳檔案總長度，供播放端重新定位。
            return 0, -1, 416, {**headers, "Content-Range": f"bytes */{size}"}
    headers["Content-Length"] = str(end - start + 1)
    return start, end, status, headers


def bytes_response(request, data, media_type):
    """已授權的資料庫音訊也須支援 Range，瀏覽器才能拖曳播放位置。"""
    start, end, status, headers = _range_headers(request, len(data))
    return Response(
        data[start : end + 1],
        status_code=status,
        media_type=media_type,
        headers=headers,
    )


def artifact_response(request, context, media_type=None):
    """media_type 省略時沿用 artifact 保存的型別（例如 Podcast 音訊的 WAV／FLAC）。"""
    source = context.__enter__()
    media_type = media_type or source.media_type
    start, end, status, headers = _range_headers(request, source.size_bytes)
    # 立即回 416 時沒有串流迭代器接手，這裡直接關檔。
    if status == 416:
        context.__exit__(None, None, None)
        return Response(status_code=status, headers=headers)

    def chunks():
        try:
            source.file.seek(start)
            remaining = end - start + 1
            while remaining:
                chunk = source.file.read(min(65536, remaining))
                if not chunk:
                    break
                remaining -= len(chunk)
                yield chunk
        finally:
            context.__exit__(None, None, None)

    return StreamingResponse(
        chunks(), status_code=status, media_type=media_type, headers=headers
    )
