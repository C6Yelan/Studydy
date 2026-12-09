from copy import deepcopy
from datetime import UTC,datetime,timedelta
from hashlib import sha256
import base64
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from product_fixtures import closed_loop
from materials.test_podcasts import create,complete,script
from runtime.podcast import podcasts,podcast_videos as videos
from runtime.api.app import ApiSettings,create_app
from runtime.accounts.learner_session import register_account
from runtime.materials.material_discard import request_material_discard
from runtime.podcast.podcast_video_plan import POLICY
from runtime.podcast.scene_alignment import normalized
from runtime.errors import SourceError
from runtime.storage.tables import Artifact, Podcast, PodcastVideo
from runtime.storage.database import database_session


def bundle(state):
    episode=state['episode'];turns=[t for s in episode['script']['segments'] for t in s['turns']]
    cues=[{'title':f'重點{i+1}','parts':[{'turn_index':i,'text':turn['text']}]} for i,turn in enumerate(turns)]
    duration=episode['audio']['duration_seconds'];starts=[i*duration/len(cues) for i in range(len(cues))]
    anchors=[{'script_offset':0,'text':normalized(t['text'])[:24],'audio_start':starts[i],
              'boundary_script_offset':0,'boundary_text':normalized(t['text'])[:24],'boundary_audio_start':starts[i]} for i,t in enumerate(turns)]
    raw=b'\x00\x00\x00\x18ftyp'+b'synthetic-test-video'*10
    plan={'schema':'podcast-storyboard/v4','pages':[{
        'title':'合成影片','start_cue':0,'end_cue':len(cues)-1,
        'elements':[
            {'kind':'box','cue_index':0,'text':'','x':700,'y':200,'w':1110,'h':650,'size':28,'color':'teal','filled':False},
            {'kind':'text','cue_index':0,'text':'合成測試標頭','x':760,'y':248,'w':990,'h':96,'size':64,'color':'teal','filled':False},
            {'kind':'text','cue_index':0,'text':'合成測試標頭','x':174,'y':230,'w':456,'h':51,'size':34,'color':'teal','filled':False},
        ],
        'spotlight':{'layout':'concept','steps':[{'start_cue':0,'rails':[2],'card':[0,1]}]},
        'emphasis':[{'element_index':1,'start_cue':0,'end_cue':len(cues)-1,'kind':'highlight','quote':'標頭','color':'teal'}],
    }]}
    return {'policy':POLICY,'model':'synthetic-test','cues':cues,'plan':plan,
            'alignment':{'starts':starts,'anchors':anchors,'duration':duration,'method':'synthetic','producer':'synthetic'},
            'render':{'width':1920,'height':1080,'fps':60,'duration':duration,'sha256':sha256(raw).hexdigest()},
            'video':base64.b64encode(raw).decode()}


def ready(fixture):
    # 建立時勾選影片：每集音訊完成後自動排隊影片。
    identity=create(fixture,video=True)['podcast_id'];complete(fixture[4]);return identity


def test_corrected_audio_requeues_cancelled_video_and_rejects_old_result(closed_loop):
    owner,_,_,_,dsn,_=closed_loop;identity=ready(closed_loop)
    old=videos.claim(dsn=dsn)
    view=videos.read(owner.learner_id,identity,0,dsn=dsn)
    videos.action(owner.learner_id,identity,0,'cancel',view['version'],dsn=dsn)
    with database_session(dsn) as db:
        row=db.get(Podcast,identity);episodes=deepcopy(row.episodes)
        episodes[0]['audio']['sha256']='0'*64;row.episodes=episodes
        videos.enqueue(db,row,0)
    assert videos.read(owner.learner_id,identity,0,dsn=dsn)['status']=='pending'
    assert not videos.finish(old,bundle=bundle(old),dsn=dsn)
    new=videos.claim(dsn=dsn)
    assert new['episode']['audio']['sha256']=='0'*64
    assert videos.finish(new,bundle=bundle(new),dsn=dsn)


def test_audio_automatically_queues_one_video_and_published_video_survives_reopen(closed_loop):
    owner,_,_,_,dsn,_=closed_loop;identity=ready(closed_loop)
    original=podcasts.read_podcast(owner.learner_id,identity,dsn=dsn)['episodes']
    state=videos.read(owner.learner_id,identity,0,dsn=dsn)
    assert state['status']=='pending'
    assert videos.prepare(owner.learner_id,identity,0,dsn=dsn)['version']==state['version']
    claim=videos.claim(dsn=dsn);assert videos.claim(dsn=dsn) is None
    assert videos.finish(claim,bundle=bundle(claim),dsn=dsn)
    published=videos.read(owner.learner_id,identity,0,dsn=dsn)
    assert published['status']=='ready' and published['video']['fps']==60
    assert videos.ready_manifest(owner.learner_id,identity,0,dsn=dsn)['timeline']['granularity']=='script_cue'
    assert podcasts.read_podcast(owner.learner_id,identity,dsn=dsn)['episodes']==original

    assert videos.prepare(owner.learner_id,identity,0,dsn=dsn)['version']==published['version']
    assert videos.claim(dsn=dsn) is None
    assert videos.ready_manifest(owner.learner_id,identity,0,dsn=dsn)['storyboard']['schema']=='podcast-storyboard/v4'


def test_cancel_and_delete_fence_late_video_without_changing_audio(closed_loop):
    owner,_,_,_,dsn,_=closed_loop;identity=ready(closed_loop);claim=videos.claim(dsn=dsn)
    before=podcasts.read_podcast(owner.learner_id,identity,dsn=dsn)['episodes']
    view=videos.read(owner.learner_id,identity,0,dsn=dsn)
    videos.action(owner.learner_id,identity,0,'cancel',view['version'],dsn=dsn)
    assert not videos.finish(claim,bundle=bundle(claim),dsn=dsn)
    view=videos.read(owner.learner_id,identity,0,dsn=dsn)
    videos.action(owner.learner_id,identity,0,'retry',view['version'],dsn=dsn)
    claim=videos.claim(dsn=dsn);videos.finish(claim,bundle=bundle(claim),dsn=dsn)
    assert podcasts.read_podcast(owner.learner_id,identity,dsn=dsn)['episodes']==before
    manifest=videos.ready_manifest(owner.learner_id,identity,0,dsn=dsn)
    podcasts.delete_podcast(owner.learner_id,identity,dsn=dsn)
    with database_session(dsn) as db:
        assert db.get(Artifact,manifest['artifact_id']) is None
        assert db.scalar(select(PodcastVideo)) is None


def test_expired_request_is_failed_without_replaying_provider(closed_loop):
    owner,_,_,_,dsn,_=closed_loop;identity=ready(closed_loop);claim=videos.claim(dsn=dsn)
    with database_session(dsn) as db:db.get(PodcastVideo,claim['video_id']).lease_expires_at=datetime.now(UTC)-timedelta(seconds=1)
    assert videos.claim(dsn=dsn) is None
    assert videos.read(owner.learner_id,identity,0,dsn=dsn)['error_code']=='VIDEO_INTERRUPTED'
    assert not videos.finish(claim,bundle=bundle(claim),dsn=dsn)


def test_video_workers_claim_distinct_episodes_up_to_the_configured_limit(closed_loop):
    from threading import Barrier
    from concurrent.futures import ThreadPoolExecutor
    owner,_,_,_,dsn,_=closed_loop
    identities=[]
    for key in ('video-a','video-b','video-c'):
        identities.append(create(closed_loop,key=key,video=True)['podcast_id']);complete(dsn)
    # 預設 1 條：與原本相同，已有一集在跑就不再領。
    first=videos.claim(dsn=dsn);assert videos.claim(dsn=dsn) is None
    with database_session(dsn) as db:
        row=db.get(PodcastVideo,first['video_id']);row.status='pending';row.lease_token=row.lease_expires_at=None
    barrier=Barrier(2)
    def worker(_):
        barrier.wait()
        for _ in range(100):
            # advisory lock 被另一條拿走時回 None，實際 worker 下一輪再領。
            if (state:=videos.claim(dsn=dsn,workers=2)):return state
    with ThreadPoolExecutor(max_workers=2) as pool:a,b=pool.map(worker,range(2))
    assert a and b and a['video_id']!=b['video_id']
    assert videos.claim(dsn=dsn,workers=2) is None
    with database_session(dsn) as db:
        db.get(PodcastVideo,a['video_id']).lease_expires_at=datetime.now(UTC)-timedelta(seconds=1)
    # 過期租約不再占名額：先依原規則標為中斷，再由空出的名額領最後一集，不碰仍在跑的那集。
    assert videos.claim(dsn=dsn,workers=2) is None
    assert videos.read(owner.learner_id,a['podcast_id'],0,dsn=dsn)['error_code']=='VIDEO_INTERRUPTED'
    c=videos.claim(dsn=dsn,workers=2)
    assert {a['podcast_id'],b['podcast_id'],c['podcast_id']}==set(identities)
    assert videos.read(owner.learner_id,b['podcast_id'],0,dsn=dsn)['status']=='running'
    assert videos.finish(b,bundle=bundle(b),dsn=dsn) and videos.finish(c,bundle=bundle(c),dsn=dsn)


def test_stale_source_does_not_publish(closed_loop):
    owner,_,_,_,dsn,_=closed_loop;identity=ready(closed_loop);claim=videos.claim(dsn=dsn)
    with database_session(dsn) as db:
        p=db.get(Podcast,identity);episodes=deepcopy(p.episodes);episodes[0]['audio']['sha256']='f'*64;p.episodes=episodes
    assert videos.finish(claim,bundle=bundle(claim),dsn=dsn)
    assert videos.read(owner.learner_id,identity,0,dsn=dsn)['video'] is None
    with database_session(dsn) as db:assert db.scalar(select(Artifact).where(Artifact.kind=='podcast_video')) is None


def test_video_worker_reports_provider_failure_but_audio_remains_ready(closed_loop,monkeypatch):
    owner,_,_,_,dsn,_=closed_loop;identity=ready(closed_loop)
    def failed(*args):raise SourceError('VIDEO_DISK_SPACE_LOW')
    monkeypatch.setattr(videos,'provider',failed)
    assert videos.step(dsn=dsn)
    assert videos.read(owner.learner_id,identity,0,dsn=dsn)['error_code']=='VIDEO_DISK_SPACE_LOW'
    assert podcasts.read_podcast(owner.learner_id,identity,dsn=dsn)['status']=='ready'


def test_video_api_owner_ranges_and_timeline(closed_loop,monkeypatch):
    import runtime.api.app as api
    monkeypatch.setattr(api,'runtime_binding',lambda _: {})
    owner,_,settings,_,dsn,token=closed_loop;identity=ready(closed_loop)
    claim=videos.claim(dsn=dsn);videos.finish(claim,bundle=bundle(claim),dsn=dsn)
    origin='http://127.0.0.1:4173';client=TestClient(create_app(ApiSettings(profile='local',public_origin=origin,secure_cookie=False,local_config=settings,dsn=dsn)),base_url=origin)
    root=f'/v1/podcasts/{identity}/episodes/0'
    assert client.get(root+'/video/media').status_code==401
    client.cookies.set('studydy_session',token)
    assert client.get(root+'/video').json()['status']=='ready'
    response=client.get(root+'/video/media',headers={'Range':'bytes=4-7'})
    assert response.status_code==206 and response.content==b'ftyp'
    assert response.headers['cache-control']=='private, no-store'
    assert client.get(root+'/timeline').json()['granularity']=='script_cue'
    assert client.get(root+'/subtitles').text.startswith('WEBVTT')
    stranger=register_account('video-other@example.com','Valid-password-12',dsn=dsn)
    client.cookies.set('studydy_session',stranger.raw_token)
    assert client.get(root+'/video/media').status_code==404


def test_visual_caption_anchor_is_checked_before_writing_the_video_artifact(closed_loop):
    owner,_,_,_,dsn,_=closed_loop;identity=ready(closed_loop);state=videos.claim(dsn=dsn)
    value=bundle(state)
    value['alignment']['caption_alignment']={'cues':[{'parts':c['parts']} for c in value['cues']],
                                              'alignment':deepcopy(value['alignment'])}
    mark={**value['plan']['pages'][0]['emphasis'][0],'end_cue':0,'caption_index':99}
    value['plan']['pages'][0]['emphasis']=[mark]
    with pytest.raises(SourceError,match='VIDEO_STORYBOARD_INVALID'):
        videos.finish(state,bundle=value,dsn=dsn)
    with database_session(dsn) as db:
        assert db.scalar(select(Artifact).where(Artifact.kind=='podcast_video')) is None
    mark['caption_index']=0
    assert videos.finish(state,bundle=value,dsn=dsn)
    manifest=videos.ready_manifest(owner.learner_id,identity,0,dsn=dsn)
    assert manifest['timeline']['captions'] and manifest['caption_alignment']


def test_material_removal_cascades_video_and_quarantines_media(closed_loop):
    owner,source,_,_,dsn,_=closed_loop;identity=ready(closed_loop)
    claim=videos.claim(dsn=dsn);videos.finish(claim,bundle=bundle(claim),dsn=dsn)
    assert request_material_discard(owner.learner_id,source.material_id,dsn=dsn)=='removed'
    with database_session(dsn) as db:
        assert db.scalar(select(PodcastVideo)) is None
        assert db.scalar(select(Artifact)) is None


@pytest.mark.parametrize('delivery',['solo','dialogue'])
def test_delivery_automatically_queues_video_and_keeps_original_roles(closed_loop,delivery):
    owner,source,_,document,dsn,_=closed_loop
    saved=podcasts.create_podcast(owner.learner_id,source.material_id,document['revision'],'合成模式驗證',
        [c['concept_id'] for c in document['concepts']],'video-delivery-'+delivery,delivery=delivery,video=True,dsn=dsn)
    state=podcasts.claim_step(dsn=dsn)
    value = script(state, lambda item: [
        {'speaker':'host','text':'這個觀念要如何解釋？'},{'speaker':'guest','text':item['text']}
    ] if delivery=='dialogue' else [{'speaker':'host','text':item['text']}])
    assert podcasts.finish_step(state,script=value,dsn=dsn)
    from materials.test_podcasts import wav
    state=podcasts.claim_step(dsn=dsn)
    assert podcasts.finish_step(state,audio=wav(),audio_provider='synthetic',dsn=dsn)
    assert videos.read(owner.learner_id,saved['podcast_id'],0,dsn=dsn)['status']=='pending'
    state=videos.claim(dsn=dsn);assert videos.finish(state,bundle=bundle(state),dsn=dsn)
    manifest=videos.ready_manifest(owner.learner_id,saved['podcast_id'],0,dsn=dsn)
    assert [t for cue in manifest['timeline']['segments'] for t in cue['turns']]==[{key: t[key] for key in ('speaker', 'text')} for s in value['segments'] for t in s['turns']]
    assert podcasts.read_podcast(owner.learner_id,saved['podcast_id'],dsn=dsn)['delivery']==delivery
