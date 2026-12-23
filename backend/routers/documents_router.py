"""Documents API router for upload and search"""

import os
import logging
import shutil
import threading
from typing import List, Optional
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Query
from sqlalchemy.orm import Session
import uuid

from ..config import Config
from ..database import User, Document, DocumentChunk, get_db, DocumentUploadResponse, SearchRequest
from ..auth import get_current_user
from ..documents.processor import DocumentProcessor, SUPPORTED_FORMATS
from ..documents.indexer import DocumentIndexer

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/documents", tags=["documents"])

# Initialize processor
processor = DocumentProcessor()

# Initialize indexer (lazy loading)
_indexer: Optional[DocumentIndexer] = None
_indexer_lock = threading.Lock()


def get_indexer() -> DocumentIndexer:
    """Get or create the document indexer"""
    global _indexer
    with _indexer_lock:
        if _indexer is None:
            _indexer = DocumentIndexer(
                str(Config.FAISS_INDEX_PATH),
                Config.EMBEDDING_MODEL,
                Config.CHUNK_SIZE,
                Config.CHUNK_OVERLAP
            )
    return _indexer


@router.get("/formats")
async def get_supported_formats():
    """Get list of supported document formats"""
    return {
        "formats": list(SUPPORTED_FORMATS.keys()),
        "categories": {
            "text": [".txt", ".md", ".rst"],
            "html": [".html", ".htm"],
            "pdf": [".pdf"],
            "office": [".docx"],
            "data": [".json", ".yaml", ".yml", ".csv", ".xml"],
            "code": [".py", ".js", ".ts", ".go", ".rs", ".java", ".c", ".cpp", ".h", ".sh", ".sql"]
        }
    }


@router.post("/upload", response_model=DocumentUploadResponse)
def upload_document(
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Upload and index a document"""
    # Validate file extension
    ext = os.path.splitext(file.filename)[1].lower()
    if ext not in SUPPORTED_FORMATS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file format: {ext}. Supported: {list(SUPPORTED_FORMATS.keys())}"
        )

    # Generate unique filename
    doc_id = str(uuid.uuid4())
    safe_filename = f"{doc_id}{ext}"
    file_path = Config.DOCUMENTS_PATH / user.id / safe_filename

    try:
        # Create user directory
        file_path.parent.mkdir(parents=True, exist_ok=True)

        # Save file
        with open(file_path, "wb") as f:
            shutil.copyfileobj(file.file, f)

        file_size = file_path.stat().st_size
        logger.info(f"File saved: {file_path} ({file_size} bytes)")

        # Extract text
        text = processor.extract_text(file_path)
        if not text:
            file_path.unlink()
            raise HTTPException(
                status_code=400,
                detail="Could not extract text from file"
            )

        # Create database record
        document = Document(
            id=doc_id,
            user_id=user.id,
            filename=safe_filename,
            original_name=file.filename,
            file_type=SUPPORTED_FORMATS[ext],
            file_size=file_size,
            indexed=False
        )
        db.add(document)
        db.commit()

        # Index document
        try:
            indexer = get_indexer()
            chunk_ids = indexer.index_document(
                doc_id,
                text,
                metadata={
                    "user_id": user.id,
                    "filename": file.filename,
                    "file_type": SUPPORTED_FORMATS[ext]
                }
            )

            # Save chunks to database
            for i, chunk_id in enumerate(chunk_ids):
                chunk = DocumentChunk(
                    id=chunk_id,
                    document_id=doc_id,
                    chunk_index=i,
                    content=text[i * Config.CHUNK_SIZE:(i + 1) * Config.CHUNK_SIZE],
                    embedding_id=chunk_id
                )
                db.add(chunk)

            document.indexed = bool(chunk_ids)
            document.chunk_count = len(chunk_ids)
            db.commit()

            logger.info(f"Document indexed: {doc_id} ({len(chunk_ids)} chunks)")

        except Exception as e:
            logger.error(f"Indexing failed: {e}")
            # Document saved but not indexed

        return DocumentUploadResponse(
            id=document.id,
            filename=document.original_name,
            file_type=document.file_type,
            file_size=document.file_size,
            indexed=document.indexed,
            chunk_count=document.chunk_count or 0
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Upload error: {e}")
        # Cleanup on error
        if file_path.exists():
            file_path.unlink()
        raise HTTPException(status_code=500, detail=f"Upload failed: {str(e)}")


@router.get("", response_model=List[DocumentUploadResponse], include_in_schema=False)
@router.get("/", response_model=List[DocumentUploadResponse])
async def list_documents(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """List all documents for current user"""
    documents = db.query(Document).filter(
        Document.user_id == user.id
    ).order_by(Document.upload_date.desc()).all()

    return [
        DocumentUploadResponse(
            id=d.id,
            filename=d.original_name,
            file_type=d.file_type,
            file_size=d.file_size,
            indexed=d.indexed,
            chunk_count=d.chunk_count or 0
        )
        for d in documents
    ]


@router.post("/search")
def search_documents(
    request: SearchRequest,
    user: User = Depends(get_current_user)
):
    """Search documents using semantic search"""
    try:
        indexer = get_indexer()
        results = indexer.search(
            query=request.query,
            k=request.k,
            filter_user=user.id
        )

        return {
            "query": request.query,
            "results": results
        }

    except Exception as e:
        logger.error(f"Search error: {e}")
        raise HTTPException(status_code=500, detail=f"Search failed: {str(e)}")


@router.get("/search")
def search_documents_get(
    query: str = Query(..., min_length=1),
    k: int = Query(5, ge=1, le=20),
    user: User = Depends(get_current_user)
):
    """Search documents (GET version)"""
    try:
        indexer = get_indexer()
        results = indexer.search(
            query=query,
            k=k,
            filter_user=user.id
        )

        return {
            "query": query,
            "results": results
        }

    except Exception as e:
        logger.error(f"Search error: {e}")
        raise HTTPException(status_code=500, detail=f"Search failed: {str(e)}")


@router.post("/reindex/{doc_id}")
def reindex_document(
    doc_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Re-index a document"""
    document = db.query(Document).filter(
        Document.id == doc_id,
        Document.user_id == user.id
    ).first()

    if not document:
        raise HTTPException(status_code=404, detail="Document not found")

    try:
        file_path = Config.DOCUMENTS_PATH / user.id / document.filename

        if not file_path.exists():
            raise HTTPException(status_code=404, detail="Document file not found")

        # Extract text
        text = processor.extract_text(file_path)
        if not text:
            raise HTTPException(status_code=400, detail="Could not extract text")

        # Delete old chunks
        db.query(DocumentChunk).filter(
            DocumentChunk.document_id == doc_id
        ).delete()

        # Re-index
        indexer = get_indexer()
        indexer.delete_document(doc_id)
        chunk_ids = indexer.index_document(
            doc_id,
            text,
            metadata={
                "user_id": user.id,
                "filename": document.original_name,
                "file_type": document.file_type
            }
        )

        # Save new chunks
        for i, chunk_id in enumerate(chunk_ids):
            chunk = DocumentChunk(
                id=chunk_id,
                document_id=doc_id,
                chunk_index=i,
                content=text[i * Config.CHUNK_SIZE:(i + 1) * Config.CHUNK_SIZE],
                embedding_id=chunk_id
            )
            db.add(chunk)

        document.indexed = bool(chunk_ids)
        document.chunk_count = len(chunk_ids)
        db.commit()

        return {
            "message": "Document re-indexed",
            "chunk_count": len(chunk_ids)
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Reindex error: {e}")
        raise HTTPException(status_code=500, detail=f"Reindex failed: {str(e)}")


@router.get("/stats")
async def get_document_stats(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Get document statistics for current user"""
    total_docs = db.query(Document).filter(Document.user_id == user.id).count()
    indexed_docs = db.query(Document).filter(
        Document.user_id == user.id,
        Document.indexed == True
    ).count()
    total_chunks = db.query(DocumentChunk).join(Document).filter(
        Document.user_id == user.id
    ).count()

    # Get indexer stats
    indexer_stats = {}
    try:
        indexer = get_indexer()
        indexer_stats = indexer.get_stats()
    except Exception:
        pass

    return {
        "total_documents": total_docs,
        "indexed_documents": indexed_docs,
        "total_chunks": total_chunks,
        "indexer": indexer_stats
    }


# Declared last: "/{doc_id}" would otherwise catch /search and /stats
@router.get("/{doc_id}")
async def get_document(
    doc_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Get document details"""
    document = db.query(Document).filter(
        Document.id == doc_id,
        Document.user_id == user.id
    ).first()

    if not document:
        raise HTTPException(status_code=404, detail="Document not found")

    return {
        "id": document.id,
        "filename": document.original_name,
        "file_type": document.file_type,
        "file_size": document.file_size,
        "upload_date": document.upload_date.isoformat(),
        "indexed": document.indexed,
        "chunk_count": document.chunk_count
    }


@router.delete("/{doc_id}")
def delete_document(
    doc_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Delete a document"""
    document = db.query(Document).filter(
        Document.id == doc_id,
        Document.user_id == user.id
    ).first()

    if not document:
        raise HTTPException(status_code=404, detail="Document not found")

    try:
        # Delete file
        file_path = Config.DOCUMENTS_PATH / user.id / document.filename
        if file_path.exists():
            file_path.unlink()

        # Delete from FAISS index
        try:
            indexer = get_indexer()
            indexer.delete_document(doc_id)
        except Exception as e:
            logger.warning(f"Could not delete from index: {e}")

        # Delete from database (cascades to chunks)
        db.delete(document)
        db.commit()

        logger.info(f"Document deleted: {doc_id}")
        return {"message": "Document deleted"}

    except Exception as e:
        logger.error(f"Delete error: {e}")
        raise HTTPException(status_code=500, detail=f"Delete failed: {str(e)}")
