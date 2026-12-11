from typing import Annotated, Literal

from pydantic import Field
from fastmcp.server.dependencies import get_http_request

from core.database import SessionAsync
from core.lib.decorators import Services, Tool
from core.lib.register import MCP
from core.security.shield import Shield
from src.modules.knowledge.area.services import KnowledgeAreaService
from src.modules.documents.search.schemas import (
    KnowledgeGetItemInput,
    KnowledgeGetRequest,
)
from src.modules.knowledge.find.services import KnowledgeFindService
from src.modules.knowledge.search.services import KnowledgeSearchService
from src.modules.knowledge.area_access.services import RoleKnowledgeAreaService
from fastapi import HTTPException


@Shield.register(context="MCP")
@Services(
    KnowledgeSearchService,
    KnowledgeFindService,
    KnowledgeAreaService,
    RoleKnowledgeAreaService,
)
class KnowledgeMCP(MCP):
    KnowledgeSearchService: KnowledgeSearchService
    KnowledgeFindService: KnowledgeFindService
    KnowledgeAreaService: KnowledgeAreaService
    RoleKnowledgeAreaService: RoleKnowledgeAreaService

    async def _allowed_areas(self, db) -> set[tuple[str, str]]:
        role_id = getattr(get_http_request().state, "mcp_role_id", None)
        if role_id is None:
            raise HTTPException(status_code=401, detail="Authenticated role is missing.")
        areas, error = await self.RoleKnowledgeAreaService.list_allowed_area_keys(
            role_id, db=db
        )
        if error:
            raise HTTPException(status_code=500, detail=error.message)
        return areas or set()

    async def _access_version(self, db) -> str:
        version, error = await self.RoleKnowledgeAreaService.get_access_version(
            db=db
        )
        if error:
            raise HTTPException(status_code=500, detail=error.message)
        return version or ""

    @Tool(
        name="context",
        description="Get the current Knowledge area catalog and its context version.",
    )
    @Shield.need(
        name="knowledge.areas.read",
        action="read",
        type="mcp",
        description="Read the global Knowledge area catalog.",
    )
    async def context(self) -> dict:
        async with SessionAsync() as db:
            allowed_areas = await self._allowed_areas(db)
            result, error = await self.KnowledgeAreaService.get_context(
                allowed_areas=allowed_areas,
                access_version=await self._access_version(db),
                db=db,
            )
        if error:
            return {"status": "error", "code": error.code, "message": error.message}
        assert result is not None
        return {
            "status": "ok",
            "version": result.version,
            "areas": [area.model_dump(mode="json") for area in result.areas],
        }

    @Tool(
        name="search",
        description="Search global Knowledge and return authorized source references.",
    )
    @Shield.need(
        name="knowledge.documents.read",
        action="read",
        type="mcp",
        description="Search the global Knowledge corpus.",
    )
    async def search(
        self,
        query: Annotated[str, Field(min_length=1, max_length=4000)],
        area: Annotated[
            str | None,
            Field(min_length=1, max_length=80, pattern=r"^[a-zA-Z0-9_-]+$"),
        ] = None,
        limit: Annotated[int, Field(ge=1, le=50)] = 10,
        mode: Literal["search", "search:one"] = "search",
        output_format: Literal[
            "references", "raw", "summary", "synthesis", "mixed"
        ] = "references",
    ) -> dict:
        async with SessionAsync() as db:
            allowed_areas = await self._allowed_areas(db)
            result, error = await self.KnowledgeSearchService.guided_search(
                mode=mode,
                query=query,
                area=area,
                limit=limit,
                db=db,
                allowed_areas=allowed_areas,
            )
            if result is not None and error is None:
                if mode == "search:one":
                    from src.modules.knowledge.search.services import select_single_hit

                    hits, ambiguous = select_single_hit(result.hits)
                else:
                    hits, ambiguous = result.hits, False
                presentation, presentation_error = (
                    await self.KnowledgeFindService.present(
                        query,
                        hits,
                        output_format=output_format,
                        db=db,
                        allowed_areas=allowed_areas,
                    )
                )
            else:
                presentation = None
                presentation_error = None

        if error:
            return {"status": "error", "code": error.code, "message": error.message}
        if result is None:
            return {"status": "error", "code": "SEARCH_FAILED"}
        if presentation_error:
            return {
                "status": "error",
                "code": presentation_error.code,
                "message": presentation_error.message,
            }
        assert presentation is not None
        generated, documents = presentation
        return {
            "status": "ok",
            "retrieval": result.retrieval,
            "partial_coverage": result.partial_coverage,
            "termination": result.termination,
            "clarification": result.clarification,
            "ambiguous": ambiguous,
            "output_format": output_format,
            "content": generated.text if generated else None,
            "citations": list(generated.citations) if generated else [],
            "documents": [
                {
                    "reference": item.reference,
                    "status": item.status,
                    "path": item.path,
                    "content": item.content,
                }
                for item in documents
            ],
            "hits": [
                {
                    "reference": hit.reference,
                    "path": hit.path,
                    "excerpt": hit.excerpt,
                    "score": hit.score,
                    "commit": hit.commit,
                }
                for hit in hits
            ],
        }

    @Tool(
        name="find",
        description="Research global Knowledge and return sources in the requested format.",
    )
    @Shield.need(
        name="knowledge.documents.read",
        action="read",
        type="mcp",
        description="Research the global Knowledge corpus.",
    )
    async def find(
        self,
        query: Annotated[str, Field(min_length=1, max_length=4000)],
        area: Annotated[
            str | None,
            Field(min_length=1, max_length=80, pattern=r"^[a-zA-Z0-9_-]+$"),
        ] = None,
        output_format: Literal[
            "references", "raw", "summary", "synthesis", "mixed"
        ] = "synthesis",
    ) -> dict:
        async with SessionAsync() as db:
            allowed_areas = await self._allowed_areas(db)
            result, error = await self.KnowledgeFindService.find(
                query,
                area=area,
                db=db,
                output_format=output_format,
                allowed_areas=allowed_areas,
            )
        if error:
            return {"status": "error", "code": error.code, "message": error.message}
        if result is None:
            return {"status": "ok", "output_format": output_format, "sources": []}
        return {
            "status": "ok",
            "retrieval": result.retrieval,
            "partial_coverage": result.partial_coverage,
            "clarification": result.clarification,
            "output_format": result.output_format,
            "content": result.synthesis.text if result.synthesis else None,
            "citations": list(result.synthesis.citations) if result.synthesis else [],
            "documents": [
                {
                    "reference": item.reference,
                    "status": item.status,
                    "path": item.path,
                    "content": item.content,
                }
                for item in result.documents
            ],
            "sources": [
                {
                    "reference": hit.reference,
                    "path": hit.path,
                    "excerpt": hit.excerpt,
                    "score": hit.score,
                }
                for hit in result.sources
            ],
        }

    @Tool(
        name="get",
        description="Read authorized Knowledge documents or line blocks by search reference.",
    )
    @Shield.need(
        name="knowledge.documents.read",
        action="read",
        type="mcp",
        description="Read documents from the global Knowledge corpus.",
    )
    async def get(
        self,
        items: Annotated[list[KnowledgeGetItemInput], Field(min_length=1, max_length=50)],
    ) -> dict:
        async with SessionAsync() as db:
            allowed_areas = await self._allowed_areas(db)
            result, error = await self.KnowledgeSearchService.get(
                [
                    KnowledgeGetRequest(
                        reference=item.reference,
                        start_line=item.start_line,
                        end_line=item.end_line,
                    )
                    for item in items
                ],
                db=db,
                allowed_areas=allowed_areas,
            )
        if error:
            return {"status": "error", "code": error.code, "message": error.message}
        assert result is not None
        return {
            "status": "ok",
            "items": [
                {
                    "reference": item.reference,
                    "status": item.status,
                    "path": item.path,
                    "content": item.content,
                    "start_line": item.start_line,
                    "end_line": item.end_line,
                }
                for item in result
            ],
        }
