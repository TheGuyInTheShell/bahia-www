"""Controller API: Knowledge.

Catálogo de áreas, referencias del corpus global y su estado de índice. El
contenido canónico vive en el repositorio Git de Knowledge; aquí solo hay
referencias y procedencia.
"""

from typing import Literal, cast

from fastapi import Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession

from core.config.settings import settings
from core.database import get_async_db
from core.lib.debug import bind_correlation, reset_correlation
from core.lib.debug.session_trace import (
    TRACE_RUN_HEADER,
    bind_test_trace,
    normalize_trace_run_id,
    reset_test_trace,
    trace_enabled,
)
from core.lib.decorators import Get, Post, Put
from core.lib.decorators.services import Services
from core.lib.debug import emit_test_trace
from core.lib.http.errors import api_error, correlation_id
from core.lib.i18n.dependencies import active_locale
from core.lib.register import Controller
from core.security.guards import guard
from core.security.shield import Shield

from src.api.knowledge.types import (
    CommitNeed,
    CommitStatus,
    KnowledgeCommitAreaChoice,
    KnowledgeCommitClarification,
    KnowledgeCommitDecision,
    KnowledgeCommitDocumentLink,
    KnowledgeCommitPreparedDocument,
    KnowledgeCommitRequest,
    KnowledgeCommitResponse,
    KnowledgeCommitTypesResponse,
    KnowledgeContextVersionResponse,
    KnowledgeFindRequest,
    KnowledgeFindResponse,
    KnowledgeGetItemResponse,
    KnowledgeGetRequest,
    KnowledgeGetResponse,
    KnowledgeOutputFormat,
    KnowledgeSearchRequest,
    KnowledgeSearchResponse,
)
from src.modules.knowledge.commit.constants import COMMIT_READY
from src.modules.knowledge.commit.schemas import (
    AreaChoice,
    CommitClarification,
    CommitDecision,
    CommitOperationState,
    DocumentClarificationChoice,
    KnowledgeCommitPreparation,
    PreparedCommitDocument,
    PreparedDocumentLink,
)
from src.modules.knowledge.area.schemas import KnowledgeAreaWrite
from src.modules.knowledge.area.services import KnowledgeAreaService
from src.modules.knowledge.area_access.services import RoleKnowledgeAreaService
from src.modules.knowledge.actor.schemas import KnowledgeActorWrite
from src.modules.knowledge.actor.services import KnowledgeActorService
from src.modules.knowledge.commit.services import KnowledgeCommitService
from src.modules.knowledge.command.services import KnowledgeCommandService
from src.modules.knowledge.command.parser import command_mode
from src.modules.documents.commit_index.reindex import CommitIndexReindexService
from src.modules.documents.search.schemas import (
    KnowledgeGetRequest as SearchGetRequest,
)
from src.modules.ai.operations.services import QueryOperationService
from src.api.operations.types import (
    QueryOperationRequest,
    QueryOperationResponse,
    QueryOperationTarget,
)
from src.modules.knowledge.document.services import KnowledgeDocumentService
from src.modules.knowledge.find.services import KnowledgeFindService
from src.modules.knowledge.search.services import KnowledgeSearchService
from src.modules.knowledge.search.services import select_single_hit
from src.modules.users.services import UsersService


def _ensure_search_command(content: str) -> None:
    if command_mode(content) == "find":
        raise HTTPException(
            status_code=422,
            detail="Use POST /knowledge/find for the $[find] command.",
        )


def _ensure_find_command(content: str) -> None:
    if command_mode(content) != "find":
        raise HTTPException(
            status_code=422,
            detail="POST /knowledge/find only accepts the $[find] command.",
        )


def _bind_request_trace(request: Request, user_id: int):
    """Liga la petición a un run de laboratorio, o falla antes del servicio.

    Sin cabecera no hay captura: el comportamiento normal no cambia. Con
    cabecera, la captura debe estar habilitada y el run debe ser un UUID.
    """
    raw = request.headers.get(TRACE_RUN_HEADER)
    if raw is None:
        return None
    if not trace_enabled():
        raise HTTPException(
            status_code=403,
            detail="Knowledge test trace is not enabled.",
        )
    run_id = normalize_trace_run_id(raw)
    if run_id is None:
        raise HTTPException(
            status_code=422,
            detail=f"{TRACE_RUN_HEADER} must be a UUID.",
        )
    return bind_test_trace(user_id, run_id)


def _reset_request_trace(token) -> None:
    if token is not None:
        reset_test_trace(token)


def _commit_document_link(link: PreparedDocumentLink) -> KnowledgeCommitDocumentLink:
    return KnowledgeCommitDocumentLink(
        path=link.path,
        title=link.title,
        description=link.description,
    )


def _commit_document(
    document: PreparedCommitDocument,
) -> KnowledgeCommitPreparedDocument:
    return KnowledgeCommitPreparedDocument(
        document_id=document.document_id,
        content=document.content,
        type=document.document_type,
        category=document.category,
        area=document.area,
        title=document.title,
        path=document.path,
        status=document.status,
        links=[_commit_document_link(link) for link in document.links],
        specialist=document.specialist,
        specialist_status=document.specialist_status,
        rectification_status=document.rectification_status,
        rectification_attempts=document.rectification_attempts,
        message=document.message,
        commit=document.commit,
        reference=document.reference,
    )


def _commit_area_choice(choice: AreaChoice) -> KnowledgeCommitAreaChoice:
    return KnowledgeCommitAreaChoice(
        category=choice.category,
        area=choice.area,
        description=choice.description,
    )


def _commit_clarification(
    clarification: CommitClarification | None,
) -> KnowledgeCommitClarification | None:
    if clarification is None:
        return None
    return KnowledgeCommitClarification(
        needs=clarification.needs,
        message=clarification.message,
        document_ids=list(clarification.document_ids),
        type_choices=list(clarification.type_choices),
        area_choices=[
            _commit_area_choice(choice) for choice in clarification.area_choices
        ],
    )


def _commit_decision(decision: CommitDecision | None) -> KnowledgeCommitDecision | None:
    if decision is None:
        return None
    return KnowledgeCommitDecision(
        action=decision.action,
        status=decision.status,
        at=decision.at,
        user_id=decision.user_id,
        commit=decision.commit,
        message=decision.message,
        document_index_status=decision.document_index_status,
        commit_artifact_status=decision.commit_artifact_status,
    )


def _commit_response(
    result: KnowledgeCommitPreparation | CommitOperationState,
    operation_id: str,
) -> KnowledgeCommitResponse:
    """Mapea la preparación legacy o el estado multi-documento al contrato HTTP."""
    documents = getattr(result, "documents", ())
    clarification = getattr(result, "clarification", None)
    decision = getattr(result, "decision", None)
    type_choices: list[str] = list(getattr(result, "type_choices", ()))
    area_choices = list(getattr(result, "area_choices", ()))
    if clarification is not None:
        type_choices = list(clarification.type_choices)
        area_choices = list(clarification.area_choices)

    message = getattr(result, "message", "")
    if not message and clarification is not None:
        message = clarification.message
    if not message and decision is not None:
        message = decision.message

    return KnowledgeCommitResponse(
        operation_id=getattr(result, "operation_id", "") or operation_id,
        status=cast(CommitStatus, getattr(result, "status", "") or COMMIT_READY),
        content=getattr(result, "content", ""),
        normalized=getattr(result, "normalized", False),
        model=getattr(result, "model", ""),
        type=getattr(result, "document_type", ""),
        category=getattr(result, "category", ""),
        area=getattr(result, "area", ""),
        needs=cast(
            CommitNeed,
            (
                getattr(result, "needs", "")
                or (clarification.needs if clarification is not None else "")
            ),
        ),
        type_confidence=getattr(result, "type_confidence", 0.0),
        area_confidence=getattr(result, "area_confidence", 0.0),
        type_choices=type_choices,
        area_choices=[
            _commit_area_choice(choice) for choice in area_choices
        ],
        message=message,
        path=getattr(result, "path", ""),
        commit=getattr(result, "commit", "")
        or getattr(result, "commit_sha", ""),
        reference=getattr(result, "reference", ""),
        document_index_status=(
            getattr(result, "document_index_status", "")
            or getattr(decision, "document_index_status", "")
        ),
        commit_artifact_status=(
            getattr(result, "commit_artifact_status", "")
            or getattr(decision, "commit_artifact_status", "")
        ),
        documents=[_commit_document(document) for document in documents],
        clarification=_commit_clarification(clarification),
        decision=_commit_decision(decision),
    )


@Shield.register(context="Knowledge API")
@Services(
    UsersService,
    KnowledgeAreaService,
    RoleKnowledgeAreaService,
    KnowledgeDocumentService,
    KnowledgeActorService,
    KnowledgeCommitService,
    KnowledgeCommandService,
    KnowledgeSearchService,
    KnowledgeFindService,
    CommitIndexReindexService,
    QueryOperationService,
)
class KnowledgeController(Controller):
    UsersService: UsersService
    KnowledgeAreaService: KnowledgeAreaService
    RoleKnowledgeAreaService: RoleKnowledgeAreaService
    KnowledgeDocumentService: KnowledgeDocumentService
    KnowledgeActorService: KnowledgeActorService
    KnowledgeCommitService: KnowledgeCommitService
    KnowledgeCommandService: KnowledgeCommandService
    KnowledgeSearchService: KnowledgeSearchService
    KnowledgeFindService: KnowledgeFindService
    CommitIndexReindexService: CommitIndexReindexService
    QueryOperationService: QueryOperationService

    @Get("/actor-profile")
    @Shield.need(
        name="knowledge.actor.read",
        action="read",
        type="endpoint",
        description="Lee el perfil global de Actor del usuario autenticado.",
    )
    async def get_actor_profile(
        self,
        request: Request,
        db: AsyncSession = Depends(get_async_db),
    ):
        user_id, error = await self.UsersService.get_current_user_id(request, db=db)
        if error:
            return api_error(error, correlation_id(request))
        result, error = await self.KnowledgeActorService.get_actor_profile(
            user_id, db=db
        )
        if error:
            return api_error(error, correlation_id(request))
        return result

    @Put("/actor-profile")
    @Shield.need(
        name="knowledge.actor.write",
        action="update",
        type="endpoint",
        description="Crea o actualiza el perfil global de Actor del usuario autenticado.",
    )
    async def upsert_actor_profile(
        self,
        request: Request,
        payload: KnowledgeActorWrite,
        db: AsyncSession = Depends(get_async_db),
    ):
        user_id, error = await self.UsersService.get_current_user_id(request, db=db)
        if error:
            return api_error(error, correlation_id(request))
        result, error = await self.KnowledgeActorService.upsert_actor_profile(
            user_id, payload, db=db
        )
        if error:
            return api_error(error, correlation_id(request))
        return result

    @Get("/areas")
    @Shield.need(
        name="knowledge.areas.read",
        action="read",
        type="endpoint",
        description="Lista las áreas de conocimiento con su alcance.",
    )
    async def list_areas(
        self,
        request: Request,
        category: str | None = None,
        db: AsyncSession = Depends(get_async_db),
    ):
        _, error = await self.UsersService.get_current_user_id(request, db=db)
        if error:
            return api_error(error, correlation_id(request))
        result, error = await self.KnowledgeAreaService.list_areas(
            category=category, db=db
        )
        if error:
            return api_error(error, correlation_id(request))
        return result

    @Get(
        "/context/version",
        response_model=KnowledgeContextVersionResponse,
    )
    async def get_context_version(
        self,
        request: Request,
        db: AsyncSession = Depends(get_async_db),
    ):
        """Public cache validator; area names and descriptions stay protected."""
        access_version, error = await self.RoleKnowledgeAreaService.get_access_version(
            db=db
        )
        if error:
            return api_error(error, correlation_id(request))
        result, error = await self.KnowledgeAreaService.get_context(
            access_version=access_version or "", db=db
        )
        if error:
            return api_error(error, correlation_id(request))
        assert result is not None
        return KnowledgeContextVersionResponse(version=result.version)

    @Post("/areas")
    @Shield.need(
        name="knowledge.areas.create",
        action="create",
        type="endpoint",
        description="Crea un área de conocimiento con su carpeta e índice.",
    )
    async def create_area(
        self,
        request: Request,
        payload: KnowledgeAreaWrite,
        db: AsyncSession = Depends(get_async_db),
    ):
        user_id, error = await self.UsersService.get_current_user_id(request, db=db)
        if error:
            return api_error(error, correlation_id(request))
        result, error = await self.KnowledgeAreaService.create_area(
            payload, user_id=user_id, db=db
        )
        if error:
            return api_error(error, correlation_id(request))
        return result

    @Get("/areas/{category}/{slug}")
    @Shield.need(
        name="knowledge.areas.read",
        action="read",
        type="endpoint",
        description="Detalle de un área de conocimiento.",
    )
    async def get_area(
        self,
        request: Request,
        category: str,
        slug: str,
        db: AsyncSession = Depends(get_async_db),
    ):
        _, error = await self.UsersService.get_current_user_id(request, db=db)
        if error:
            return api_error(error, correlation_id(request))
        result, error = await self.KnowledgeAreaService.get_area_by_slug(
            category, slug, db=db
        )
        if error:
            return api_error(error, correlation_id(request))
        return result

    @Put("/areas/{area_id}")
    @Shield.need(
        name="knowledge.areas.update",
        action="update",
        type="endpoint",
        description="Actualiza el título, descripción e índice de un área.",
    )
    async def update_area(
        self,
        request: Request,
        area_id: int,
        payload: KnowledgeAreaWrite,
        db: AsyncSession = Depends(get_async_db),
    ):
        user_id, error = await self.UsersService.get_current_user_id(request, db=db)
        if error:
            return api_error(error, correlation_id(request))
        result, error = await self.KnowledgeAreaService.update_area(
            area_id, payload, user_id=user_id, db=db
        )
        if error:
            return api_error(error, correlation_id(request))
        return result

    @Get("/documents")
    @Shield.need(
        name="knowledge.documents.read",
        action="read",
        type="endpoint",
        description="Lista las referencias del corpus global.",
    )
    async def list_documents(
        self,
        request: Request,
        area_id: int | None = None,
        db: AsyncSession = Depends(get_async_db),
    ):
        _, error = await self.UsersService.get_current_user_id(request, db=db)
        if error:
            return api_error(error, correlation_id(request))
        result, error = await self.KnowledgeDocumentService.list_documents(
            area_id=area_id, db=db
        )
        if error:
            return api_error(error, correlation_id(request))
        return result

    @Get("/commit/types")
    @Shield.need(
        name="knowledge.documents.write",
        action="write",
        type="endpoint",
        description="Lista los tipos OKF que acepta el commit explícito a Knowledge.",
    )
    async def list_commit_types(self, request: Request):
        result, error = await self.KnowledgeCommitService.list_commit_types()
        if error:
            return api_error(error, correlation_id(request))
        assert result is not None
        return KnowledgeCommitTypesResponse(types=list(result))

    @Post("/commit")
    @guard.rate_limit(
        requests=settings.RATE_LIMIT_SEARCH_REQUESTS,
        window=settings.RATE_LIMIT_SEARCH_WINDOW,
    )
    @Shield.need(
        name="knowledge.documents.write",
        action="write",
        type="endpoint",
        description="Prepara, aprueba o rechaza un documento en Knowledge.",
    )
    async def commit(
        self,
        request: Request,
        payload: KnowledgeCommitRequest,
        db: AsyncSession = Depends(get_async_db),
    ):
        user_id, error = await self.UsersService.get_current_user_id(request, db=db)
        if error:
            return api_error(error, correlation_id(request))
        trace_token = _bind_request_trace(request, user_id)
        correlation = correlation_id(request)
        token = bind_correlation(correlation)
        cache = getattr(request.app.state, "CACHE", None)
        try:
            if payload.action == "approve":
                result, error = await self.KnowledgeCommitService.approve(
                    user_id=user_id,
                    operation_id=payload.operation_id,
                    db=db,
                )
            elif payload.action == "decline":
                result, error = await self.KnowledgeCommitService.decline(
                    user_id=user_id,
                    operation_id=payload.operation_id,
                    db=db,
                )
            elif payload.action == "reject":
                result, error = await self.KnowledgeCommitService.reject(
                    user_id=user_id,
                    operation_id=payload.operation_id,
                    db=db,
                )
            elif payload.clarifications:
                result, error = (
                    await self.KnowledgeCommitService.continue_documents(
                        user_id=user_id,
                        operation_id=payload.operation_id,
                        clarifications=[
                            DocumentClarificationChoice(
                                document_id=item.document_id,
                                document_type=item.type or "",
                                area=item.area or "",
                            )
                            for item in payload.clarifications
                        ],
                        locale=active_locale(request),
                        db=db,
                    )
                )
            elif payload.perspectives is not None:
                result, error = (
                    await self.KnowledgeCommitService.prepare_documents(
                        payload.content,
                        perspectives=payload.perspectives,
                        user_id=user_id,
                        operation_id=payload.operation_id,
                        locale=active_locale(request),
                        db=db,
                        cache=cache,
                    )
                )
            else:
                result, error = await self.KnowledgeCommitService.start(
                    payload.content,
                    user_id=user_id,
                    operation_id=payload.operation_id,
                    document_type=payload.type,
                    area=payload.area,
                    locale=active_locale(request),
                    db=db,
                    cache=cache,
                )
            if error:
                return api_error(
                    error,
                    correlation,
                    details=getattr(error, "details", None),
                )
            assert result is not None
            return _commit_response(result, payload.operation_id)
        finally:
            reset_correlation(token)
            _reset_request_trace(trace_token)

    @Post("/commits/{commit_sha}/reindex")
    @Shield.need(
        name="knowledge.commits.reindex",
        action="write",
        type="endpoint",
        description="Reindexa memo y diff de un commit confirmado en Knowledge.",
    )
    async def reindex_commit(
        self,
        request: Request,
        commit_sha: str,
        db: AsyncSession = Depends(get_async_db),
    ):
        _, error = await self.UsersService.get_current_user_id(request, db=db)
        if error:
            return api_error(error, correlation_id(request))
        result, error = await self.CommitIndexReindexService.reindex_commit(
            scope="knowledge",
            repo_ref=settings.KNOWLEDGE_REPO_REF,
            workspace_id=None,
            commit_sha=commit_sha,
            db=db,
        )
        if error:
            return api_error(error, correlation_id(request))
        return result

    @Post("/query-operations")
    @guard.rate_limit(
        requests=settings.RATE_LIMIT_SEARCH_REQUESTS,
        window=settings.RATE_LIMIT_SEARCH_WINDOW,
    )
    @Shield.need(
        name="knowledge.query.execute",
        action="read",
        type="endpoint",
        description="Consulta explícita sobre destinos autorizados de Knowledge.",
    )
    async def query_operation(
        self,
        request: Request,
        payload: QueryOperationRequest,
        db: AsyncSession = Depends(get_async_db),
    ):
        user_id, error = await self.UsersService.get_current_user_id(request, db=db)
        if error:
            return api_error(error, correlation_id(request))
        trace_token = _bind_request_trace(request, user_id)
        try:
            result, error = await self.QueryOperationService.execute(
                user_id=user_id,
                instruction=payload.instruction,
                workspace_id=None,
                operation_id=payload.operation_id,
                locale=active_locale(request),
                db=db,
            )
        finally:
            _reset_request_trace(trace_token)
        if error:
            return api_error(error, correlation_id(request))
        assert result is not None
        return QueryOperationResponse(
            status=result.status,
            answer=result.answer,
            citations=list(result.citations),
            destinations=[
                QueryOperationTarget(
                    id=destination.id,
                    scope=destination.scope,
                    repo_ref=destination.repo_ref,
                    workspace_id=destination.workspace_id,
                    category=destination.category,
                    area=destination.area,
                )
                for destination in result.destinations
            ],
            hits=list(result.hits),
            clarification=result.clarification,
        )

    @Post("/search")
    @guard.rate_limit(
        requests=settings.RATE_LIMIT_SEARCH_REQUESTS,
        window=settings.RATE_LIMIT_SEARCH_WINDOW,
    )
    @Shield.need(
        name="knowledge.documents.read",
        action="read",
        type="endpoint",
        description="Busca en el corpus global de Knowledge y devuelve fuentes trazables.",
    )
    async def search(
        self,
        request: Request,
        payload: KnowledgeSearchRequest,
        db: AsyncSession = Depends(get_async_db),
    ):
        user_id, error = await self.UsersService.get_current_user_id(request, db=db)
        if error:
            return api_error(error, correlation_id(request))
        trace_token = _bind_request_trace(request, user_id)
        try:
            if payload.content:
                _ensure_search_command(payload.content)
            mode = payload.mode
            query = payload.query
            area = payload.area
            output_format: KnowledgeOutputFormat = (
                payload.output_format or "references"
            )
            if payload.content and payload.content.strip():
                resolution = await self.KnowledgeCommandService.resolve(
                    payload.content,
                    locale=active_locale(request),
                    db=db,
                )
                if resolution.command is None:
                    return KnowledgeSearchResponse(
                        scope="global",
                        retrieval="lexical",
                        ambiguous=False,
                        clarification=resolution.message,
                        hits=[],
                        output_format=output_format,
                    )
                mode = resolution.command.mode
                query = resolution.command.query
                area = resolution.command.area
                output_format = cast(
                    KnowledgeOutputFormat,
                    payload.output_format or resolution.command.output_format,
                )
                if mode not in {"search", "search:one"}:
                    raise HTTPException(
                        status_code=422,
                        detail="Use POST /knowledge/find for the $[find] command.",
                    )
            if not query.strip():
                return KnowledgeSearchResponse(
                    scope="global",
                    retrieval="lexical",
                    ambiguous=False,
                    clarification=None,
                    hits=[],
                    output_format=output_format,
                )
            result, error = await self.KnowledgeSearchService.guided_search(
                mode,
                query,
                area=area,
                limit=payload.limit,
                db=db,
                locale=active_locale(request),
            )
            if error:
                return api_error(error, correlation_id(request))
            assert result is not None
            ambiguous = False
            hits = result.hits
            if mode == "search:one":
                candidates = hits
                hits, ambiguous = select_single_hit(candidates)
                emit_test_trace(
                    "search.one.selection",
                    ambiguous=ambiguous,
                    hit_count=len(candidates),
                    references=[hit.reference for hit in candidates],
                    selected_reference=(
                        hits[0].reference if not ambiguous and hits else None
                    ),
                )
            response = KnowledgeSearchResponse(
                scope="global",
                retrieval=result.retrieval,
                ambiguous=ambiguous,
                clarification=result.clarification,
                partial_coverage=result.partial_coverage,
                hits=hits,
                output_format=output_format,
            )
            presentation, error = await self.KnowledgeFindService.present(
                query,
                hits,
                output_format=output_format,
                language=active_locale(request),
                partial_coverage=result.partial_coverage,
                db=db,
            )
            if error:
                return api_error(error, correlation_id(request))
            assert presentation is not None
            generated, documents = presentation
            response.content = generated.text if generated else None
            response.citations = list(generated.citations) if generated else []
            response.documents = [
                KnowledgeGetItemResponse(
                    reference=item.reference,
                    status=cast(Literal["ok", "not_found", "stale"], item.status),
                    path=item.path,
                    content=item.content,
                    start_line=item.start_line,
                    end_line=item.end_line,
                )
                for item in documents
            ]
            return response
        finally:
            _reset_request_trace(trace_token)

    @Post("/find")
    @guard.rate_limit(
        requests=settings.RATE_LIMIT_SEARCH_REQUESTS,
        window=settings.RATE_LIMIT_SEARCH_WINDOW,
    )
    @Shield.need(
        name="knowledge.documents.read",
        action="read",
        type="endpoint",
        description="Investiga en rondas acotadas y sintetiza toda la evidencia recuperada.",
    )
    async def find(
        self,
        request: Request,
        payload: KnowledgeFindRequest,
        db: AsyncSession = Depends(get_async_db),
    ):
        _ensure_find_command(payload.content)
        user_id, error = await self.UsersService.get_current_user_id(request, db=db)
        if error:
            return api_error(error, correlation_id(request))
        trace_token = _bind_request_trace(request, user_id)
        try:
            resolution = await self.KnowledgeCommandService.resolve(
                payload.content,
                locale=active_locale(request),
                db=db,
            )
            if resolution.command is None:
                return KnowledgeFindResponse(
                    retrieval="lexical",
                    clarification=resolution.message,
                    output_format=payload.output_format or "synthesis",
                )
            if resolution.command.mode != "find":
                raise HTTPException(
                    status_code=422,
                    detail="POST /knowledge/find only accepts the $[find] command.",
                )
            output_format = cast(
                KnowledgeOutputFormat,
                payload.output_format or resolution.command.output_format,
            )
            result, error = await self.KnowledgeFindService.find(
                resolution.command.query,
                area=payload.area or resolution.command.area,
                language=active_locale(request),
                db=db,
                output_format=output_format,
            )
            if error:
                return api_error(error, correlation_id(request))
            return KnowledgeFindResponse(
                retrieval=result.retrieval if result else "lexical",
                clarification=result.clarification if result else None,
                summary=result.synthesis.text if result and result.synthesis else None,
                citations=(
                    list(result.synthesis.citations)
                    if result and result.synthesis
                    else []
                ),
                partial_coverage=result.partial_coverage if result else False,
                output_format=output_format,
                content=result.synthesis.text if result and result.synthesis else None,
                documents=[
                    KnowledgeGetItemResponse(
                        reference=item.reference,
                        status=cast(Literal["ok", "not_found", "stale"], item.status),
                        path=item.path,
                        content=item.content,
                        start_line=item.start_line,
                        end_line=item.end_line,
                    )
                    for item in (result.documents if result else ())
                ],
            )
        finally:
            _reset_request_trace(trace_token)

    @Post("/get")
    @guard.rate_limit(
        requests=settings.RATE_LIMIT_SEARCH_REQUESTS,
        window=settings.RATE_LIMIT_SEARCH_WINDOW,
    )
    @Shield.need(
        name="knowledge.documents.read",
        action="read",
        type="endpoint",
        description="Lee documentos o bloques mediante referencias autorizadas de Knowledge.",
    )
    async def get_content(
        self,
        request: Request,
        payload: KnowledgeGetRequest,
        db: AsyncSession = Depends(get_async_db),
    ):
        user_id, error = await self.UsersService.get_current_user_id(request, db=db)
        if error:
            return api_error(error, correlation_id(request))
        trace_token = _bind_request_trace(request, user_id)
        try:
            result, error = await self.KnowledgeSearchService.get(
                [
                    SearchGetRequest(
                        reference=item.reference,
                        start_line=item.start_line,
                        end_line=item.end_line,
                    )
                    for item in payload.items
                ],
                db=db,
            )
            if error:
                return api_error(error, correlation_id(request))
            assert result is not None
            return KnowledgeGetResponse(
                items=[
                    KnowledgeGetItemResponse(
                        reference=item.reference,
                        status=cast(
                            Literal["ok", "not_found", "stale"], item.status
                        ),
                        path=item.path,
                        content=item.content,
                        start_line=item.start_line,
                        end_line=item.end_line,
                    )
                    for item in result
                ]
            )
        finally:
            _reset_request_trace(trace_token)

    @Get("/documents/{document_id}")
    @Shield.need(
        name="knowledge.documents.read",
        action="read",
        type="endpoint",
        description="Referencia de un documento global con su procedencia.",
    )
    async def get_document(
        self,
        request: Request,
        document_id: int,
        db: AsyncSession = Depends(get_async_db),
    ):
        _, error = await self.UsersService.get_current_user_id(request, db=db)
        if error:
            return api_error(error, correlation_id(request))
        result, error = await self.KnowledgeDocumentService.get_document(
            document_id, db=db
        )
        if error:
            return api_error(error, correlation_id(request))
        return result
