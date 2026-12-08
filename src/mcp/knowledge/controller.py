from typing import Annotated, Literal

from pydantic import Field

from core.database import SessionAsync
from core.lib.decorators import Services, Tool
from core.lib.register import MCP
from core.security.shield import Shield
from src.modules.knowledge.search.services import KnowledgeSearchService


@Shield.register(context="MCP")
@Services(KnowledgeSearchService)
class KnowledgeMCP(MCP):
    KnowledgeSearchService: KnowledgeSearchService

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
    ) -> dict:
        async with SessionAsync() as db:
            result, error = await self.KnowledgeSearchService.guided_search(
                mode=mode,
                query=query,
                area=area,
                limit=limit,
                db=db,
            )

        if error:
            return {"status": "error", "code": error.code, "message": error.message}
        if result is None:
            return {"status": "error", "code": "SEARCH_FAILED"}

        return {
            "status": "ok",
            "retrieval": result.retrieval,
            "partial_coverage": result.partial_coverage,
            "termination": result.termination,
            "clarification": result.clarification,
            "hits": [
                {
                    "reference": hit.reference,
                    "path": hit.path,
                    "excerpt": hit.excerpt,
                    "score": hit.score,
                    "commit": hit.commit,
                }
                for hit in result.hits
            ],
        }
