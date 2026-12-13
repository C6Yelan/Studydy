"""私人匯出入口：沿用各領域讀取的擁有者與固定版本核對。

- 將筆記、知識地圖及診斷結果轉成下載檔。
- 接收概念卡圖像並組成匯出檔，提供 Podcast 逐字稿、音訊與影片的下載。
關係：由 app.py 註冊，內容由各功能服務讀取，檔案由匯出模組組裝。
流程位置：瀏覽器匯出請求 → 核對身分與版本 → 產檔或串流既有影片。
"""
from typing import Literal
import re
from urllib.parse import quote
from uuid import UUID

from fastapi import Depends, Request, Response
from fastapi.responses import FileResponse
import asyncio
from pydantic import Field
from .models import _Closed
from . import request_context
from ..notes import material_notes, note_highlights, note_marks
from ..exports import export_documents, export_cards
from ..learning.learning_activity import record_export

async def export_slot(request: Request):
    # MP4 只傳既有檔案，不進產檔佇列。
    if request.path_params.get('format') == 'mp4':
        yield
        return
    # 等待不佔用 sync route／FileResponse 共用的工作執行緒。
    async with request.app.state.export_slots:
        yield


MIME = {'md': 'text/markdown; charset=utf-8', 'pdf': 'application/pdf',
        'docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
        'zip': 'application/zip', 'apkg': 'application/octet-stream',
        'mp3': 'audio/mpeg', 'mp4': 'video/mp4'}


def material_name(db, learner, material_id):
    from sqlalchemy import select
    from ..storage.tables import Material
    return db.scalar(select(Material.display_name).where(
        Material.learner_id == learner, Material.material_id == material_id))


def file_stem(material_name, fallback):
    """檔名用教材名稱：去掉原檔副檔名，並換掉檔案系統不接受的字元。"""
    stem = re.sub(r'\.(pdf|pptx?|docx?|png|jpe?g|mp3|m4a|wav|mp4)$', '', material_name, flags=re.I)
    return re.sub(r'[\\/:*?"<>|]', '_', stem).strip() or fallback


def download(data, filename, format):
    if format == 'pdf':
        data = export_documents.compact_pdf(data)
    return Response(data, media_type=MIME[format], headers={
        'Content-Disposition': f"attachment; filename*=UTF-8''{quote(filename, safe='')}",
        'Cache-Control': 'private, no-store', 'X-Content-Type-Options': 'nosniff'})


class CardImage(_Closed):
    concept_id: str = Field(max_length=200)
    page: int = Field(ge=0)
    png: str = Field(max_length=8000000)


class CardExportCreate(_Closed):
    version: int = Field(ge=1)
    format: Literal['apkg', 'pdf', 'zip']


class CardExportBatch(_Closed):
    offset: int = Field(ge=0)
    images: list[CardImage] = Field(min_length=1, max_length=2)


def install(app, settings):
    app.state.export_slots = asyncio.Semaphore(2)

    @app.get('/v1/materials/{material_id}/knowledge-structures/{revision}/notes/{kind}/export/{format}', tags=['exports'], dependencies=[Depends(export_slot, scope="function")])
    def note(request: Request, material_id: UUID, revision: str,
             kind: Literal['summary', 'full'], format: Literal['md', 'pdf', 'docx']):
        learner = request_context.owner_id(request, settings)
        view = material_notes.read(learner, material_id, revision, kind, dsn=settings.dsn)
        if view['content_generation'] is None:
            raise request_context.ApiFailure('RESOURCE_NOT_FOUND')
        view['knowledge_structure_revision'] = view['content_revision']
        from ..notes import note_anchors
        highlights = note_highlights.listing(learner, material_id, revision, kind, dsn=settings.dsn, view=view)
        marked = note_marks.apply(note_anchors.targets(view['paragraphs'], view['sections']), highlights)
        view['paragraphs'] = [p for p in marked if p.get('target_type') != 'section']
        headings = {p['id']: p['heading'] for p in marked if p.get('target_type') == 'section'}
        view['sections'] = [{**s, 'heading': headings['section:' + s['section_id']]} for s in view['sections']]
        from ..storage.database import database_session
        with database_session(settings.dsn) as db:
            view['material_name'] = material_name(db, learner, material_id)
        render = {'md': export_documents.note_markdown, 'pdf': export_documents.note_pdf, 'docx': export_documents.note_docx}[format]
        title = "複習速覽" if kind == "summary" else "完整筆記"
        response = download(render(view), f'{file_stem(view["material_name"], "筆記")}-{title}.{format}', format)
        record_export(learner, 'notes', dsn=settings.dsn)
        return response

    @app.post('/v1/card-sets/{identity}/exports', tags=['exports'], dependencies=[Depends(export_slot, scope="function")])
    def start_cards(request: Request, identity: UUID, body: CardExportCreate):
        return export_cards.create(request_context.owner_id(request, settings), identity, body.version, body.format, dsn=settings.dsn)

    @app.put('/v1/card-sets/{identity}/exports/{upload_id}', tags=['exports'], dependencies=[Depends(export_slot, scope="function")])
    def upload_cards(request: Request, identity: UUID, upload_id: UUID, body: CardExportBatch):
        return export_cards.append(request_context.owner_id(request, settings), identity, upload_id, body.offset, body.images, dsn=settings.dsn)

    @app.delete('/v1/card-sets/{identity}/exports/{upload_id}', tags=['exports'], dependencies=[Depends(export_slot, scope="function")])
    def cancel_cards(request: Request, identity: UUID, upload_id: UUID):
        return export_cards.cancel(request_context.owner_id(request, settings), identity, upload_id)

    def card_download_file(request: Request, identity: UUID, upload_id: UUID):
        learner = request_context.owner_id(request, settings)
        # 產檔名額在路由函式結束時歸還，臨時檔仍由這個相依函式鎖到傳送結束。
        with export_cards.finish(learner, identity, upload_id, dsn=settings.dsn) as result:
            record_export(learner, 'cards', dsn=settings.dsn)
            yield result

    @app.post('/v1/card-sets/{identity}/exports/{upload_id}/download', tags=['exports'], dependencies=[Depends(export_slot, scope="function")])
    def download_cards(file=Depends(card_download_file)):
        path, format, name = file
        return FileResponse(path, media_type=MIME[format], filename=f'{file_stem(name, "概念卡")}.{format}',
            headers={'Cache-Control': 'private, no-store', 'X-Content-Type-Options': 'nosniff'})

    @app.get('/v1/materials/{material_id}/knowledge-structures/{revision}/map/export/md', tags=['exports'], dependencies=[Depends(export_slot, scope="function")])
    def knowledge_map(request: Request, material_id: UUID, revision: str):
        from ..storage.database import database_session
        from ..storage import knowledge_reads
        from ..exports import export_map
        from sqlalchemy import text
        learner = request_context.owner_id(request, settings)
        # 大綱、重點和分區用同一份讀取快照組合，避免匯出混入不同時點的資料。
        with database_session(settings.dsn) as db:
            db.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY'))
            outline = knowledge_reads.outline(db, learner, material_id, revision)
            details = {row.concept_id: row.payload['concept'] for row in knowledge_reads.read_concepts(
                db, learner, material_id, revision, [c['concept_id'] for c in outline['concepts']])}
            view = {**outline, 'material_name': material_name(db, learner, material_id),
                    'concepts': [{**c, 'claims':details[c['concept_id']]['claims']} for c in outline['concepts']]}
            regions = knowledge_reads.regions(db, learner, material_id, revision, outline_view=outline)
        name = file_stem(view['material_name'], '概念大綱')
        response = download(export_map.markdown(view, regions), f'{name}.md', 'md')
        record_export(learner, 'map', dsn=settings.dsn)
        return response

    @app.get('/v1/materials/{material_id}/knowledge-structures/{revision}/learning-diagnosis/export/pdf', tags=['exports'], dependencies=[Depends(export_slot, scope="function")])
    def diagnosis(request: Request, material_id: UUID, revision: str):
        from ..storage.database import database_session
        from learning_adaptation.learning_insights import read_diagnosis
        from sqlalchemy import text
        learner = request_context.owner_id(request, settings)
        with database_session(settings.dsn) as db:
            db.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY'))
            view = read_diagnosis(db, learner, material_id, revision)
            stem = file_stem(material_name(db, learner, material_id), '教材')
        response = download(export_documents.diagnosis_pdf(view), f'{stem}-學習診斷.pdf', 'pdf')
        record_export(learner, 'diagnosis', dsn=settings.dsn)
        return response

    @app.get('/v1/podcasts/{identity}/episodes/{index}/export/{format}', tags=['exports'], dependencies=[Depends(export_slot, scope="function")])
    def podcast(request: Request, identity: UUID, index: int, format: Literal['md', 'mp3', 'mp4']):
        from ..podcast import podcasts, podcast_videos
        from ..exports import export_podcast
        from .scene_routes import load_timeline
        from ..storage.artifacts import open_verified_artifact
        from .media import artifact_response
        learner = request_context.owner_id(request, settings)
        view = podcasts.read_podcast(learner, identity, dsn=settings.dsn)
        if view['status'] != 'ready' or not 0 <= index < len(view['episodes']):
            raise request_context.ApiFailure('RESOURCE_NOT_FOUND')
        episode = view['episodes'][index]
        filename = f'{view["name"]}-第{index + 1}集.{format}'
        # Markdown 依賴目前分集的對齊結果，MP3 需要轉碼，MP4 直接串流已產出的檔案。
        if format == 'md':
            try:
                timeline = load_timeline(learner, identity, index, dsn=settings.dsn)
            except request_context.ApiFailure as error:
                if error.reason_code in ('PODCAST_TIMELINE_NOT_READY', 'PODCAST_TIMELINE_UNAVAILABLE', 'PODCAST_TIMELINE_SOURCE_MISMATCH'):
                    raise request_context.ApiFailure('SCENE_CONFLICT') from None
                raise
            response = download(export_podcast.transcript(view, index, timeline), filename, format)
            record_export(learner, 'podcast', dsn=settings.dsn)
            return response
        if format == 'mp4':
            manifest = podcast_videos.ready_manifest(learner, identity, index, dsn=settings.dsn)
            if manifest is None:
                raise request_context.ApiFailure('RESOURCE_NOT_FOUND')
            response = artifact_response(request, open_verified_artifact(learner, manifest['artifact_id'], dsn=settings.dsn, stream=True), MIME[format])
            response.headers['Content-Disposition'] = f"attachment; filename*=UTF-8''{quote(filename, safe='')}"
            record_export(learner, 'podcast', dsn=settings.dsn)
            return response
        with open_verified_artifact(learner, UUID(episode['audio']['artifact_id']), dsn=settings.dsn) as source:
            data = export_podcast.mp3(source.file)
        response = download(data, filename, format)
        record_export(learner, 'podcast', dsn=settings.dsn)
        return response
