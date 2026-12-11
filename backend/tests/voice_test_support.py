from runtime.voice import voice


def setup(f):
    owner,source,_,_,dsn,_=f
    c=voice.create(owner.learner_id,source.material_id,'conversation',dsn=dsn)
    return owner.learner_id,source.material_id,c['conversation_id'],dsn


def audio_fixture():
    import io, wave
    output = io.BytesIO()
    with wave.open(output, 'wb') as wav:
        wav.setnchannels(1);wav.setsampwidth(2);wav.setframerate(24000)
        wav.writeframes(b'\x00\x01' * 24000)
    return output.getvalue()
