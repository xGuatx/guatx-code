import React, { useState, useCallback } from 'react';

const SUPPORTED_FORMATS = [
  '.txt', '.md', '.rst', '.html', '.htm', '.pdf', '.docx',
  '.json', '.yaml', '.yml', '.xml', '.csv',
  '.py', '.js', '.ts', '.go', '.rs', '.java', '.c', '.cpp', '.h', '.sh', '.sql'
];

export default function DocumentUpload({ token, onUploadComplete }) {
  const [isDragging, setIsDragging] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [documents, setDocuments] = useState([]);
  const [error, setError] = useState(null);
  const [searchQuery, setSearchQuery] = useState('');
  const [searchResults, setSearchResults] = useState([]);
  const [searching, setSearching] = useState(false);

  const fetchDocuments = useCallback(async () => {
    try {
      const response = await fetch('/api/documents', {
        headers: { 'Authorization': `Bearer ${token}` }
      });
      if (response.ok) {
        const data = await response.json();
        setDocuments(data.documents || []);
      }
    } catch (err) {
      console.error('Failed to fetch documents:', err);
    }
  }, [token]);

  React.useEffect(() => {
    fetchDocuments();
  }, [fetchDocuments]);

  const handleDragOver = (e) => {
    e.preventDefault();
    setIsDragging(true);
  };

  const handleDragLeave = (e) => {
    e.preventDefault();
    setIsDragging(false);
  };

  const handleDrop = async (e) => {
    e.preventDefault();
    setIsDragging(false);
    const files = Array.from(e.dataTransfer.files);
    await uploadFiles(files);
  };

  const handleFileSelect = async (e) => {
    const files = Array.from(e.target.files);
    await uploadFiles(files);
  };

  const uploadFiles = async (files) => {
    setUploading(true);
    setError(null);

    for (const file of files) {
      const ext = '.' + file.name.split('.').pop().toLowerCase();
      if (!SUPPORTED_FORMATS.includes(ext)) {
        setError(`Format non supporté: ${ext}`);
        continue;
      }

      const formData = new FormData();
      formData.append('file', file);

      try {
        const response = await fetch('/api/documents/upload', {
          method: 'POST',
          headers: { 'Authorization': `Bearer ${token}` },
          body: formData
        });

        if (!response.ok) {
          const data = await response.json();
          throw new Error(data.detail || 'Upload failed');
        }

        await fetchDocuments();
        if (onUploadComplete) onUploadComplete();
      } catch (err) {
        setError(`Erreur upload ${file.name}: ${err.message}`);
      }
    }

    setUploading(false);
  };

  const deleteDocument = async (docId) => {
    try {
      const response = await fetch(`/api/documents/${docId}`, {
        method: 'DELETE',
        headers: { 'Authorization': `Bearer ${token}` }
      });

      if (response.ok) {
        await fetchDocuments();
      }
    } catch (err) {
      setError(`Erreur suppression: ${err.message}`);
    }
  };

  const handleSearch = async (e) => {
    e.preventDefault();
    if (!searchQuery.trim()) return;

    setSearching(true);
    setSearchResults([]);

    try {
      const response = await fetch(`/api/documents/search?query=${encodeURIComponent(searchQuery)}&k=10`, {
        headers: { 'Authorization': `Bearer ${token}` }
      });

      if (response.ok) {
        const data = await response.json();
        setSearchResults(data.results || []);
      }
    } catch (err) {
      setError(`Erreur recherche: ${err.message}`);
    }

    setSearching(false);
  };

  const styles = {
    container: {
      padding: '20px',
      maxWidth: '900px',
      margin: '0 auto'
    },
    dropzone: {
      border: `2px dashed ${isDragging ? '#4CAF50' : '#666'}`,
      borderRadius: '8px',
      padding: '40px',
      textAlign: 'center',
      backgroundColor: isDragging ? 'rgba(76, 175, 80, 0.1)' : '#1a1a1a',
      cursor: 'pointer',
      transition: 'all 0.3s ease'
    },
    fileInput: {
      display: 'none'
    },
    button: {
      backgroundColor: '#4CAF50',
      color: 'white',
      border: 'none',
      padding: '10px 20px',
      borderRadius: '4px',
      cursor: 'pointer',
      marginTop: '10px'
    },
    documentList: {
      marginTop: '20px'
    },
    documentItem: {
      display: 'flex',
      justifyContent: 'space-between',
      alignItems: 'center',
      padding: '10px',
      backgroundColor: '#2a2a2a',
      borderRadius: '4px',
      marginBottom: '8px'
    },
    deleteButton: {
      backgroundColor: '#f44336',
      color: 'white',
      border: 'none',
      padding: '5px 10px',
      borderRadius: '4px',
      cursor: 'pointer'
    },
    error: {
      color: '#f44336',
      padding: '10px',
      backgroundColor: 'rgba(244, 67, 54, 0.1)',
      borderRadius: '4px',
      marginTop: '10px'
    },
    searchForm: {
      display: 'flex',
      gap: '10px',
      marginTop: '20px'
    },
    searchInput: {
      flex: 1,
      padding: '10px',
      borderRadius: '4px',
      border: '1px solid #666',
      backgroundColor: '#1a1a1a',
      color: 'white'
    },
    searchButton: {
      backgroundColor: '#2196F3',
      color: 'white',
      border: 'none',
      padding: '10px 20px',
      borderRadius: '4px',
      cursor: 'pointer'
    },
    resultItem: {
      padding: '15px',
      backgroundColor: '#2a2a2a',
      borderRadius: '4px',
      marginBottom: '10px',
      borderLeft: '3px solid #4CAF50'
    },
    resultScore: {
      color: '#888',
      fontSize: '12px'
    },
    resultContent: {
      marginTop: '10px',
      whiteSpace: 'pre-wrap',
      fontSize: '14px',
      color: '#ccc'
    },
    formats: {
      fontSize: '12px',
      color: '#888',
      marginTop: '10px'
    }
  };

  return (
    <div style={styles.container}>
      <h2>Documents</h2>

      {/* Upload Zone */}
      <div
        style={styles.dropzone}
        onDragOver={handleDragOver}
        onDragLeave={handleDragLeave}
        onDrop={handleDrop}
        onClick={() => document.getElementById('fileInput').click()}
      >
        <input
          id="fileInput"
          type="file"
          style={styles.fileInput}
          onChange={handleFileSelect}
          multiple
          accept={SUPPORTED_FORMATS.join(',')}
        />
        {uploading ? (
          <p>Upload en cours...</p>
        ) : (
          <>
            <p>Glissez-déposez vos fichiers ici</p>
            <p>ou cliquez pour sélectionner</p>
            <p style={styles.formats}>
              Formats: {SUPPORTED_FORMATS.slice(0, 10).join(', ')}...
            </p>
          </>
        )}
      </div>

      {error && <div style={styles.error}>{error}</div>}

      {/* Search */}
      <form onSubmit={handleSearch} style={styles.searchForm}>
        <input
          type="text"
          value={searchQuery}
          onChange={(e) => setSearchQuery(e.target.value)}
          placeholder="Rechercher dans les documents..."
          style={styles.searchInput}
        />
        <button type="submit" style={styles.searchButton} disabled={searching}>
          {searching ? 'Recherche...' : 'Rechercher'}
        </button>
      </form>

      {/* Search Results */}
      {searchResults.length > 0 && (
        <div style={{ marginTop: '20px' }}>
          <h3>Résultats ({searchResults.length})</h3>
          {searchResults.map((result, idx) => (
            <div key={idx} style={styles.resultItem}>
              <div>
                <strong>{result.metadata?.filename || 'Document'}</strong>
                <span style={styles.resultScore}> - Score: {result.score?.toFixed(3)}</span>
              </div>
              <div style={styles.resultContent}>
                {result.content?.substring(0, 300)}
                {result.content?.length > 300 ? '...' : ''}
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Document List */}
      <div style={styles.documentList}>
        <h3>Mes Documents ({documents.length})</h3>
        {documents.map((doc) => (
          <div key={doc.id} style={styles.documentItem}>
            <div>
              <strong>{doc.filename}</strong>
              <span style={{ color: '#888', marginLeft: '10px' }}>
                {doc.file_type} - {doc.chunk_count || 0} chunks
              </span>
            </div>
            <button
              style={styles.deleteButton}
              onClick={() => deleteDocument(doc.id)}
            >
              Supprimer
            </button>
          </div>
        ))}
        {documents.length === 0 && (
          <p style={{ color: '#888' }}>Aucun document</p>
        )}
      </div>
    </div>
  );
}
