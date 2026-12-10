from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response

from app.core.auth import AuthUser, get_current_user
from app.schemas.models import ExportPreflightResponse, WorkspaceType
from app.services.export_engine import (
    build_docx_bytes,
    build_export_bundle,
    build_latex_zip_bytes,
    build_pdf_bytes,
    get_export_preflight,
)
from app.services.pdf_analyzer import sanitize_filename

router = APIRouter(prefix="/exports", tags=["exports"])


@router.get("/{workspace_type}/{draft_id}/preflight", response_model=ExportPreflightResponse)
async def export_preflight(
    workspace_type: WorkspaceType,
    draft_id: str,
    user: AuthUser = Depends(get_current_user),
) -> ExportPreflightResponse:
    try:
        bundle = await build_export_bundle(workspace_type, draft_id, user_id=user.id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return get_export_preflight(bundle)


@router.get("/{workspace_type}/{draft_id}/pdf")
async def export_pdf(
    workspace_type: WorkspaceType,
    draft_id: str,
    branding: bool = Query(default=False),
    user: AuthUser = Depends(get_current_user),
) -> Response:
    try:
        bundle = await build_export_bundle(
            workspace_type, draft_id, user_id=user.id, include_branding=branding
        )
        pdf_bytes = await build_pdf_bytes(bundle)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    fname = sanitize_filename(f"{bundle.title}.pdf", "document.pdf")
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@router.get("/{workspace_type}/{draft_id}/docx")
async def export_docx(
    workspace_type: WorkspaceType,
    draft_id: str,
    branding: bool = Query(default=False),
    user: AuthUser = Depends(get_current_user),
) -> Response:
    try:
        bundle = await build_export_bundle(
            workspace_type, draft_id, user_id=user.id, include_branding=branding
        )
        docx_bytes = build_docx_bytes(bundle)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    fname = sanitize_filename(f"{bundle.title}.docx", "document.docx")
    return Response(
        content=docx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@router.get("/{workspace_type}/{draft_id}/latex")
async def export_latex_zip(
    workspace_type: WorkspaceType,
    draft_id: str,
    user: AuthUser = Depends(get_current_user),
) -> Response:
    try:
        bundle = await build_export_bundle(workspace_type, draft_id, user_id=user.id)
        zip_bytes = build_latex_zip_bytes(bundle)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    fname = sanitize_filename(f"{bundle.title}_latex.zip", "latex_source.zip")
    return Response(
        content=zip_bytes,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )
