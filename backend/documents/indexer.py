"""FAISS indexer for document embeddings and semantic search"""

import os
import logging
import threading
from pathlib import Path
from typing import List, Dict, Optional, Any

logger = logging.getLogger(__name__)

# Check for FAISS dependencies
_HAS_FAISS = False
_HAS_LANGCHAIN = False

try:
    import faiss
    _HAS_FAISS = True
except ImportError:
    logger.warning("FAISS not installed. Install with: pip install faiss-cpu")

try:
    from langchain_community.vectorstores import FAISS
    from langchain_community.embeddings import HuggingFaceEmbeddings
    try:
        from langchain_text_splitters import RecursiveCharacterTextSplitter
    except ImportError:
        from langchain.text_splitter import RecursiveCharacterTextSplitter
    _HAS_LANGCHAIN = True
except ImportError as e:
    logger.warning(f"LangChain not fully installed: {e}. Install with: pip install langchain-community langchain-text-splitters sentence-transformers")


class DocumentIndexer:
    """FAISS-based document indexer with semantic search"""

    def __init__(
        self,
        index_path: str,
        embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2",
        chunk_size: int = 1000,
        chunk_overlap: int = 100
    ):
        """
        Initialize the document indexer.

        Args:
            index_path: Path to store FAISS index
            embedding_model: HuggingFace model for embeddings
            chunk_size: Size of text chunks
            chunk_overlap: Overlap between chunks
        """
        self.index_path = Path(index_path)
        self.embedding_model_name = embedding_model
        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap

        self._initialized = False
        self._lock = threading.Lock()  # one index operation at a time
        self.embeddings = None
        self.vector_store = None
        self.text_splitter = None

        if _HAS_LANGCHAIN:
            self._initialize()
        else:
            logger.error("Cannot initialize indexer: LangChain dependencies missing")

    def _initialize(self):
        """Initialize embeddings and vector store"""
        try:
            logger.info(f"Loading embedding model: {self.embedding_model_name}")
            self.embeddings = HuggingFaceEmbeddings(
                model_name=self.embedding_model_name,
                model_kwargs={'device': 'cpu'},
                encode_kwargs={'normalize_embeddings': True}
            )

            self.text_splitter = RecursiveCharacterTextSplitter(
                chunk_size=self.chunk_size,
                chunk_overlap=self.chunk_overlap,
                separators=["\n\n", "\n", ". ", " ", ""]
            )

            self.vector_store = self._load_or_create()
            self._initialized = True
            logger.info("Document indexer initialized successfully")

        except Exception as e:
            logger.error(f"Failed to initialize indexer: {e}")
            raise

    def _load_or_create(self) -> Any:
        """Load existing FAISS index or create new one"""
        index_file = self.index_path / "index.faiss"

        if index_file.exists():
            try:
                logger.info(f"Loading existing FAISS index from {self.index_path}")
                return FAISS.load_local(
                    str(self.index_path),
                    self.embeddings,
                    allow_dangerous_deserialization=True
                )
            except Exception as e:
                logger.warning(f"Could not load existing index: {e}. Creating new one.")

        # Create empty index with placeholder
        logger.info("Creating new FAISS index")
        self.index_path.mkdir(parents=True, exist_ok=True)
        store = FAISS.from_texts(
            ["[placeholder]"],
            self.embeddings,
            metadatas=[{"placeholder": True}]
        )
        store.save_local(str(self.index_path))
        return store

    def index_document(
        self,
        doc_id: str,
        text: str,
        metadata: Dict[str, Any]
    ) -> List[str]:
        """
        Index a document and return chunk IDs.

        Args:
            doc_id: Document ID
            text: Document text content
            metadata: Document metadata

        Returns:
            List of chunk IDs
        """
        if not self._initialized:
            logger.error("Indexer not initialized")
            return []

        try:
            # Split text into chunks
            chunks = self.text_splitter.split_text(text)
            logger.info(f"Split document {doc_id} into {len(chunks)} chunks")

            # Create metadata for each chunk
            chunk_metadatas = [
                {
                    **metadata,
                    "document_id": doc_id,
                    "chunk_index": i,
                    "total_chunks": len(chunks)
                }
                for i in range(len(chunks))
            ]

            # Add to vector store
            with self._lock:
                self.vector_store.add_texts(chunks, metadatas=chunk_metadatas)

                # Save index
                self.vector_store.save_local(str(self.index_path))

            chunk_ids = [f"{doc_id}_chunk_{i}" for i in range(len(chunks))]
            logger.info(f"Indexed {len(chunks)} chunks for document {doc_id}")

            return chunk_ids

        except Exception as e:
            logger.error(f"Error indexing document {doc_id}: {e}")
            return []

    def search(
        self,
        query: str,
        k: int = 5,
        filter_user: Optional[str] = None,
        score_threshold: float = 0.0
    ) -> List[Dict[str, Any]]:
        """
        Search for relevant documents.

        Args:
            query: Search query
            k: Number of results to return
            filter_user: Filter by user ID
            score_threshold: Minimum similarity score

        Returns:
            List of search results with content, metadata, and score
        """
        if not self._initialized:
            logger.error("Indexer not initialized")
            return []

        try:
            # Search with scores
            # (the index is shared between users: look through all of it when filtering)
            with self._lock:
                fetch = self.vector_store.index.ntotal if filter_user else k + 1
                results = self.vector_store.similarity_search_with_score(query, k=fetch)

            # Filter and format results
            formatted_results = []
            for doc, score in results:
                score = float(score)  # numpy type: not JSON serializable

                # Skip placeholder
                if doc.metadata.get("placeholder"):
                    continue

                # Filter by user if specified
                if filter_user and doc.metadata.get("user_id") != filter_user:
                    continue

                # Check score threshold (lower is better for L2, higher for cosine)
                # Normalize score to 0-1 range (assuming cosine similarity)
                normalized_score = 1 - score if score < 1 else score

                if normalized_score < score_threshold:
                    continue

                formatted_results.append({
                    "content": doc.page_content,
                    "metadata": doc.metadata,
                    "score": score,
                    "normalized_score": normalized_score
                })

                if len(formatted_results) >= k:
                    break

            logger.info(f"Search query '{query[:50]}...' returned {len(formatted_results)} results")
            return formatted_results

        except Exception as e:
            logger.error(f"Search error: {e}")
            return []

    def delete_document(self, doc_id: str) -> bool:
        """
        Delete all chunks for a document.
        """
        if not self._initialized:
            return False

        try:
            with self._lock:
                ids = [
                    store_id for store_id, doc in self.vector_store.docstore._dict.items()
                    if doc.metadata.get("document_id") == doc_id
                ]

                if ids:
                    self.vector_store.delete(ids)
                    self.vector_store.save_local(str(self.index_path))
                    logger.info(f"Deleted document {doc_id} from index")
                    return True

            return False

        except Exception as e:
            logger.error(f"Error deleting document {doc_id}: {e}")
            return False

    def get_document_count(self) -> int:
        """Number of distinct documents in the index"""
        if not self._initialized:
            return 0
        return len({
            doc.metadata["document_id"]
            for doc in self.vector_store.docstore._dict.values()
            if "document_id" in doc.metadata
        })

    def get_stats(self) -> Dict[str, Any]:
        """Get indexer statistics"""
        if not self._initialized:
            return {"initialized": False}

        try:
            total_docs = len(self.vector_store.docstore._dict)
            return {
                "initialized": True,
                "total_chunks": total_docs,
                "index_path": str(self.index_path),
                "embedding_model": self.embedding_model_name
            }
        except Exception:
            return {"initialized": True, "error": "Could not get stats"}

    def rebuild_index(self, documents: List[Dict[str, Any]]) -> int:
        """
        Rebuild the entire index from scratch.

        Args:
            documents: List of dicts with 'id', 'text', 'metadata'

        Returns:
            Number of chunks indexed
        """
        if not self._initialized:
            return 0

        try:
            all_texts = []
            all_metadatas = []

            for doc in documents:
                chunks = self.text_splitter.split_text(doc['text'])
                for i, chunk in enumerate(chunks):
                    all_texts.append(chunk)
                    all_metadatas.append({
                        **doc.get('metadata', {}),
                        "document_id": doc['id'],
                        "chunk_index": i,
                        "total_chunks": len(chunks)
                    })

            if all_texts:
                self.vector_store = FAISS.from_texts(
                    all_texts,
                    self.embeddings,
                    metadatas=all_metadatas
                )
                self.vector_store.save_local(str(self.index_path))

            logger.info(f"Rebuilt index with {len(all_texts)} chunks from {len(documents)} documents")
            return len(all_texts)

        except Exception as e:
            logger.error(f"Error rebuilding index: {e}")
            return 0
