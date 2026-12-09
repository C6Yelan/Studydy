"""已核對回答的逐句音訊；句序與整份下載共用同一批結果。

主要內容：
- 按句序建立與領取配音工作，重試時沿用已就緒的句子。
- 核對並保存單句音訊，所有句子就緒後提供整段音訊。
關係：由 voice.py 在回合交易內讀寫 voice_sentences 資料表；音訊格式由 runtime/audio.py 驗證。
流程位置：語音模式回答核對完成 → 切句、配音與保存（本模組）→ 小幫手逐句播放及整段下載。
修改時要注意：多句合併的取樣率、聲道數和位元深度須與 validate_audio 一致。
"""
from datetime import UTC, datetime
import io
import re
import wave

from sqlalchemy import select, update

from ..audio import validate_audio
from ..errors import SourceError
from ..storage.tables import VoiceSentence

TIMING_KEYS = ('retrieval_ms', 'answer_ms', 'verification_ms', 'tts_queue_ms', 'tts_synthesis_ms')


def enqueue(db, turn):
    # 保留小數點及句末標點。這裡只切配音用的句子，畫面仍用原回答。
    sentences = [part.strip() for part in re.findall(r'.+?(?:[。！？!?；;]+[」』”’"]*|(?<!\d)\.(?!\d)|\n+|$)', turn.answer['text'], re.DOTALL) if part.strip()]
    # 初次排隊時只替第一句記錄起點，後續句子在前一句完成時才開始計時。
    now=datetime.now(UTC)
    db.add_all([VoiceSentence(turn_id=turn.turn_id,index=i,text=text,status='pending',queued_at=now if i==0 else None)
                for i,text in enumerate(sentences)])


def claim(db, turn, state):
    sentence=db.scalar(select(VoiceSentence).where(VoiceSentence.turn_id==turn.turn_id,VoiceSentence.status!='ready').order_by(VoiceSentence.index).limit(1))
    sentence.status='running'
    state['sentence_index']=sentence.index
    state['sentence_text']=sentence.text
    state['tts_wait_ms']=(datetime.now(UTC)-sentence.queued_at).total_seconds()*1000
    turn.stage='tts_queued'


def finish(db, turn, state, data):
    sentence=db.get(VoiceSentence,(turn.turn_id,state['sentence_index']))
    sentence.duration_seconds=validate_audio(data)
    sentence.audio=data
    sentence.status='ready'
    # 先送出這句的更新，再查下一個未就緒的句子，避免重選剛完成的句子。
    db.flush()
    remaining=db.scalar(select(VoiceSentence).where(VoiceSentence.turn_id==turn.turn_id,VoiceSentence.status!='ready').order_by(VoiceSentence.index).limit(1))
    if remaining:
        remaining.queued_at=datetime.now(UTC)
        turn.stage='tts_queued'
        return
    rows=list(db.scalars(select(VoiceSentence).where(VoiceSentence.turn_id==turn.turn_id).order_by(VoiceSentence.index)))
    if len(rows)==1:
        turn.audio=rows[0].audio
    else:
        output=io.BytesIO()
        with wave.open(output,'wb') as target:
            target.setnchannels(1);target.setsampwidth(2);target.setframerate(24000)
            for item in rows:
                with wave.open(io.BytesIO(item.audio),'rb') as source:
                    target.writeframes(source.readframes(source.getnframes()))
        turn.audio=output.getvalue()
    turn.status='ready'
    turn.stage='completed'


def stop(db, turn, status):
    db.execute(update(VoiceSentence).where(VoiceSentence.turn_id==turn.turn_id,VoiceSentence.status.in_(('pending','running'))).values(status=status))


def retry(db, turn):
    # 重試若找不到句列，就從已核對的回答重建配音工作，不再生成答案。
    if db.scalar(select(VoiceSentence.index).where(VoiceSentence.turn_id==turn.turn_id).limit(1)) is None:
        enqueue(db, turn)
        return
    db.execute(update(VoiceSentence).where(VoiceSentence.turn_id==turn.turn_id,VoiceSentence.status=='failed').values(status='pending'))
    first=db.scalar(select(VoiceSentence).where(VoiceSentence.turn_id==turn.turn_id,VoiceSentence.status=='pending').order_by(VoiceSentence.index).limit(1))
    if first:
        first.queued_at=datetime.now(UTC)


def audio(db, turn_id, index):
    sentence=db.get(VoiceSentence,(turn_id,index))
    if sentence is None:
        raise SourceError('RESOURCE_NOT_FOUND')
    if sentence.status!='ready':
        raise SourceError('VOICE_AUDIO_NOT_READY')
    return sentence.audio
