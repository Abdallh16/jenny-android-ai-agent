"""Tool della cartella che l'utente vede: ``Download/Kira``.

Il workspace di Jenny è privato — istantanee, backup, confine dei tool — e deve
restarlo. Ma un file che l'utente vuole in mano deve poterlo aprire dal gestore
file del telefono, non cercarlo dentro l'app. Questi due tool copiano e aprono:
la copia la scrive ``KiraFilesBridge`` via ``MediaStore``, senza chiedere
permessi di archiviazione su Android 10+.

``download_file`` fa la stessa copia da solo, in silenzio (v. ``runtime.visible_files``):
un download che finisce solo nel workspace è la cosa che l'utente non trova.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from jenny.agent.tools.base import Tool, tool_parameters
from jenny.agent.tools.schema import StringSchema, tool_parameters_schema
from jenny.runtime import visible_files as runtime
from jenny.security.workspace_access import (
    READONLY_TOOL_REFUSAL,
    current_turn_is_readonly,
    current_write_root,
)


class _VisibleFileTool(Tool):
    _scopes = {"core", "orchestrator"}

    def __init__(self, workspace: Path | None = None) -> None:
        self._workspace = workspace

    @classmethod
    def enabled(cls, ctx: Any) -> bool:
        return bool(ctx.android_context)

    @classmethod
    def create(cls, ctx: Any) -> Tool:
        return cls(workspace=ctx.workspace)


@tool_parameters(
    tool_parameters_schema(
        path=StringSchema("the file in the workspace, e.g. 'downloads/invoice.pdf'"),
        name=StringSchema("the name it should have in the folder (optional)"),
        required=["path"],
    )
)
class SaveToPhoneFolderTool(_VisibleFileTool):
    """Copia un file del workspace nella cartella visibile del telefono."""

    name = "save_to_phone_folder"
    description = (
        "Copy a file from your workspace into the phone's shared Download/Kira folder, where the "
        "user can open it from any file manager. Use it whenever they want a file in their hands "
        "(a document, a picture, a PDF you made). Returns the path and the size."
    )

    def outside_undo(self, params: dict[str, Any]) -> dict[str, str] | None:
        """La copia sta nella cartella del telefono, non nel workspace.

        Il registro dell'annulla rimette i file del workspace: questa copia non
        la vede. Si dichiara qui, cosi' il turno lo sa dire all'utente invece di
        promettere un annulla che non arriva.
        """
        target = str(params.get("name") or params.get("path") or "")
        return {"what": "copy", "label": target} if target else None

    async def execute(self, path: str, name: str = "", **kwargs: Any) -> Any:
        if current_turn_is_readonly():
            return READONLY_TOOL_REFUSAL
        if self._workspace is None:
            return "Error: no workspace."
        source = current_write_root(self._workspace) / str(path).lstrip("/")
        if not source.is_file():
            return f"Error: no file at {path} in the workspace."
        return await runtime.export(source, name)


@tool_parameters(tool_parameters_schema(required=[]))
class OpenDownloadsFolderTool(_VisibleFileTool):
    """Apre la schermata Download del telefono."""

    name = "open_downloads_folder"
    description = (
        "Open the phone's Downloads screen, where Download/Kira lives, so the user can see the "
        "files you saved. Use it after save_to_phone_folder when they are looking for them."
    )

    async def execute(self, **kwargs: Any) -> Any:
        return await runtime.open_downloads()


TOOLS = [SaveToPhoneFolderTool, OpenDownloadsFolderTool]
