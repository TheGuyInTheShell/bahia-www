"""Controller API: Knowledge.

Catálogo de áreas, referencias del corpus global y su estado de índice. El
contenido canónico vive en el repositorio Git de Knowledge; aquí solo hay
referencias y procedencia.
"""

from fastapi import Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession

from core.config.settings import settings
from core.database import get_async_db
from core.lib.debug import bind_correlation, reset_correlation
from core.lib.decorators import Get, Post, Put
from core.lib.decorators.services import Services
from core.lib.register import Controller
from core.security.guards import guard
from core.security.shield import Shield

from src.api.utils.auth import active_locale, correlation_id, current_user_id
from src.api.utils.errors import api_error
from src.api.knowledge.types import (
    KnowledgeCommitRequest,
    KnowledgeCommitResponse,
    KnowledgeCommitTypesResponse,
    KnowledgeFindRequest,
    KnowledgeFindResponse,
    KnowledgeSearchRequest,
    KnowledgeSearchResponse,
)
from src.modules.knowledge.area.schemas import KnowledgeAreaWrite
from src.modules.knowledge.area.services import KnowledgeAreaService
from src.modules.knowledge.actor.schemas import KnowledgeActorWrite
from src.modules.knowledge.actor.services import KnowledgeActorService
from src.modules.knowledge.commit.services import KnowledgeCommitService
from src.modules.knowledge.command.services import KnowledgeCommandService
from src.modules.knowledge.command.parser import command_mode
from src.modules.documents.commit_index.reindex import CommitIndexReindexService
from src.modules.ai.operations.services import QueryOperationService
from src.api.operations.types import QueryOperationRequest, QueryOperationResponse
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


@Shield.register(context="Knowledge API")
@Services(
    UsersService,
    KnowledgeAreaService,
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
        user_id = await current_user_id(request, self.UsersService, db)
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
        user_id = await current_user_id(request, self.UsersService, db)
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
        await current_user_id(request, self.UsersService, db)
        result, error = await self.KnowledgeAreaService.list_areas(
            category=category, db=db
        )
        if error:
            return api_error(error, correlation_id(request))
        return result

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
        user_id = await current_user_id(request, self.UsersService, db)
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
        await current_user_id(request, self.UsersService, db)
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
        user_id = await current_user_id(request, self.UsersService, db)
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
        await current_user_id(request, self.UsersService, db)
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
        user_id = await current_user_id(request, self.UsersService, db)
        correlation = correlation_id(request)
        token = bind_correlation(correlation)
        try:
            if payload.action == "approve":
                result, error = await self.KnowledgeCommitService.approve(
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
            else:
                result, error = await self.KnowledgeCommitService.start(
                    payload.content,
                    user_id=user_id,
                    operation_id=payload.operation_id,
                    document_type=payload.type,
                    area=payload.area,
                    locale=active_locale(request),
                    db=db,
                    cache=getattr(request.app.state, "CACHE", None),
                )
            if error:
                return api_error(
                    error,
                    correlation,
                    details=getattr(error, "details", None),
                )
            return KnowledgeCommitResponse(
                operation_id=result.operation_id or payload.operation_id,
                status=result.status,
                content=result.content,
                normalized=result.normalized,
                model=result.model,
                type=result.document_type,
                category=result.category,
                area=result.area,
                needs=result.needs,
                type_confidence=result.type_confidence,
                area_confidence=result.area_confidence,
                type_choices=list(result.type_choices),
                area_choices=[
                    {
                        "category": choice.category,
                        "area": choice.area,
                        "description": choice.description,
                    }
                    for choice in result.area_choices
                ],
                message=result.message,
                path=result.path,
                commit=result.commit,
                reference=result.reference,
                document_index_status=result.document_index_status,
                commit_artifact_status=result.commit_artifact_status,
            )
        finally:
            reset_correlation(token)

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
        await current_user_id(request, self.UsersService, db)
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
        user_id = await current_user_id(request, self.UsersService, db)
        result, error = await self.QueryOperationService.execute(
            user_id=user_id,
            instruction=payload.instruction,
            workspace_id=None,
            operation_id=payload.operation_id,
            locale=active_locale(request),
            db=db,
        )
        if error:
            return api_error(error, correlation_id(request))
        return QueryOperationResponse(
            status=result.status,
            answer=result.answer,
            citations=list(result.citations),
            destinations=[
                {
                    "id": destination.id,
                    "scope": destination.scope,
                    "repo_ref": destination.repo_ref,
                    "workspace_id": destination.workspace_id,
                    "category": destination.category,
                    "area": destination.area,
                }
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
        await current_user_id(request, self.UsersService, db)
        if payload.content:
            _ensure_search_command(payload.content)
        mode = payload.mode
        query = payload.query
        area = payload.area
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
                )
            mode = resolution.command.mode
            query = resolution.command.query
            area = resolution.command.area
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
            )
        result, error = await self.KnowledgeSearchService.search(
            query, area=area, limit=payload.limit, db=db
        )
        if error:
            return api_error(error, correlation_id(request))
        ambiguous = False
        if mode == "search:one":
            result.hits, ambiguous = select_single_hit(result.hits)
        return KnowledgeSearchResponse(
            scope="global",
            retrieval=result.retrieval,
            ambiguous=ambiguous,
            hits=result.hits,
        )

    @Post("/find")
    @guard.rate_limit(
        requests=settings.RATE_LIMIT_SEARCH_REQUESTS,
        window=settings.RATE_LIMIT_SEARCH_WINDOW,
    )
    @Shield.need(
        name="knowledge.documents.read",
        action="read",
        type="endpoint",
        description="Busca y sintetiza los tres primeros resultados de Knowledge.",
    )
    async def find(
        self,
        request: Request,
        payload: KnowledgeFindRequest,
        db: AsyncSession = Depends(get_async_db),
    ):
        _ensure_find_command(payload.content)
        await current_user_id(request, self.UsersService, db)
        resolution = await self.KnowledgeCommandService.resolve(
            payload.content,
            locale=active_locale(request),
            db=db,
        )
        if resolution.command is None:
            return KnowledgeFindResponse(
                retrieval="lexical",
                clarification=resolution.message,
            )
        if resolution.command.mode != "find":
            raise HTTPException(
                status_code=422,
                detail="POST /knowledge/find only accepts the $[find] command.",
            )
        result, error = await self.KnowledgeFindService.find(
            resolution.command.query,
            area=payload.area or resolution.command.area,
            language=active_locale(request),
            db=db,
        )
        if error:
            return api_error(error, correlation_id(request))
        return KnowledgeFindResponse(
            retrieval="semantic" if result else "lexical",
            summary=result.synthesis.text if result else None,
            citations=list(result.synthesis.citations) if result else [],
        )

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
        await current_user_id(request, self.UsersService, db)
        result, error = await self.KnowledgeDocumentService.get_document(
            document_id, db=db
        )
        if error:
            return api_error(error, correlation_id(request))
        return result
