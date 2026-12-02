"""FastAPI API route definitions."""
import os
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, HTTPException, UploadFile, File, Form, Query
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool

from app.core.logger import logger
from app.core.config import DOWNLOAD_DIR
from app.services.inference import inference_service
from app.services import db
from app.schemas import (
    DetectionRequest,
    DetectionResponse,
    PaginatedDetectionsResponse,
    HealthCheckResponse,
    DeleteResponse,
    ModelsResponse,
)

router = APIRouter()


@router.get("/", tags=["health"])
async def root():
    """Root endpoint"""
    return {"message": "Main API is running"}

@router.get("/health", response_model=HealthCheckResponse, tags=["health"])
async def health_check():
    """Health check endpoint for deployment monitoring"""
    return {"status": "ok", "service": "AI Detection API"}

@router.post("/detect/", response_model=DetectionResponse, tags=["detection"])
async def detect_from_url(request: DetectionRequest):
    """Process detection request using a remote image URL.

    Accepts image URL and parameters, executes YOLO inference, saves
    annotated image and records to database, and returns detection results.
    """
    logger.info(f"Incoming /detect/ request for Route: {request.routeId} | Model: {request.modelname}")
    try:
        visit_date = request.visitDate or datetime.now(timezone.utc).strftime("%Y-%m-%d")
        result = await run_in_threadpool(
            inference_service.process_detection,
            request.modelname,
            request.project,
            request.imageKey,
            str(request.imageUrl),
            request.routeId,
            visit_date,
            request.confidence,
            request.iou,
        )
        saved = db.save_detection(result)
        return saved

    except HTTPException as e:
        logger.error(f"HTTP Exception in /detect/: {e.detail}")
        raise
    except Exception as e:
        logger.error(f"Unhandled Exception in /detect/: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/detections/", response_model=PaginatedDetectionsResponse, tags=["detection"])
async def list_detections(
    page: int = Query(default=1, ge=1, description="Page number (1-indexed)"),
    page_size: int = Query(default=12, ge=1, le=100, description="Items per page"),
):
    """Returns paginated saved detections."""
    try:
        items, total = db.get_detections(page=page, page_size=page_size)
        return {"success": True, "data": {"items": items, "total": total}}
    except Exception as e:
        logger.error(f"Error fetching detections: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))

@router.delete('/detections/{request_id}', response_model=DeleteResponse, tags=["detection"])
async def delete_detection(request_id: str):
    """Delete a detection record and its processed image by request ID."""
    try:
        ok = db.delete_detection(request_id)
        if not ok:
            raise HTTPException(status_code=404, detail=f"Detection with requestId '{request_id}' not found.")
        return {"success": True, "message": "Detection deleted successfully."}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error deleting detection: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))

@router.get('/download-image/{filename}', tags=["download"])
async def download_image(filename: str):
    """Download image file with Content-Disposition header and path-traversal prevention."""
    try:
        # Prevent directory traversal attacks
        safe_filename = os.path.basename(filename)
        file_path = os.path.join(DOWNLOAD_DIR, safe_filename)
        resolved_path = os.path.abspath(file_path)
        resolved_dir = os.path.abspath(DOWNLOAD_DIR)

        if not resolved_path.startswith(resolved_dir) or not os.path.exists(resolved_path):
            raise HTTPException(status_code=404, detail="Requested image file was not found.")

        return FileResponse(
            path=resolved_path,
            media_type="image/jpeg",
            headers={"Content-Disposition": f"attachment; filename=\"{safe_filename}\""}
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error serving image download: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))