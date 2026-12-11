"""固定詞時間點驗證對齊規則；不是實際 ASR 品質測試。

對象：runtime.podcast.scene_alignment 的詞時間點與講稿對應。
環境：不需資料庫。
"""

import pytest
from runtime.podcast.scene_alignment import align_texts, normalized


def test_measured_word_times_define_scene_boundaries_not_text_lengths():
    texts = ["第一段說明可靠傳輸的重要概念。", "第二段說明封包傳送的完整順序。"]
    words = [
        {"word": texts[0], "start": 0.4, "end": 1.7},
        {"word": texts[1], "start": 7.3, "end": 9.2},
    ]
    result = align_texts(texts, words, 10)
    assert result["starts"] == [0, 7.3]
    assert result["anchors"][1]["text"] in normalized(texts[1])
    assert result["method"] == "whisper-phonetic-boundaries/v3"


def test_unmatched_or_reversed_speech_does_not_get_invented_timing():
    texts = ["第一段說明可靠傳輸的重要概念。", "第二段說明封包傳送的完整順序。"]
    with pytest.raises(ValueError, match="SCENE_ALIGNMENT_FAILED"):
        align_texts(texts, [{"word": "與講稿完全不同的內容", "start": 0, "end": 2}], 10)
    with pytest.raises(ValueError, match="SCENE_ALIGNMENT_FAILED"):
        align_texts(
            texts,
            [
                {"word": texts[1], "start": 1, "end": 3},
                {"word": texts[0], "start": 5, "end": 8},
            ],
            10,
        )


def test_homophones_align_without_rewriting_the_script():
    texts = ["先確認兩端的連接埠與完整資料。", "第二段接著說明資料傳送的步驟。"]
    words = [
        {"word": "先確認兩端的連接部與完整資料", "start": 0.2, "end": 4},
        {"word": texts[1], "start": 6, "end": 9},
    ]
    result = align_texts(texts, words, 10)
    assert result["starts"] == [0, 6]
    assert "連接埠" in result["anchors"][0]["text"]
    assert texts[0] == "先確認兩端的連接埠與完整資料。"


def test_unique_short_opening_keeps_its_measured_boundary():
    texts = [
        "第一段說明可靠傳輸的重要概念。",
        "接著談資料，這裡完整說明確認封包的傳送順序。",
    ]
    words = [
        {"word": texts[0], "start": 0.4, "end": 3},
        {"word": "接著談", "start": 5, "end": 6},
        {"word": "一些東西", "start": 6, "end": 7},
        {"word": "這裡完整說明確認封包的傳送順序", "start": 8, "end": 12},
    ]
    result = align_texts(texts, words, 13)
    assert result["starts"] == [0, 5]
    assert result["anchors"][1]["audio_start"] == 5
    assert result["anchors"][1]["text"] == "接著談"
    assert result["anchors"][1]["boundary_script_offset"] == 0


def test_short_captions_keep_their_measured_word_times():
    from runtime.podcast.scene_alignment import align_cue_groups

    texts = ["先確認。", "這是完整且有語音依據的必要條件。"]
    words = [
        {"word": texts[0], "start": 0.4, "end": 1},
        {"word": "呃", "start": 1.1, "end": 1.3},
        {"word": texts[1], "start": 1.5, "end": 5},
    ]
    result = align_cue_groups(texts, words, 6, [[0], [0]])
    assert result["groups"] == [[0], [1]] and result["starts"] == [0, 1.5]
    assert result["anchors"][0]["audio_start"] == 0.4
    assert result["anchors"][0]["boundary_audio_start"] == 0.4
    assert result["anchors"][0]["text"] == normalized(texts[0])


def test_fully_recognized_short_reply_gets_its_own_measured_cue():
    from runtime.podcast.scene_alignment import align_cue_groups

    texts = ["對。", "這是完整而可回查的語音說明。"]
    words = [
        {"word": texts[0], "start": 0.2, "end": 0.6},
        {"word": texts[1], "start": 1, "end": 5},
    ]
    assert align_cue_groups(texts, words, 6, [[0], [1]])["groups"] == [[0], [1]]


def test_shared_asr_word_time_does_not_create_fake_separate_boundaries():
    from runtime.podcast.scene_alignment import align_cue_groups

    texts = ["第一個可回查的完整片段", "第二個也有明確原文依據"]
    result = align_cue_groups(
        texts, [{"word": "".join(texts), "start": 0.2, "end": 8}], 9, [[0], [0]]
    )
    assert result["groups"] == [[0, 1]] and result["starts"] == [0]


@pytest.mark.parametrize(
    "failure", ["missing_turn", "reversed", "invalid_times", "too_long"]
)
def test_grouping_still_refuses_unreliable_speech_and_oversized_captions(failure):
    from runtime.podcast.scene_alignment import align_cue_groups

    texts = ["第一段完整且正確的語音內容。", "第二段具有明確來源的教學說明。"]
    words = [
        {"word": texts[0], "start": 0.2, "end": 4},
        {"word": texts[1], "start": 5, "end": 8},
    ]
    ids = [[0], [0]]
    if failure == "missing_turn":
        words.pop()
        ids = [[0], [1]]
    if failure == "reversed":
        words[0]["word"], words[1]["word"] = words[1]["word"], words[0]["word"]
    if failure == "invalid_times":
        words.reverse()
    if failure == "too_long":
        texts = [
            "第一個完整片段必須保留原文內容。" * 6,
            "第二個完整片段也需保留原文內容。" * 6,
        ]
        words = [{"word": "".join(texts), "start": 0.2, "end": 8}]
    with pytest.raises(ValueError, match="SCENE_ALIGNMENT_FAILED"):
        align_cue_groups(texts, words, 9, ids)


@pytest.mark.parametrize(
    "texts,word_times,duration,second_start,anchors",
    [
        pytest.param(
            ["甲乙丙丁戊己庚辛壬癸子。", "這是可核對的完整來源語句。"],
            [
                ("甲乙丙丁戊", 0.2, 1),
                ("額外", 1.1, 1.3),
                ("己庚辛壬癸子", 1.4, 3),
                ("這是可核對的完整來源語句。", 5, 9),
            ],
            10,
            5,
            [("甲乙丙丁戊", 0.2), ("這是可核對的完整來源語句", 5)],
            id="chinese",
        ),
        pytest.param(
            ["abcdefghijk", "lmnopqrstuv"],
            [
                (part, i, i + 0.8)
                for i, part in enumerate(
                    ["abcde", "zz", "fghijk", "zz", "lmnop", "zz", "qrstuv"]
                )
            ],
            8,
            4,
            [("abcde", 0), ("lmnop", 4)],
            id="english",
        ),
    ],
)
def test_fragmented_turns_use_measured_short_anchors(
    texts, word_times, duration, second_start, anchors
):
    from runtime.podcast.scene_alignment import align_cue_groups

    words = [
        {"word": part, "start": start, "end": end} for part, start, end in word_times
    ]
    result = align_cue_groups(texts, words, duration, [[0], [1]])
    assert result["groups"] == [[0], [1]] and result["starts"] == [0, second_start]
    assert [(a["text"], a["audio_start"]) for a in result["anchors"]] == anchors


@pytest.mark.parametrize("texts", [["確認。", "開始傳送資料。"], ["80", "443"]])
def test_short_text_and_number_cues_use_recorded_times(texts):
    words = [
        {"word": texts[0], "start": 0.4, "end": 2},
        {"word": texts[1], "start": 5, "end": 7},
    ]
    result = align_texts(texts, words, 8)
    assert result["starts"] == [0, 5]
    assert [a["text"] for a in result["anchors"]] == list(map(normalized, texts))


def test_ambiguous_partial_matches_do_not_invent_cue_identity():
    texts = ["甲明確主題一", "乙明確主題二"]
    words = [
        {"word": "明確主題", "start": 1, "end": 2},
        {"word": "明確主題", "start": 3, "end": 4},
    ]
    with pytest.raises(ValueError, match="SCENE_ALIGNMENT_FAILED"):
        align_texts(texts, words, 5)


def test_repeated_sentence_uses_the_occurrence_between_reliable_anchors():
    texts = [
        "同一個服務埠可以服務多條連線。",
        "接著確認另一段完整說明。",
        "同一個服務埠可以服務多條連線。",
    ]
    words = [
        {"word": texts[0], "start": 0.4, "end": 3},
        {"word": texts[1], "start": 4, "end": 6},
        {"word": "同一個服務鋪可以服務多條連線", "start": 7, "end": 9},
    ]
    result = align_texts(texts, words, 10)
    assert result["starts"] == [0, 4, 7]
    assert result["anchors"][2]["text"] in normalized(texts[2])
