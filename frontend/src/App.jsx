import React, { useState, useEffect, createContext, useContext, useCallback } from 'react'
import { BrowserRouter, Routes, Route, Navigate, useNavigate } from 'react-router-dom'
import Login from './components/Login'
import Chat from './components/Chat'
import DocumentUpload from './components/DocumentUpload'

// Auth Context
const AuthContext = createContext(null)

export const useAuth = () => useContext(AuthContext)

function AuthProvider({ children }) {
  const [token, setToken] = useState(localStorage.getItem('token'))
  const [user, setUser] = useState(null)
  const [loading, setLoading] = useState(true)

  // Get a new access token with the refresh token (the access token only lasts 30 minutes)
  const renew = async () => {
    try {
      const res = await fetch('/api/auth/refresh', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ refresh_token: localStorage.getItem('refreshToken') || '' })
      })
      if (!res.ok) throw new Error('Session expired')
      const data = await res.json()
      login(data.access_token, data.refresh_token)
    } catch {
      logout()
      setLoading(false)
    }
  }

  useEffect(() => {
    if (token) {
      let timeLeft = 0
      try {
        const payload = token.split('.')[1].replace(/-/g, '+').replace(/_/g, '/')
        timeLeft = JSON.parse(atob(payload)).exp * 1000 - Date.now()
      } catch { /* unreadable token: renew it */ }

      if (timeLeft <= 0) {
        renew()
        return
      }
      const timer = setTimeout(renew, Math.max(timeLeft - 60000, timeLeft / 2))

      fetch('/api/auth/me', {
        headers: { Authorization: `Bearer ${token}` }
      })
        .then(res => {
          if (res.ok) return res.json()
          throw new Error('Invalid token')
        })
        .then(data => {
          setUser(data)
          setLoading(false)
        })
        .catch(() => {
          logout()
          setLoading(false)
        })

      return () => clearTimeout(timer)
    } else {
      setLoading(false)
    }
  }, [token])

  const login = (accessToken, refreshToken) => {
    localStorage.setItem('token', accessToken)
    localStorage.setItem('refreshToken', refreshToken)
    setToken(accessToken)
  }

  const logout = () => {
    localStorage.removeItem('token')
    localStorage.removeItem('refreshToken')
    setToken(null)
    setUser(null)
  }

  return (
    <AuthContext.Provider value={{ token, user, login, logout, isAuthenticated: !!token, loading }}>
      {children}
    </AuthContext.Provider>
  )
}

function PrivateRoute({ children }) {
  const { isAuthenticated, loading } = useAuth()

  if (loading) {
    return (
      <div className="loading-screen">
        <div className="loading-spinner"></div>
        <p>Loading...</p>
      </div>
    )
  }

  return isAuthenticated ? children : <Navigate to="/login" />
}

// Sidebar Component
function Sidebar({
  sessions,
  currentSessionId,
  onSelectSession,
  onNewChat,
  onNewWorkspace,
  onDeleteSession,
  models,
  currentModel,
  onModelChange
}) {
  const [showNewWorkspace, setShowNewWorkspace] = useState(false)
  const [workspacePath, setWorkspacePath] = useState('')

  const handleNewWorkspace = () => {
    if (workspacePath.trim()) {
      onNewWorkspace(workspacePath.trim())
      setWorkspacePath('')
      setShowNewWorkspace(false)
    }
  }

  return (
    <aside className="sidebar">
      <div className="sidebar-header">
        <h2 className="sidebar-title">GuatX-Code</h2>
        <div className="sidebar-actions">
          <button
            className="btn btn-primary btn-sm"
            onClick={onNewChat}
            title="New Chat (no execution)"
          >
            + Chat
          </button>
          <button
            className="btn btn-secondary btn-sm"
            onClick={() => setShowNewWorkspace(!showNewWorkspace)}
            title="New Workspace (with execution)"
          >
            + Workspace
          </button>
        </div>
      </div>

      {/* New Workspace Input */}
      {showNewWorkspace && (
        <div className="new-workspace-form">
          <input
            type="text"
            placeholder="/path/to/project"
            value={workspacePath}
            onChange={(e) => setWorkspacePath(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && handleNewWorkspace()}
            autoFocus
          />
          <div className="new-workspace-actions">
            <button className="btn btn-primary btn-sm" onClick={handleNewWorkspace}>
              Create
            </button>
            <button className="btn btn-secondary btn-sm" onClick={() => setShowNewWorkspace(false)}>
              Cancel
            </button>
          </div>
        </div>
      )}

      {/* Model Selector */}
      <div className="model-selector">
        <label>Model:</label>
        <select
          value={currentModel}
          onChange={(e) => onModelChange(e.target.value)}
        >
          {models.map(m => (
            <option key={m} value={m}>{m}</option>
          ))}
        </select>
      </div>

      {/* Sessions List */}
      <div className="sidebar-content">
        <div className="sessions-label">Conversations</div>
        {sessions.length === 0 ? (
          <div className="no-sessions">No conversations yet</div>
        ) : (
          sessions.map(session => (
            <div
              key={session.session_id}
              className={`session-item ${currentSessionId === session.session_id ? 'active' : ''}`}
              onClick={() => onSelectSession(session.session_id)}
            >
              <div className="session-info">
                <span className="session-title">
                  {session.is_workspace && '📁 '}
                  {session.title || 'Untitled'}
                </span>
                <span className="session-date">
                  {new Date(session.updated_at).toLocaleDateString()}
                </span>
              </div>
              <button
                className="delete-btn"
                onClick={(e) => {
                  e.stopPropagation()
                  onDeleteSession(session.session_id)
                }}
                title="Delete conversation"
              >
                ×
              </button>
            </div>
          ))
        )}
      </div>

      {/* Info */}
      <div className="sidebar-footer">
        <div className="sidebar-info">
          <small>Chat = conversation only</small>
          <small>Workspace = executes commands</small>
        </div>
      </div>
    </aside>
  )
}

// Main Layout with Sidebar
function MainLayout() {
  const { token, user, logout } = useAuth()
  const [sessions, setSessions] = useState([])
  const [currentSessionId, setCurrentSessionId] = useState(null)
  const [currentSessionType, setCurrentSessionType] = useState('chat') // 'chat' or 'workspace'
  const [currentWorkspacePath, setCurrentWorkspacePath] = useState(null)
  const [currentView, setCurrentView] = useState('chat') // 'chat' or 'documents'
  const [models, setModels] = useState(['default'])
  const [currentModel, setCurrentModel] = useState('default')

  // Fetch sessions
  const fetchSessions = useCallback(async () => {
    try {
      const res = await fetch('/api/chat/sessions', {
        headers: { Authorization: `Bearer ${token}` }
      })
      if (res.ok) {
        const data = await res.json()
        setSessions(data)
      }
    } catch (err) {
      console.error('Failed to fetch sessions:', err)
    }
  }, [token])

  // Fetch available models
  const fetchModels = useCallback(async () => {
    try {
      const res = await fetch('/api/models', {
        headers: { Authorization: `Bearer ${token}` }
      })
      if (res.ok) {
        const data = await res.json()
        if (data.models && data.models.length > 0) {
          setModels(data.models)
          setCurrentModel(data.current || data.models[0])
        }
      }
    } catch (err) {
      console.error('Failed to fetch models:', err)
    }
  }, [token])

  useEffect(() => {
    fetchSessions()
    fetchModels()
  }, [fetchSessions, fetchModels])

  const handleNewChat = () => {
    const newSessionId = `chat_${Date.now()}`
    setCurrentSessionId(newSessionId)
    setCurrentSessionType('chat')
    setCurrentWorkspacePath(null)
    setCurrentView('chat')
  }

  const handleNewWorkspace = (path) => {
    const newSessionId = `workspace_${Date.now()}`
    setCurrentSessionId(newSessionId)
    setCurrentSessionType('workspace')
    setCurrentWorkspacePath(path)
    setCurrentView('chat')
  }

  const handleSelectSession = (sessionId) => {
    const session = sessions.find(s => s.session_id === sessionId)
    setCurrentSessionId(sessionId)
    setCurrentSessionType(session?.is_workspace ? 'workspace' : 'chat')
    setCurrentWorkspacePath(session?.workspace_path || null)
    setCurrentView('chat')
  }

  const handleDeleteSession = async (sessionId) => {
    if (!confirm('Delete this conversation?')) return

    try {
      const res = await fetch(`/api/chat/sessions/${sessionId}`, {
        method: 'DELETE',
        headers: { Authorization: `Bearer ${token}` }
      })
      if (res.ok) {
        setSessions(prev => prev.filter(s => s.session_id !== sessionId))
        if (currentSessionId === sessionId) {
          setCurrentSessionId(null)
        }
      }
    } catch (err) {
      console.error('Failed to delete session:', err)
    }
  }

  const handleModelChange = async (model) => {
    setCurrentModel(model)
    try {
      await fetch('/api/models/select', {
        method: 'POST',
        headers: {
          Authorization: `Bearer ${token}`,
          'Content-Type': 'application/json'
        },
        body: JSON.stringify({ model })
      })
    } catch (err) {
      console.error('Failed to change model:', err)
    }
  }

  return (
    <div className="app-layout">
      <Sidebar
        sessions={sessions}
        currentSessionId={currentSessionId}
        onSelectSession={handleSelectSession}
        onNewChat={handleNewChat}
        onNewWorkspace={handleNewWorkspace}
        onDeleteSession={handleDeleteSession}
        models={models}
        currentModel={currentModel}
        onModelChange={handleModelChange}
      />

      <div className="main-content">
        {/* Top Navigation */}
        <header className="top-nav">
          <div className="nav-tabs">
            <button
              className={`nav-tab ${currentView === 'chat' ? 'active' : ''}`}
              onClick={() => setCurrentView('chat')}
            >
              Chat
            </button>
            <button
              className={`nav-tab ${currentView === 'documents' ? 'active' : ''}`}
              onClick={() => setCurrentView('documents')}
            >
              Documents
            </button>
          </div>

          <div className="nav-right">
            <span className="current-model">{currentModel}</span>
            <span className="user-email">{user?.email}</span>
            <button className="btn btn-secondary btn-sm" onClick={logout}>
              Logout
            </button>
          </div>
        </header>

        {/* Content Area */}
        <main className="content-area">
          {currentView === 'chat' ? (
            <Chat
              key={currentSessionId}
              sessionId={currentSessionId}
              sessionType={currentSessionType}
              workspacePath={currentWorkspacePath}
              model={currentModel}
              onSessionCreated={(id, title) => {
                setCurrentSessionId(id)
                fetchSessions()
              }}
            />
          ) : (
            <DocumentUpload token={token} />
          )}
        </main>
      </div>
    </div>
  )
}

function App() {
  return (
    <BrowserRouter>
      <AuthProvider>
        <Routes>
          <Route path="/login" element={<Login />} />
          <Route
            path="/*"
            element={
              <PrivateRoute>
                <MainLayout />
              </PrivateRoute>
            }
          />
        </Routes>
      </AuthProvider>
    </BrowserRouter>
  )
}

export default App
