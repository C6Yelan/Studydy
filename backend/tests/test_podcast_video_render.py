"""版面回饋應一次涵蓋所有溢位，避免有限重做只修到第一個框。"""
import pytest
from runtime.podcast import podcast_video_render as render


def test_reports_all_overflowing_text_boxes_in_one_pass(monkeypatch):
    # 此測試只核對批次錯誤回饋；真實字型寬度另由 CPU 渲染驗證。
    monkeypatch.setattr(render,'lines',lambda text,size,width:text.split('\n'))
    plan={'pages':[{'elements':[
        {'kind':'box','text':'第一行\n第二行\n第三行','x':100,'y':250,'w':600,'h':180,'size':42},
        {'kind':'box','text':'第一行\n第二行\n第三行','x':1000,'y':250,'w':600,'h':180,'size':52},
    ]}]}
    with pytest.raises(ValueError) as failure:render.layouts(plan)
    message=str(failure.value)
    assert message.startswith('VIDEO_LAYOUT_INVALID:')
    assert 'page=0,element=0' in message and 'height>=221' in message
    assert 'page=0,element=1' in message and 'height>=266' in message


def test_latin_protocol_and_unit_tokens_move_to_the_next_line_intact():
    pytest.importorskip('PIL')
    width = render.font(28).getlength('條件 TCP')
    values = render.lines('條件較長 TCP MB/s', 28, width)
    assert ''.join(values) == '條件較長 TCP MB/s'
    assert any('TCP' in line for line in values) and any('MB/s' in line for line in values)


def test_progressive_reveal_and_reverse_seek_are_deterministic():
    pytest.importorskip('PIL')
    from runtime.podcast.podcast_video_render import layouts, draw_frame
    from runtime.podcast.podcast_video_plan import validate_plan, timeline_for_video
    from test_podcast_video_plan import sample,plan
    episode,cues,alignment=sample();value=plan()
    page=value['pages'][0];page['emphasis']=[];page['reveal']=[{'start_cue':1,'elements':[1]}]
    page['elements'][1]['cue_index']=1
    validate_plan(value,cues)
    timeline=timeline_for_video('p',0,episode,cues,alignment,'/source')
    layout=layouts(value);cache={};before=draw_frame(.1,timeline,value,layout,scene_cache=cache)
    after=draw_frame(timeline['segments'][1]['start']+.1,timeline,value,layout,scene_cache=cache)
    again=draw_frame(.1,timeline,value,layout,scene_cache=cache)
    assert before.tobytes()==again.tobytes()
    e=page['elements'][1];box=(e['x'],e['y'],e['x']+e['w'],e['y']+e['h'])
    assert before.crop(box).tobytes()!=after.crop(box).tobytes()


@pytest.mark.parametrize('starts',[(0,0),(1,0)])
def test_page_entry_and_unordered_reveal_groups_render_like_implicit_visibility(starts):
    pytest.importorskip('PIL')
    from copy import deepcopy
    from test_podcast_video_plan import plan, sample
    from runtime.podcast.podcast_video_plan import validate_plan, timeline_for_video
    episode,cues,alignment=sample();value=plan();page=value['pages'][0]
    page['emphasis']=[]
    page['reveal']=[{'start_cue':starts[0],'elements':[1]}, {'start_cue':starts[1],'elements':[0]}]
    validate_plan(value,cues)
    implicit=deepcopy(value)
    implicit['pages'][0]['reveal']=[g for g in page['reveal'] if g['start_cue']>0]
    timeline=timeline_for_video('p',0,episode,cues,alignment,'/source')
    layout=render.layouts(value)
    for t in (.1,2.1,.1):
        assert render.draw_frame(t,timeline,value,layout).tobytes()==render.draw_frame(t,timeline,implicit,layout).tobytes()


@pytest.mark.parametrize('text', ['說明文字。下一句，仍保留！', '文字「完整說明」結束。', '資料（含表頭）繼續。', 'TCP/IP，MB/s。'])
def test_wrapping_keeps_punctuation_with_its_text_without_changing_content(text):
    pytest.importorskip('PIL')
    width = render.font(28).getlength('說明文字')
    rows = render.lines(text, 28, width)
    assert ''.join(rows) == text
    assert all(render.font(28).getlength(row) <= width for row in rows)
    assert all(not row.startswith(tuple('，。！？；：、）」』】')) for row in rows[1:])
    assert all(not row.endswith(tuple('（「『【')) for row in rows[:-1])


def test_wrapping_preserves_explicit_paragraphs_and_splits_long_identifiers():
    pytest.importorskip('PIL')
    text = 'Content-Transfer-Encoding。\n第二段。'
    width = render.font(28).getlength('第二段。')
    rows = render.lines(text,28,width)
    assert ''.join(rows) == text.replace('\n','')
    assert rows[-1] == '第二段。'
    assert all(render.font(28).getlength(row) <= width for row in rows)


def test_failed_renderer_keeps_private_reproduction_inputs(tmp_path):
    import json, subprocess, sys
    job = tmp_path / 'episode'
    job.mkdir()
    source, audio, result = job/'request.json', job/'audio.wav', job/'result.json'
    source.write_text(json.dumps({'episode': {'audio': {'sha256': '0'*64}}}))
    audio.write_bytes(b'local-test-audio')
    completed = subprocess.run([sys.executable, '-m', 'runtime.podcast.podcast_video_render',
        str(source), str(audio), str(result)], capture_output=True, timeout=10)
    assert completed.returncode == 1
    assert json.loads(result.read_text()) == {'error': 'VIDEO_SOURCE_CHANGED'}
    saved, = (tmp_path/'failures').iterdir()
    assert (saved/'request.json').read_bytes() == source.read_bytes()
    assert (saved/'audio.wav').read_bytes() == audio.read_bytes()
    assert 'VIDEO_SOURCE_CHANGED' in (saved/'traceback.txt').read_text()
    assert saved.stat().st_mode & 0o777 == 0o700
    assert (saved/'request.json').stat().st_mode & 0o777 == 0o600
    assert not completed.stdout and not completed.stderr
