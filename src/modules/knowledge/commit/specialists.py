"""Especialistas de perspectiva para una promoción multi-documento.

Cada especialista redacta un documento OKF desde una perspectiva del aporte y
propone un destino dentro del catálogo que el backend ya autorizó. El
coordinador los ejecuta en cadena: cada paso recibe la evidencia autorizada y
las salidas validadas anteriores, valida su documento, concede **una sola**
ronda de rectificación si falla y conserva un checkpoint por paso. No escribe
en Git: la operación queda preparada o en espera de aclaración.

Los enlaces entre documentos son Markdown descriptivo que apunta a la ruta
canónica del destino. No se sincronizan con ``knowledge_relations``.
"""

import re
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

from core.lib.debug import emit_test_trace
from core.lib.decorators.exceptions import BaseError

from ...ai.normalizer.services import CommitNormalizerService
from ...ai.providers.contracts import KnowledgeEvidence
from ...documents.areas import slugify_title
from ...documents.constants import CATEGORY_TYPES, PROMOTABLE_CATEGORIES
from ...documents.git.services import GitService
from ...documents.proposal.validation import ValidationService
from ...documents.search.services import read_frontmatter
from .constants import (
    ARTIFACT_TYPE,
    COMMIT_NEEDS_CLARIFICATION,
    COMMIT_NEEDS_DOCUMENT,
    COMMIT_READY,
    COMMIT_STAGE_PREPARED,
    PROMOTABLE_TYPES,
    RECTIFICATION_APPLIED,
    RECTIFICATION_FAILED,
    RECTIFICATION_NONE,
    SPECIALIST_DONE,
)
from .exceptions import SpecialistFailedError
from .schemas import (
    AreaChoice,
    CommitCheckpoint,
    CommitClarification,
    CommitOperationSnapshot,
    PreparedCommitDocument,
    PreparedDocumentLink,
)

#: Especialista por defecto: una perspectiva redactada con el modelo de commit.
DEFAULT_SPECIALIST = "perspective"

CheckpointCallback = Callable[[CommitCheckpoint], Awaitable[None]]

_LINK_TARGET = re.compile(
    r"^(definitions|workflows|reports|decisions|artifacts)/"
    r"[a-z0-9]+(?:-[a-z0-9]+)*/[a-z0-9]+(?:-[a-z0-9]+)*\.md$"
)


@dataclass(frozen=True)
class SpecialistInput:
    """Lo que ve un especialista: aporte, perspectiva y catálogo autorizado."""

    content: str
    perspective: str
    destinations: tuple[AreaChoice, ...]
    types: tuple[str, ...]
    locale: str = ""
    previous: str = ""
    issues: tuple[str, ...] = ()
    #: Contexto resuelto una sola vez antes del fan-out (por ejemplo, el
    #: proveedor de perspectivas). Evita compartir la sesión de BD entre
    #: especialistas concurrentes.
    settings: object | None = None
    db: object | None = None
    cache: object | None = None
    #: Evidencia autorizada recuperada para esta perspectiva.
    evidence: tuple[KnowledgeEvidence, ...] = ()
    #: Salidas ya validadas de los pasos anteriores de la cadena.
    prior: tuple[KnowledgeEvidence, ...] = ()


@dataclass(frozen=True)
class SpecialistDraft:
    """Documento OKF propuesto por un especialista, con su destino y enlaces."""

    content: str
    document_type: str = ""
    category: str = ""
    area: str = ""
    title: str = ""
    links: tuple[PreparedDocumentLink, ...] = ()
    model: str = ""


class Specialist(Protocol):
    """Redacta una perspectiva; nunca concede destinos ni permisos."""

    name: str

    async def draft(self, input: SpecialistInput) -> SpecialistDraft: ...


class EvidenceProvider(Protocol):
    """Recupera documentos ya autorizados para fundamentar un borrador."""

    async def gather(
        self,
        *,
        perspective: str,
        content: str,
        destinations: Sequence[AreaChoice],
        git: GitService,
        db=None,
        limit: int | None = None,
    ) -> Sequence[KnowledgeEvidence]: ...


@dataclass(frozen=True)
class SpecialistTask:
    """Perspectiva solicitada y especialista que debe redactarla."""

    perspective: str
    specialist: str = DEFAULT_SPECIALIST
    content: str = ""


@dataclass
class _Resolved:
    """Borrador resuelto y el resultado de su validación."""

    task: SpecialistTask
    document_id: str
    draft: SpecialistDraft
    document_type: str
    category: str
    area: str
    title: str
    description: str
    path: str
    issues: tuple[str, ...]
    rectification_status: str
    rectification_attempts: int


def _category_for_type(document_type: str) -> str:
    for category, candidate_type in CATEGORY_TYPES.items():
        if candidate_type == document_type:
            return category
    return ""


def _is_media_manifest(content: str) -> bool:
    return bool(str(read_frontmatter(content).get("resource", "")).strip())


def _clarification_message(locale: str) -> str:
    if (locale or "").lower().startswith("es"):
        return (
            "Algunos documentos preparados necesitan aclaración antes de "
            "guardarse."
        )
    return (
        "Some prepared documents need clarification before they can be saved."
    )


def _document_message(locale: str, issues: Sequence[str]) -> str:
    if (locale or "").lower().startswith("es"):
        return "El documento preparado necesita aclaración: " + ", ".join(issues)
    return "The prepared document needs clarification: " + ", ".join(issues)


def _links_heading(locale: str) -> str:
    if (locale or "").lower().startswith("es"):
        return "## Documentos relacionados"
    return "## Related documents"


class CommitSpecialistCoordinator:
    """Encadena especialistas, rectifica una vez y prepara el snapshot.

    La cadena es secuencial: cada paso recibe la evidencia autorizada y las
    salidas ya validadas de los pasos anteriores. Cada documento completado se
    entrega al callback de checkpoint para que una preparación fallida pueda
    reanudarse sin repetir trabajo.
    """

    def __init__(
        self,
        specialists: Mapping[str, Specialist] | None = None,
        evidence: EvidenceProvider | None = None,
    ) -> None:
        self._specialists = dict(specialists or {})
        self._evidence = evidence

    async def prepare(
        self,
        *,
        source: str,
        tasks: Sequence[SpecialistTask],
        destinations: Sequence[AreaChoice],
        git: GitService,
        types: Sequence[str] = PROMOTABLE_TYPES,
        locale: str = "",
        db=None,
        cache=None,
        checkpoints: Sequence[CommitCheckpoint] = (),
        on_checkpoint: CheckpointCallback | None = None,
    ) -> CommitOperationSnapshot:
        """Redacta y valida el conjunto completo sin escribir en Git."""
        catalog = tuple(destinations)
        allowed_types = tuple(types)
        validator = ValidationService(git)
        # La configuración se resuelve una vez, antes de la cadena.
        contexts = await self._contexts(tasks, db=db, cache=cache)
        stored = {checkpoint.perspective: checkpoint for checkpoint in checkpoints}
        resolved: list[_Resolved] = []

        for index, task in enumerate(tasks):
            document_id = f"{slugify_title(task.perspective)}-{index + 1}"
            checkpoint = stored.get(task.perspective)
            if checkpoint is not None:
                resolved.append(
                    self._from_checkpoint(
                        checkpoint,
                        validator=validator,
                        destinations=catalog,
                        types=allowed_types,
                    )
                )
                emit_test_trace(
                    "commit.specialist.checkpoint",
                    document_id=checkpoint.document_id,
                    perspective=checkpoint.perspective,
                    rectification_status=checkpoint.rectification_status,
                    reused=True,
                )
                continue

            evidence = await self._gather_evidence(
                task,
                content=task.content or source,
                destinations=catalog,
                git=git,
                db=db,
            )
            prior = tuple(
                self._prior_evidence(document)
                for document in resolved
                if not document.issues and document.category and document.area
            )
            emit_test_trace(
                "commit.specialist.round",
                document_id=document_id,
                perspective=task.perspective,
                specialist=task.specialist,
                phase="draft",
                evidence_references=[item.reference for item in evidence],
                prior_perspectives=[item.perspective for item in prior],
                issues=[],
            )
            draft = await self._draft(
                task,
                source=source,
                destinations=catalog,
                types=allowed_types,
                locale=locale,
                db=db,
                cache=cache,
                context=contexts.get(task.specialist),
                evidence=evidence,
                prior=prior,
            )
            document = self._resolve(
                task,
                draft,
                document_id=document_id,
                validator=validator,
                destinations=catalog,
                types=allowed_types,
            )
            if document.issues:
                emit_test_trace(
                    "commit.specialist.round",
                    document_id=document_id,
                    perspective=task.perspective,
                    specialist=task.specialist,
                    phase="rectification",
                    evidence_references=[item.reference for item in evidence],
                    prior_perspectives=[item.perspective for item in prior],
                    issues=list(document.issues),
                )
                revised = await self._draft(
                    task,
                    source=source,
                    destinations=catalog,
                    types=allowed_types,
                    locale=locale,
                    db=db,
                    cache=cache,
                    context=contexts.get(task.specialist),
                    evidence=evidence,
                    prior=prior,
                    previous=draft.content,
                    issues=document.issues,
                )
                document = self._resolve(
                    task,
                    revised,
                    document_id=document.document_id,
                    validator=validator,
                    destinations=catalog,
                    types=allowed_types,
                    rectification_attempts=1,
                )
            emit_test_trace(
                "commit.specialist.result",
                document_id=document.document_id,
                perspective=task.perspective,
                specialist=task.specialist,
                document_type=document.document_type,
                category=document.category,
                area=document.area,
                title=document.title,
                issues=list(document.issues),
                rectification_status=document.rectification_status,
                rectification_attempts=document.rectification_attempts,
            )
            resolved.append(document)
            if on_checkpoint is not None:
                await on_checkpoint(self._checkpoint(document))
            emit_test_trace(
                "commit.specialist.checkpoint",
                document_id=document.document_id,
                perspective=task.perspective,
                rectification_status=document.rectification_status,
                reused=False,
            )

        self._assign_paths(resolved, git)
        documents = self._documents(resolved, locale=locale)
        clarification = (
            self._clarification(resolved, catalog, allowed_types, locale)
            if any(document.issues for document in resolved)
            else None
        )
        return CommitOperationSnapshot(
            stage=COMMIT_STAGE_PREPARED,
            documents=documents,
            checkpoints=tuple(
                self._checkpoint(document) for document in resolved
            ),
            clarification=clarification,
        )

    def revalidate(
        self,
        documents: Sequence[PreparedCommitDocument],
        *,
        destinations: Sequence[AreaChoice],
        git: GitService,
        types: Sequence[str] = PROMOTABLE_TYPES,
        locale: str = "",
    ) -> CommitOperationSnapshot:
        """Revalida el conjunto persistido sin volver a redactarlo.

        Se usa al aplicar una aclaración humana: conserva los identificadores
        de documento y recalcula destinos, validación, enlaces y aclaración
        pendiente contra el catálogo actual de Knowledge.
        """
        catalog = tuple(destinations)
        allowed_types = tuple(types)
        validator = ValidationService(git)
        resolved = [
            self._resolve(
                SpecialistTask(
                    perspective=document.perspective or document.document_id,
                    specialist=document.specialist or DEFAULT_SPECIALIST,
                ),
                SpecialistDraft(
                    content=document.content,
                    document_type=document.document_type,
                    category=document.category,
                    area=document.area,
                    title=document.title,
                    links=document.links,
                ),
                document_id=document.document_id,
                validator=validator,
                destinations=catalog,
                types=allowed_types,
                rectification_attempts=document.rectification_attempts,
            )
            for document in documents
        ]
        self._assign_paths(resolved, git)
        return CommitOperationSnapshot(
            documents=self._documents(resolved, locale=locale),
            clarification=(
                self._clarification(resolved, catalog, allowed_types, locale)
                if any(document.issues for document in resolved)
                else None
            ),
        )

    async def _contexts(
        self,
        tasks: Sequence[SpecialistTask],
        *,
        db,
        cache,
    ) -> dict[str, object]:
        """Resuelve el contexto de cada especialista una vez, antes de la cadena."""
        contexts: dict[str, object] = {}
        for name in dict.fromkeys(task.specialist for task in tasks):
            resolver = getattr(self._specialist(name), "context", None)
            if resolver is None:
                continue
            contexts[name] = await resolver(db=db, cache=cache)
        return contexts

    async def _draft(
        self,
        task: SpecialistTask,
        *,
        source: str,
        destinations: Sequence[AreaChoice],
        types: Sequence[str],
        locale: str,
        db,
        cache,
        context: object | None = None,
        evidence: Sequence[KnowledgeEvidence] = (),
        prior: Sequence[KnowledgeEvidence] = (),
        previous: str = "",
        issues: Sequence[str] = (),
    ) -> SpecialistDraft:
        """Ejecuta un paso de la cadena y valida la forma del borrador."""
        try:
            result = await self._specialist(task.specialist).draft(
                SpecialistInput(
                    content=task.content or source,
                    perspective=task.perspective,
                    destinations=tuple(destinations),
                    types=tuple(types),
                    locale=locale,
                    previous=previous,
                    issues=tuple(issues),
                    settings=context,
                    db=db,
                    cache=cache,
                    evidence=tuple(evidence),
                    prior=tuple(prior),
                )
            )
        except BaseError:
            raise
        except Exception as error:  # noqa: BLE001 — se informa como fallo del paso
            raise SpecialistFailedError(
                f"The specialist for {task.perspective!r} failed: {error}"
            ) from error
        if not isinstance(result, SpecialistDraft):
            raise SpecialistFailedError(
                f"The specialist for {task.perspective!r} returned an "
                "invalid draft."
            )
        return result

    async def _gather_evidence(
        self,
        task: SpecialistTask,
        *,
        content: str,
        destinations: Sequence[AreaChoice],
        git: GitService,
        db,
    ) -> tuple[KnowledgeEvidence, ...]:
        """Evidencia autorizada para este paso; su ausencia no bloquea."""
        if self._evidence is None:
            return ()
        return tuple(
            await self._evidence.gather(
                perspective=task.perspective,
                content=content,
                destinations=tuple(destinations),
                git=git,
                db=db,
            )
        )

    @staticmethod
    def _prior_evidence(document: _Resolved) -> KnowledgeEvidence:
        """Salida validada que el siguiente paso de la cadena puede leer."""
        reference = ""
        if document.category and document.area:
            reference = (
                f"{document.category}/{document.area}/"
                f"{slugify_title(document.title)}.md"
            )
        return KnowledgeEvidence(
            reference=reference,
            path=reference,
            title=document.title,
            content=document.draft.content,
            perspective=document.task.perspective,
        )

    @staticmethod
    def _checkpoint(document: _Resolved) -> CommitCheckpoint:
        """Forma persistible de un paso completado."""
        return CommitCheckpoint(
            document_id=document.document_id,
            perspective=document.task.perspective,
            specialist=document.task.specialist,
            content=document.draft.content,
            document_type=document.document_type,
            category=document.category,
            area=document.area,
            title=document.title,
            links=document.draft.links,
            rectification_status=document.rectification_status,
            rectification_attempts=document.rectification_attempts,
        )

    def _from_checkpoint(
        self,
        checkpoint: CommitCheckpoint,
        *,
        validator: ValidationService,
        destinations: Sequence[AreaChoice],
        types: Sequence[str],
    ) -> _Resolved:
        """Reconstruye un paso ya completado sin volver a redactarlo."""
        return self._resolve(
            SpecialistTask(
                perspective=checkpoint.perspective,
                specialist=checkpoint.specialist or DEFAULT_SPECIALIST,
            ),
            SpecialistDraft(
                content=checkpoint.content,
                document_type=checkpoint.document_type,
                category=checkpoint.category,
                area=checkpoint.area,
                title=checkpoint.title,
                links=checkpoint.links,
            ),
            document_id=checkpoint.document_id,
            validator=validator,
            destinations=destinations,
            types=types,
            rectification_attempts=checkpoint.rectification_attempts,
        )

    def _specialist(self, name: str) -> Specialist:
        specialist = self._specialists.get(name) or self._specialists.get(
            DEFAULT_SPECIALIST
        )
        if specialist is None:
            raise SpecialistFailedError(
                f"No specialist is registered for {name!r}."
            )
        return specialist

    def _resolve(
        self,
        task: SpecialistTask,
        draft: SpecialistDraft,
        *,
        document_id: str,
        validator: ValidationService,
        destinations: Sequence[AreaChoice],
        types: Sequence[str],
        rectification_attempts: int = 0,
    ) -> _Resolved:
        fields = read_frontmatter(draft.content)
        document_type = (
            draft.document_type.strip() or fields.get("type", "").strip()
        )
        category = _category_for_type(document_type)
        area = draft.area.strip()
        title = draft.title.strip() or fields.get("title", "").strip()
        description = fields.get("description", "").strip()

        reasons = [
            issue.reason for issue in validator.validate_okf_detailed(draft.content)
        ]
        if document_type not in types:
            reasons.append("commit_type_not_promotable")
        if not category or category not in PROMOTABLE_CATEGORIES:
            reasons.append("commit_category_not_promotable")
        if draft.category.strip() and draft.category.strip() != category:
            reasons.append("commit_category_mismatch")
        if fields.get("type", "").strip() != document_type:
            reasons.append("commit_type_mismatch")
        allowed_areas = {
            choice.area for choice in destinations if choice.category == category
        }
        if not area or area not in allowed_areas:
            reasons.append("commit_area_not_authorized")
        if document_type == ARTIFACT_TYPE and not _is_media_manifest(draft.content):
            reasons.append("commit_artifact_reserved")

        if rectification_attempts:
            rectification_status = (
                RECTIFICATION_FAILED if reasons else RECTIFICATION_APPLIED
            )
        else:
            rectification_status = RECTIFICATION_NONE

        return _Resolved(
            task=task,
            document_id=document_id,
            draft=draft,
            document_type=document_type,
            category=category,
            area=area,
            title=title,
            description=description,
            path="",
            issues=tuple(dict.fromkeys(reasons)),
            rectification_status=rectification_status,
            rectification_attempts=rectification_attempts,
        )

    @staticmethod
    def _assign_paths(resolved: Sequence[_Resolved], git: GitService) -> None:
        """Ruta canónica única dentro del conjunto y del corpus existente."""
        used: set[str] = set()
        for document in resolved:
            if not document.category or not document.area:
                continue
            base = (
                f"{document.category}/{document.area}/"
                f"{slugify_title(document.title)}"
            )
            candidate = f"{base}.md"
            index = 2
            while candidate in used or git.exists(candidate):
                candidate = f"{base}-{index}.md"
                index += 1
            used.add(candidate)
            document.path = candidate

    def _links(
        self, resolved: Sequence[_Resolved], current: _Resolved
    ) -> tuple[PreparedDocumentLink, ...]:
        """Enlaces descriptivos hacia los demás destinos válidos del conjunto."""
        links: list[PreparedDocumentLink] = []
        seen: set[str] = set()

        for document in resolved:
            if document is current or document.issues or not document.path:
                continue
            seen.add(document.path)
            links.append(
                PreparedDocumentLink(
                    path=document.path,
                    title=document.title or document.path,
                    description=document.description,
                )
            )

        for proposed in current.draft.links:
            path = proposed.path.strip()
            if (
                not path
                or path == current.path
                or path in seen
                or not _LINK_TARGET.fullmatch(path)
            ):
                continue
            seen.add(path)
            links.append(
                PreparedDocumentLink(
                    path=path,
                    title=proposed.title or path,
                    description=proposed.description,
                )
            )
        return tuple(links)

    def _documents(
        self, resolved: Sequence[_Resolved], *, locale: str
    ) -> tuple[PreparedCommitDocument, ...]:
        documents: list[PreparedCommitDocument] = []
        for document in resolved:
            links = self._links(resolved, document)
            content = self._with_links(document.draft.content, links, locale)
            documents.append(
                PreparedCommitDocument(
                    document_id=document.document_id,
                    content=content,
                    document_type=document.document_type,
                    category=document.category,
                    area=document.area,
                    title=document.title,
                    path=document.path,
                    perspective=document.task.perspective,
                    status=(
                        COMMIT_READY
                        if not document.issues
                        else COMMIT_NEEDS_CLARIFICATION
                    ),
                    links=links,
                    specialist=document.task.specialist,
                    specialist_status=SPECIALIST_DONE,
                    rectification_status=document.rectification_status,
                    rectification_attempts=document.rectification_attempts,
                    message=(
                        ""
                        if not document.issues
                        else _document_message(locale, document.issues)
                    ),
                )
            )
        return tuple(documents)

    @staticmethod
    def _with_links(
        content: str,
        links: Sequence[PreparedDocumentLink],
        locale: str,
    ) -> str:
        """Añade una sección Markdown descriptiva solo con enlaces ausentes."""
        missing = [link for link in links if link.path not in content]
        if not missing:
            return content
        lines = [_links_heading(locale), ""]
        for link in missing:
            line = f"- [{link.title}]({link.path})"
            if link.description:
                line += f": {link.description}"
            lines.append(line)
        return content.rstrip() + "\n\n" + "\n".join(lines) + "\n"

    @staticmethod
    def _clarification(
        resolved: Sequence[_Resolved],
        destinations: Sequence[AreaChoice],
        types: Sequence[str],
        locale: str,
    ) -> CommitClarification:
        document_ids = tuple(
            document.document_id for document in resolved if document.issues
        )
        return CommitClarification(
            needs=COMMIT_NEEDS_DOCUMENT,
            message=_clarification_message(locale),
            document_ids=document_ids,
            type_choices=tuple(types),
            area_choices=tuple(destinations),
        )


class CommitNormalizerSpecialist:
    """Adaptador fino sobre el normalizador ya configurado.

    No abre un proveedor nuevo ni añade claves o modelos: reutiliza el mismo
    modelo, URL base y credenciales que el commit normaliza, con un prompt de
    perspectiva en inglés.
    """

    name = DEFAULT_SPECIALIST

    def __init__(self, normalizer: CommitNormalizerService) -> None:
        self._normalizer = normalizer

    async def context(self, *, db=None, cache=None):
        """Resuelve el proveedor una vez, antes de encadenar los pasos."""
        provider, error = await self._normalizer.perspective_provider(
            db=db, cache=cache
        )
        if error:
            raise error
        return provider

    async def draft(self, input: SpecialistInput) -> SpecialistDraft:
        draft, error = await self._normalizer.draft_perspective(
            input.content,
            perspective=input.perspective,
            destinations=input.destinations,
            allowed_types=input.types,
            previous=input.previous,
            issues=input.issues,
            locale=input.locale,
            evidence=input.evidence,
            prior=input.prior,
            provider=input.settings,
            db=input.db,
            cache=input.cache,
        )
        if error:
            raise error
        fields = read_frontmatter(draft.content)
        return SpecialistDraft(
            content=draft.content,
            document_type=draft.document_type or fields.get("type", ""),
            category=draft.category,
            area=draft.area,
            title=draft.title or fields.get("title", ""),
            model=draft.model,
        )
