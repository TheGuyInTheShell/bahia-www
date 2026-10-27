"""Prepara el entorno E2E aislado de la app bahía.

Las pruebas de navegador no comparten estado con el entorno de desarrollo:
el entorno E2E tiene su propia base unificada, su propio corpus Git y sus
propios datos sembrados de forma determinista. Este script hace tres cosas:

1. aplica la cadena unificada de Alembic sobre la base aislada;
2. siembra identidad (roles, usuarios, permisos) y Workspaces (workspaces,
   membresías, Actors, sesiones, comandos y documentos);
3. construye el corpus Git con varias revisiones por documento.

Se ejecuta antes de que arranque el servidor de la suite:

    uv run python src/tests/e2e/setup_e2e.py

Las variables de entorno llegan desde ``.env.e2e``, que se carga aquí antes
de importar nada del proyecto: los ajustes de las bases se resuelven al
importar el motor, no después.
"""

import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

from dotenv import load_dotenv

BACKEND_ROOT = Path(__file__).resolve().parents[3]
E2E_ENV_FILE = BACKEND_ROOT / ".env.e2e"

load_dotenv(E2E_ENV_FILE, override=True)

if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

import bcrypt  # noqa: E402

from core.config.settings import BASE_DIR, settings  # noqa: E402
from core.database import SessionAsync  # noqa: E402
from src.modules.documents.git.schemas import CommitContext  # noqa: E402
from src.modules.documents.git.services import GitService  # noqa: E402
from src.modules.permissions.models import Permission  # noqa: E402
from src.modules.role_permissions.models import RolePermission  # noqa: E402
from src.modules.roles.models import Role  # noqa: E402
from src.modules.users.models import User  # noqa: E402
from src.modules.workspaces.actor.models import ActorProfile  # noqa: E402
from src.modules.workspaces.command.models import CommandLog  # noqa: E402
from src.modules.workspaces.document.models import DocumentRef  # noqa: E402
from src.modules.workspaces.membership.models import WorkspaceMembership  # noqa: E402
from src.modules.workspaces.session.models import ChatSession  # noqa: E402
from src.modules.workspaces.workspace.models import Workspace  # noqa: E402

# ── Datos sembrados ───────────────────────────────────────────────────────────

OWNER_USERNAME = os.environ["TEST_OWNER_USER"]
OWNER_PASSWORD = os.environ["TEST_OWNER_PASS"]
READER_USERNAME = os.environ["TEST_READER_USER"]
READER_PASSWORD = os.environ["TEST_READER_PASS"]

#: Permiso que abre la app bahía.
BAHIA_PERMISSION = "bahia.read"

#: Workspaces sembrados: uno activo y otro archivado.
ACTIVE_SLUG = "e2e-taller"
ARCHIVED_SLUG = "e2e-archivio"

ACTIVE_TITLE = "Taller de pruebas"
ARCHIVED_TITLE = "Archivo histórico"

OWNER_ACTOR = "Arquitecto de pruebas"
READER_ACTOR = "Lector de pruebas"
ARCHIVE_ACTOR = "Archivista de pruebas"

#: Documentos del corpus del workspace activo.
WORKSPACE_DOCS = (
    ("reports/shared/plan.md", "Plan de trabajo", 3),
    ("decisions/shared/arquitectura.md", "Decisión de arquitectura", 2),
)

#: Documentos del corpus global de Knowledge.
KNOWLEDGE_DOCS = (("reports/shared/knowledge.md", "Conocimiento global", 2),)


def _remove_tree(root: Path) -> None:
    """Borra un árbol reintentando con permisos de escritura.

    Git deja sus objetos en solo lectura: en Windows, borrarlos sin permiso
    de escritura falla.
    """

    def _make_writable(func, target, _exc):
        os.chmod(target, stat.S_IWRITE | stat.S_IREAD | stat.S_IEXEC)
        func(target)

    if not root.exists():
        return
    if sys.version_info >= (3, 12):
        shutil.rmtree(root, onexc=_make_writable)
    else:  # pragma: no cover — Python < 3.12
        shutil.rmtree(root, onerror=_make_writable)


def _reset_environment() -> None:
    """Borra las bases y el corpus del entorno E2E."""
    root = BASE_DIR / "data" / "e2e"
    _remove_tree(root)
    root.mkdir(parents=True, exist_ok=True)


def _run_migrations() -> None:
    """Aplica la cadena unificada de Alembic sobre la base aislada."""
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=str(BACKEND_ROOT),
        env=os.environ.copy(),
        check=True,
    )


def _hash(password: str) -> str:
    """Hash de la contraseña, con el mismo esquema que usa el login."""
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


async def _seed_identity() -> dict[str, int]:
    """Roles, usuarios y el permiso de bahía.

    El rol ``owner`` recibe ``bahia.read``; el rol ``reader`` se queda sin
    él y solo conserva el acceso al selector de apps. Ese par es lo que
    sostiene la prueba de RBAC en el navegador.
    """
    async with SessionAsync() as db:
        owner_role = Role(
            name="owner",
            description="Owner with full access",
            level=1,
            disabled=False,
        )
        reader_role = Role(
            name="reader",
            description="Read only role without the bahía permission",
            level=5,
            disabled=False,
        )
        db.add_all([owner_role, reader_role])
        await db.commit()
        await db.refresh(owner_role)
        await db.refresh(reader_role)

        owner = User(
            username=OWNER_USERNAME,
            role_ref=owner_role.id,
            password=_hash(OWNER_PASSWORD),
            email="e2e-owner@example.com",
            full_name="Owner de pruebas",
            otp_enabled=False,
            must_change_password=False,
        )
        reader = User(
            username=READER_USERNAME,
            role_ref=reader_role.id,
            password=_hash(READER_PASSWORD),
            email="e2e-reader@example.com",
            full_name="Lector de pruebas",
            otp_enabled=False,
            must_change_password=False,
        )
        db.add_all([owner, reader])
        await db.commit()
        await db.refresh(owner)
        await db.refresh(reader)

        # El permiso de la app bahía, en los dos contextos que la abren:
        # las vistas (template) y la API de solo lectura (endpoint).
        for context, type_str in (("Bahia WEB", "template"), ("Bahia API", "endpoint")):
            permission = Permission(
                name=BAHIA_PERMISSION,
                context=context,
                action="read",
                description="App bahía: workspaces, comandos, usuarios y corpus.",
                type=type_str,
            )
            db.add(permission)
            await db.commit()
            await db.refresh(permission)
            db.add(
                RolePermission(
                    role_id=owner_role.id,
                    permission_id=permission.id,
                )
            )

        # El rol ``reader`` entra en la aplicación (selector de apps) pero no
        # en la app bahía: sin este permiso, su única ruta sería un bucle
        # de redirección entre /home y /sign/in.
        home_permission = Permission(
            name="home",
            context="WEB",
            action="read",
            description="Selector de apps de la aplicación",
            type="template",
        )
        db.add(home_permission)
        await db.commit()
        await db.refresh(home_permission)
        db.add(
            RolePermission(
                role_id=reader_role.id,
                permission_id=home_permission.id,
            )
        )

        await db.commit()

        return {
            "owner_user_id": owner.id,
            "reader_user_id": reader.id,
            "owner_role_id": owner_role.id,
        }


async def _seed_workspaces(ids: dict[str, int]) -> dict[str, int]:
    """Workspaces, membresías, Actors, sesiones, comandos y documentos."""
    async with SessionAsync() as db:
        active = Workspace(
            slug=ACTIVE_SLUG,
            title=ACTIVE_TITLE,
            description="Workspace activo sembrado para la suite E2E.",
            goals="Verificar la app bahía.",
            visibility="public",
            access_mode="read",
            owner_user_id=ids["owner_user_id"],
            status="active",
            repo_ref=f"workspace/{ACTIVE_SLUG}",
        )
        archived = Workspace(
            slug=ARCHIVED_SLUG,
            title=ARCHIVED_TITLE,
            description="Workspace archivado sembrado para la suite E2E.",
            goals="Verificar el filtro de archivados.",
            visibility="private",
            access_mode="read",
            owner_user_id=ids["owner_user_id"],
            status="archived",
            repo_ref=f"workspace/{ARCHIVED_SLUG}",
            access_mode_before_archive="edit",
        )
        db.add_all([active, archived])
        await db.commit()
        await db.refresh(active)
        await db.refresh(archived)

        db.add_all(
            [
                WorkspaceMembership(
                    workspace_id=active.id,
                    user_id=ids["owner_user_id"],
                    capabilities=["owner"],
                    status="active",
                ),
                WorkspaceMembership(
                    workspace_id=active.id,
                    user_id=ids["reader_user_id"],
                    capabilities=["read"],
                    status="active",
                ),
                WorkspaceMembership(
                    workspace_id=archived.id,
                    user_id=ids["owner_user_id"],
                    capabilities=["owner"],
                    status="active",
                ),
            ]
        )

        owner_actor = ActorProfile(
            workspace_id=active.id,
            user_id=ids["owner_user_id"],
            title=OWNER_ACTOR,
            knowledge_description="Define la arquitectura del workspace.",
            entry_requirements="Conoce el dominio.",
        )
        reader_actor = ActorProfile(
            workspace_id=active.id,
            user_id=ids["reader_user_id"],
            title=READER_ACTOR,
            knowledge_description="Revisa el material publicado.",
            entry_requirements="Ninguno.",
        )
        archive_actor = ActorProfile(
            workspace_id=archived.id,
            user_id=ids["owner_user_id"],
            title=ARCHIVE_ACTOR,
            knowledge_description="Custodia el corpus archivado.",
            entry_requirements="Ninguno.",
        )
        db.add_all([owner_actor, reader_actor, archive_actor])
        await db.commit()
        await db.refresh(owner_actor)
        await db.refresh(reader_actor)
        await db.refresh(archive_actor)

        sessions = [
            ChatSession(
                workspace_id=active.id,
                owner_user_id=ids["owner_user_id"],
                actor_profile_id=owner_actor.id,
                kind="user",
                status="active",
            ),
            ChatSession(
                workspace_id=active.id,
                owner_user_id=ids["reader_user_id"],
                actor_profile_id=reader_actor.id,
                kind="user",
                status="active",
            ),
            ChatSession(
                workspace_id=archived.id,
                owner_user_id=ids["owner_user_id"],
                actor_profile_id=archive_actor.id,
                kind="user",
                status="active",
            ),
            # Una sesión cerrada no aparece: la vista muestra las abiertas.
            ChatSession(
                workspace_id=active.id,
                owner_user_id=ids["owner_user_id"],
                actor_profile_id=owner_actor.id,
                kind="user",
                status="closed",
            ),
        ]
        db.add_all(sessions)
        await db.commit()
        for session in sessions:
            await db.refresh(session)

        commands = [
            CommandLog(
                workspace_id=active.id,
                user_id=ids["owner_user_id"],
                session_id=sessions[0].id,
                actor_profile_id=owner_actor.id,
                command="resume",
                argument="el taller",
                source="explicit",
                status="accepted",
                confidence=0.94,
                reason_codes=[],
                language="es",
            ),
            CommandLog(
                workspace_id=active.id,
                user_id=ids["reader_user_id"],
                session_id=sessions[1].id,
                actor_profile_id=reader_actor.id,
                command="reunion",
                argument="equipo",
                source="classified",
                status="completed",
                confidence=0.81,
                reason_codes=["solicitud_clarificada"],
                language="es",
            ),
            CommandLog(
                workspace_id=active.id,
                user_id=ids["owner_user_id"],
                session_id=sessions[0].id,
                actor_profile_id=owner_actor.id,
                command="borra",
                argument="el documento",
                source="explicit",
                status="rejected",
                confidence=0.72,
                reason_codes=["sin_permiso_de_edicion"],
                language="es",
            ),
            CommandLog(
                workspace_id=archived.id,
                user_id=ids["owner_user_id"],
                session_id=sessions[2].id,
                actor_profile_id=archive_actor.id,
                command="planifica",
                argument="el trimestre",
                source="pending_classification",
                status="pending_classification",
                confidence=None,
                reason_codes=["confianza_insuficiente"],
                language="en",
            ),
            CommandLog(
                workspace_id=active.id,
                user_id=ids["reader_user_id"],
                session_id=sessions[1].id,
                actor_profile_id=reader_actor.id,
                command=None,
                argument=None,
                source="classified",
                status="completed",
                confidence=0.65,
                reason_codes=["sin_comando_explicito"],
                language="es",
            ),
        ]
        db.add_all(commands)
        await db.commit()

        documents = []
        for path, title, _revisions in WORKSPACE_DOCS:
            document = DocumentRef(
                scope="workspace",
                workspace_id=active.id,
                area_id=None,
                path=path,
                git_repo_id=f"workspace/{ACTIVE_SLUG}",
                head_commit="",
                content_hash="",
                index_status="ready",
            )
            db.add(document)
            documents.append(document)
        await db.commit()

        return {
            "active_workspace_id": active.id,
            "archived_workspace_id": archived.id,
            "documents": len(documents),
        }


def _repos_root() -> Path:
    """Raíz física del corpus E2E, resuelta contra el backend."""
    root = Path(settings.WORKSPACE_REPOS_ROOT)
    if not root.is_absolute():
        root = BASE_DIR / root
    return root


def _build_corpus() -> None:
    """Construye el corpus Git: un repo por workspace y el de Knowledge."""
    root = _repos_root()
    root.mkdir(parents=True, exist_ok=True)

    context = CommitContext(user_id=1, user_label=OWNER_USERNAME, source="e2e")

    _build_repo(
        root / ACTIVE_SLUG,
        WORKSPACE_DOCS,
        context,
    )
    _build_repo(
        root / ARCHIVED_SLUG,
        (("reports/historia.md", "Historia del workspace", 1),),
        context,
    )
    _build_repo(
        root / settings.KNOWLEDGE_REPO_REF,
        KNOWLEDGE_DOCS,
        context,
    )


def _build_repo(
    path: Path,
    documents: tuple[tuple[str, str, int], ...],
    context: CommitContext,
) -> None:
    """Crea un repositorio con varias revisiones por documento."""
    git = GitService(path, repo_id=str(path))
    git.ensure_repository()

    for relative, title, revisions in documents:
        for revision in range(revisions):
            content = _document_body(relative, title, revision)
            git.write_atomic(relative, content)
            git.stage([relative])
            git.commit(
                [relative],
                f"Documenta {relative} (revisión {revision + 1})",
                context,
            )


def _document_body(relative: str, title: str, revision: int) -> str:
    """Cuerpo del documento en su revisión ``revision``."""
    category = relative.split("/", 1)[0]
    document_type = {
        "definitions": "definition",
        "workflows": "workflow",
        "jobs": "job",
        "reports": "report",
        "decisions": "decision",
        "artifacts": "artifact",
    }.get(category, "note")
    return (
        "---\n"
        f"type: {document_type}\n"
        f"title: {title}\n"
        "---\n"
        "\n"
        f"# {title}\n"
        "\n"
        f"Documento de pruebas en {relative}.\n"
        "\n"
        f"Revisión {revision + 1}: el contenido cambia en cada commit.\n"
        f"Línea exclusiva de la revisión {revision + 1}.\n"
    )


async def _main() -> None:
    """Monta el entorno E2E completo."""
    _reset_environment()
    _run_migrations()

    ids = await _seed_identity()
    workspace_ids = await _seed_workspaces(ids)
    _build_corpus()

    print(
        "[E2E] Entorno listo: "
        f"owner={OWNER_USERNAME} reader={READER_USERNAME} "
        f"workspace_activo={workspace_ids['active_workspace_id']} "
        f"workspace_archivado={workspace_ids['archived_workspace_id']} "
        f"documentos={workspace_ids['documents']}"
    )


if __name__ == "__main__":
    import asyncio

    asyncio.run(_main())
