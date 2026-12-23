"""Document text extraction for multiple formats"""

import logging
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

# Supported file formats
SUPPORTED_FORMATS = {
    '.txt': 'text',
    '.md': 'markdown',
    '.rst': 'restructured',
    '.html': 'html',
    '.htm': 'html',
    '.pdf': 'pdf',
    '.docx': 'docx',
    '.json': 'json',
    '.yaml': 'yaml',
    '.yml': 'yaml',
    '.xml': 'xml',
    '.csv': 'csv',
    '.py': 'code',
    '.js': 'code',
    '.ts': 'code',
    '.go': 'code',
    '.rs': 'code',
    '.java': 'code',
    '.c': 'code',
    '.cpp': 'code',
    '.h': 'code',
    '.sh': 'code',
    '.sql': 'code',
}


class DocumentProcessor:
    """Extracts text content from various document formats"""

    def __init__(self):
        self._check_dependencies()

    def _check_dependencies(self):
        """Check for optional dependencies and warn if missing"""
        self._has_pymupdf = False
        self._has_docx = False
        self._has_bs4 = False

        try:
            import pymupdf
            self._has_pymupdf = True
        except ImportError:
            logger.warning("PyMuPDF not installed. PDF support disabled. Install with: pip install PyMuPDF")

        try:
            from docx import Document
            self._has_docx = True
        except ImportError:
            logger.warning("python-docx not installed. DOCX support disabled. Install with: pip install python-docx")

        try:
            from bs4 import BeautifulSoup
            self._has_bs4 = True
        except ImportError:
            logger.warning("BeautifulSoup not installed. HTML support limited. Install with: pip install beautifulsoup4 lxml")

    def is_supported(self, file_path: Path) -> bool:
        """Check if file format is supported"""
        return file_path.suffix.lower() in SUPPORTED_FORMATS

    def get_file_type(self, file_path: Path) -> str:
        """Get the file type category"""
        suffix = file_path.suffix.lower()
        return SUPPORTED_FORMATS.get(suffix, 'unknown')

    def extract_text(self, file_path: Path) -> Optional[str]:
        """
        Extract text from various document formats.

        Args:
            file_path: Path to the document file

        Returns:
            Extracted text content or None if extraction failed
        """
        if not file_path.exists():
            logger.error(f"File not found: {file_path}")
            return None

        suffix = file_path.suffix.lower()
        file_type = SUPPORTED_FORMATS.get(suffix)

        if not file_type:
            logger.warning(f"Unsupported file format: {suffix}")
            return None

        try:
            if file_type == 'pdf':
                return self._extract_pdf(file_path)
            elif file_type == 'docx':
                return self._extract_docx(file_path)
            elif file_type == 'html':
                return self._extract_html(file_path)
            elif file_type in ('markdown', 'restructured'):
                return self._extract_markup(file_path)
            elif file_type == 'xml':
                return self._extract_xml(file_path)
            elif file_type == 'csv':
                return self._extract_csv(file_path)
            elif file_type in ('json', 'yaml'):
                return self._extract_structured(file_path)
            else:
                # Plain text and code files
                return self._extract_text(file_path)

        except Exception as e:
            logger.error(f"Error extracting text from {file_path}: {e}")
            return None

    def _extract_text(self, path: Path) -> str:
        """Extract plain text"""
        try:
            return path.read_text(encoding='utf-8', errors='ignore')
        except UnicodeDecodeError:
            # Try with different encodings
            for encoding in ['latin-1', 'cp1252', 'iso-8859-1']:
                try:
                    return path.read_text(encoding=encoding)
                except UnicodeDecodeError:
                    continue
            return path.read_bytes().decode('utf-8', errors='replace')

    def _extract_pdf(self, path: Path) -> Optional[str]:
        """Extract text from PDF using PyMuPDF"""
        if not self._has_pymupdf:
            logger.error("PyMuPDF not available for PDF extraction")
            return None

        import pymupdf

        text_parts = []
        try:
            doc = pymupdf.open(path)
            for page_num, page in enumerate(doc):
                text = page.get_text()
                if text.strip():
                    text_parts.append(f"--- Page {page_num + 1} ---\n{text}")
            doc.close()
            return "\n\n".join(text_parts)
        except Exception as e:
            logger.error(f"PDF extraction error: {e}")
            return None

    def _extract_docx(self, path: Path) -> Optional[str]:
        """Extract text from DOCX"""
        if not self._has_docx:
            logger.error("python-docx not available for DOCX extraction")
            return None

        from docx import Document

        try:
            doc = Document(path)
            paragraphs = [para.text for para in doc.paragraphs if para.text.strip()]
            return "\n\n".join(paragraphs)
        except Exception as e:
            logger.error(f"DOCX extraction error: {e}")
            return None

    def _extract_html(self, path: Path) -> str:
        """Extract text from HTML"""
        content = self._extract_text(path)

        if self._has_bs4:
            from bs4 import BeautifulSoup
            soup = BeautifulSoup(content, 'lxml' if self._has_bs4 else 'html.parser')

            # Remove script and style elements
            for element in soup(['script', 'style', 'nav', 'footer', 'header']):
                element.decompose()

            return soup.get_text(separator='\n', strip=True)
        else:
            # Basic HTML tag removal
            import re
            clean = re.sub(r'<[^>]+>', ' ', content)
            clean = re.sub(r'\s+', ' ', clean)
            return clean.strip()

    def _extract_markup(self, path: Path) -> str:
        """Extract text from Markdown/RST"""
        content = self._extract_text(path)

        # Basic cleanup - remove common markup
        import re

        # Remove code blocks
        content = re.sub(r'```[\s\S]*?```', '', content)
        content = re.sub(r'`[^`]+`', '', content)

        # Remove links but keep text
        content = re.sub(r'\[([^\]]+)\]\([^)]+\)', r'\1', content)

        # Remove headers markup
        content = re.sub(r'^#{1,6}\s*', '', content, flags=re.MULTILINE)

        # Remove emphasis
        content = re.sub(r'\*\*([^*]+)\*\*', r'\1', content)
        content = re.sub(r'\*([^*]+)\*', r'\1', content)
        content = re.sub(r'__([^_]+)__', r'\1', content)
        content = re.sub(r'_([^_]+)_', r'\1', content)

        return content

    def _extract_xml(self, path: Path) -> str:
        """Extract text from XML"""
        content = self._extract_text(path)

        if self._has_bs4:
            from bs4 import BeautifulSoup
            soup = BeautifulSoup(content, 'xml')
            return soup.get_text(separator='\n', strip=True)
        else:
            import re
            return re.sub(r'<[^>]+>', ' ', content)

    def _extract_csv(self, path: Path) -> str:
        """Extract text from CSV"""
        import csv

        rows = []
        try:
            with open(path, 'r', encoding='utf-8', errors='ignore') as f:
                reader = csv.reader(f)
                for row in reader:
                    rows.append(' | '.join(str(cell) for cell in row))
            return '\n'.join(rows)
        except Exception as e:
            logger.error(f"CSV extraction error: {e}")
            return self._extract_text(path)

    def _extract_structured(self, path: Path) -> str:
        """Extract text from JSON/YAML"""
        content = self._extract_text(path)
        suffix = path.suffix.lower()

        try:
            if suffix == '.json':
                import json
                data = json.loads(content)
                return json.dumps(data, indent=2, ensure_ascii=False)
            elif suffix in ('.yaml', '.yml'):
                import yaml
                data = yaml.safe_load(content)
                return yaml.dump(data, default_flow_style=False, allow_unicode=True)
        except Exception as e:
            logger.warning(f"Could not parse {suffix}: {e}")

        return content
