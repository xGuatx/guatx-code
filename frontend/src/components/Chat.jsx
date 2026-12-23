import React, { useState, useEffect, useRef, useCallback } from 'react'
import { useAuth } from '../App'
import Terminal from './Terminal'

function Chat({
  sessionId: propSessionId,
  sessionType = 'chat',  // 'chat' or 'workspace'
  workspacePath = null,
  model = 'default',
  onSessionCreated,
  webSearchEnabled = false
}) {
  // Convert sessionType to boolean for clarity
  const isWorkspace = sessionType === 'workspace'
  const { token } = useAuth()
  const [messages, setMessages] = useState([])
  const [input, setInput] = useState('')
  const [isConnected, setIsConnected] = useState(false)
  const [isStreaming, setIsStreaming] = useState(false)
  const [hoveredMessage, setHoveredMessage] = useState(null)
  const [visibleRange, setVisibleRange] = useState({ start: 0, end: 50 })

  const wsRef = useRef(null)
  const messagesEndRef = useRef(null)
  const messagesContainerRef = useRef(null)
  const currentResponseRef = useRef('')
  const tokenRef = useRef(token)
  tokenRef.current = token
  const sessionIdRef = useRef(propSessionId || `session_${Date.now()}`)

  // Update session ID when prop changes
  useEffect(() => {
    if (propSessionId && propSessionId !== sessionIdRef.current) {
      sessionIdRef.current = propSessionId
      setMessages([])
      currentResponseRef.current = ''
      setIsStreaming(false)
    }
  }, [propSessionId])

  // Scroll to bottom
  const scrollToBottom = useCallback(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [])

  useEffect(() => {
    scrollToBottom()
  }, [messages, scrollToBottom])

  // Load existing messages when session changes
  useEffect(() => {
    if (propSessionId && token) {
      fetch(`/api/chat/sessions/${propSessionId}/messages`, {
        headers: { Authorization: `Bearer ${token}` }
      })
        .then(res => res.ok ? res.json() : [])
        .then(data => {
          if (Array.isArray(data) && data.length > 0) {
            const loadedMessages = data.map(m => ({
              id: m.id,
              type: m.role === 'user' ? 'user' : 'assistant',
              content: m.content,
              timestamp: m.created_at
            }))
            setMessages(loadedMessages)
            // Update visible range for virtual scrolling
            setVisibleRange({ start: Math.max(0, loadedMessages.length - 50), end: loadedMessages.length })
          }
        })
        .catch(err => console.error('Failed to load messages:', err))
    }
  }, [propSessionId, token])

  // WebSocket connection
  useEffect(() => {
    // Welcome screen: connecting would create an empty session
    if (!tokenRef.current || !propSessionId) return

    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
    // Pass workspace parameters to backend
    let wsUrl = `${protocol}//${window.location.host}/ws/chat/${sessionIdRef.current}?token=${tokenRef.current}`
    if (isWorkspace) {
      wsUrl += `&workspace=true`
      if (workspacePath) {
        wsUrl += `&workspace_path=${encodeURIComponent(workspacePath)}`
      }
    }

    const ws = new WebSocket(wsUrl)

    ws.onopen = () => {
      setIsConnected(true)
      console.log('WebSocket connected')
    }

    ws.onclose = () => {
      setIsConnected(false)
      console.log('WebSocket disconnected')
    }

    ws.onerror = (error) => {
      console.error('WebSocket error:', error)
      setIsConnected(false)
    }

    ws.onmessage = (event) => {
      try {
        const data = JSON.parse(event.data)
        handleMessage(data)
      } catch (e) {
        console.error('Failed to parse message:', e)
      }
    }

    wsRef.current = ws

    return () => {
      ws.close()
    }
    // Token read through tokenRef: renewing it must not cut the answer in progress
  }, [propSessionId, isWorkspace, workspacePath])

  const handleMessage = useCallback((data) => {
    switch (data.type) {
      case 'chunk':
        setIsStreaming(true)
        currentResponseRef.current += data.content
        // Force re-render to show streaming content
        setMessages(prev => [...prev])
        break

      case 'action':
        // Save current response before adding action
        if (currentResponseRef.current.trim()) {
          const assistantMsg = {
            id: `assistant_${Date.now()}`,
            type: 'assistant',
            content: currentResponseRef.current,
            timestamp: new Date().toISOString()
          }
          currentResponseRef.current = ''
          setMessages(prev => [...prev, assistantMsg])
        }

        setMessages(prev => [...prev, {
          id: `action_${Date.now()}`,
          type: 'action',
          actionType: data.action_type,
          content: data.content,
          timestamp: new Date().toISOString()
        }])
        break

      case 'execution_result':
        setMessages(prev => [...prev, {
          id: `exec_${Date.now()}`,
          type: 'execution',
          success: data.success,
          output: data.output,
          error: data.error,
          timestamp: new Date().toISOString()
        }])
        break

      case 'complete':
        // Save any remaining response
        if (currentResponseRef.current.trim()) {
          const assistantMsg = {
            id: `assistant_${Date.now()}`,
            type: 'assistant',
            content: currentResponseRef.current,
            timestamp: new Date().toISOString()
          }
          setMessages(prev => [...prev, assistantMsg])
        }
        currentResponseRef.current = ''
        setIsStreaming(false)

        // Notify parent that session was created/updated
        if (onSessionCreated) {
          onSessionCreated(sessionIdRef.current)
        }
        break

      case 'error':
        setMessages(prev => [...prev, {
          id: `error_${Date.now()}`,
          type: 'error',
          content: data.message,
          timestamp: new Date().toISOString()
        }])
        currentResponseRef.current = ''
        setIsStreaming(false)
        break

      case 'status':
        console.log('Status:', data.status)
        break

      case 'stopped':
        // Handle stop confirmation
        if (currentResponseRef.current.trim()) {
          setMessages(prev => [...prev, {
            id: `assistant_${Date.now()}`,
            type: 'assistant',
            content: currentResponseRef.current + '\n\n[Stopped]',
            timestamp: new Date().toISOString()
          }])
        }
        currentResponseRef.current = ''
        setIsStreaming(false)
        break
    }
  }, [onSessionCreated])

  const sendMessage = useCallback(() => {
    if (!input.trim() || !isConnected || isStreaming) return

    const userMessage = {
      id: `user_${Date.now()}`,
      type: 'user',
      content: input,
      timestamp: new Date().toISOString()
    }

    setMessages(prev => [...prev, userMessage])
    currentResponseRef.current = ''

    // Send message - workspace info is now passed via WebSocket connection params
    wsRef.current?.send(JSON.stringify({
      type: 'message',
      content: input
    }))

    setInput('')
  }, [input, isConnected, isStreaming])

  const stopGeneration = useCallback(() => {
    if (wsRef.current && isStreaming) {
      wsRef.current.send(JSON.stringify({ type: 'stop' }))
      // Also handle client-side stop
      if (currentResponseRef.current.trim()) {
        setMessages(prev => [...prev, {
          id: `assistant_${Date.now()}`,
          type: 'assistant',
          content: currentResponseRef.current + '\n\n[Stopped by user]',
          timestamp: new Date().toISOString()
        }])
      }
      currentResponseRef.current = ''
      setIsStreaming(false)
    }
  }, [isStreaming])

  const handleKeyDown = (e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      sendMessage()
    }
  }

  const deleteMessage = async (messageId, index) => {
    setMessages(prev => prev.filter((_, i) => i !== index))

    if (messageId && !messageId.startsWith('user_') && !messageId.startsWith('assistant_')) {
      try {
        await fetch(`/api/chat/messages/${messageId}`, {
          method: 'DELETE',
          headers: { Authorization: `Bearer ${token}` }
        })
      } catch (err) {
        console.error('Failed to delete message:', err)
      }
    }
  }

  const clearConversation = () => {
    if (!confirm('Clear all messages in this conversation?')) return
    setMessages([])
  }

  // Virtual scroll handler
  const handleScroll = useCallback(() => {
    if (!messagesContainerRef.current) return
    const { scrollTop, clientHeight } = messagesContainerRef.current
    const itemHeight = 100 // Approximate message height
    const start = Math.floor(scrollTop / itemHeight)
    const visible = Math.ceil(clientHeight / itemHeight) + 10
    setVisibleRange({ start: Math.max(0, start - 5), end: start + visible })
  }, [])

  const renderMessage = (msg, index) => {
    // Virtual scrolling: only render visible messages for large lists
    if (messages.length > 100 && (index < visibleRange.start || index > visibleRange.end)) {
      return <div key={msg.id || index} style={{ height: '80px' }} />
    }

    const isHovered = hoveredMessage === index

    const messageActions = (
      <div className={`message-actions ${isHovered ? 'visible' : ''}`}>
        <button
          className="action-btn delete"
          onClick={() => deleteMessage(msg.id, index)}
          title="Delete message"
        >
          ×
        </button>
      </div>
    )

    switch (msg.type) {
      case 'user':
        return (
          <div
            key={msg.id || index}
            className="message user"
            onMouseEnter={() => setHoveredMessage(index)}
            onMouseLeave={() => setHoveredMessage(null)}
          >
            {messageActions}
            <div className="message-content">{msg.content}</div>
          </div>
        )

      case 'assistant':
        return (
          <div
            key={msg.id || index}
            className="message assistant"
            onMouseEnter={() => setHoveredMessage(index)}
            onMouseLeave={() => setHoveredMessage(null)}
          >
            {messageActions}
            <div className="message-content">
              <pre style={{ whiteSpace: 'pre-wrap', margin: 0 }}>{msg.content}</pre>
            </div>
          </div>
        )

      case 'action':
        return (
          <div key={msg.id || index} className="message action">
            <Terminal
              command={msg.content}
              isExecuting={true}
            />
          </div>
        )

      case 'execution':
        return (
          <div key={msg.id || index} className="message execution">
            <Terminal
              output={msg.output}
              error={msg.error}
              success={msg.success}
            />
          </div>
        )

      case 'error':
        return (
          <div key={msg.id || index} className="message error">
            <div className="message-content" style={{ background: 'var(--error)', color: 'white' }}>
              {msg.content}
            </div>
          </div>
        )

      default:
        return null
    }
  }

  // Empty state - show welcome screen
  if (!propSessionId && messages.length === 0 && !isStreaming) {
    return (
      <div className="chat-empty-state">
        <div className="empty-content">
          <h2>Welcome to GuatX-Code</h2>
          <p>Start a new conversation using the "+ Chat" button in the sidebar.</p>
          <p style={{ color: 'var(--text-secondary)', fontSize: '0.9rem', marginTop: '1rem' }}>
            Or select an existing conversation from the history.
          </p>
        </div>
      </div>
    )
  }

  return (
    <div className="chat-container">
      {/* Chat Header */}
      <div className="chat-header">
        <div className="chat-info">
          <span className="session-id">
            {isWorkspace ? '📁 Workspace' : '💬 Chat'}: {sessionIdRef.current.substring(0, 15)}...
          </span>
          {isWorkspace && workspacePath && (
            <span className="workspace-badge">
              {workspacePath}
            </span>
          )}
          {!isWorkspace && (
            <span className="chat-only-badge">Chat only - no execution</span>
          )}
        </div>
        <div className="chat-actions">
          {isStreaming && (
            <button
              className="btn btn-danger btn-sm"
              onClick={stopGeneration}
              title="Stop generation"
            >
              ■ Stop
            </button>
          )}
          <button
            className="btn btn-secondary btn-sm"
            onClick={clearConversation}
            disabled={messages.length === 0}
          >
            Clear
          </button>
          <div className="status">
            <span className={`status-dot ${isConnected ? 'online' : 'offline'}`}></span>
            <span>{isConnected ? 'Connected' : 'Disconnected'}</span>
          </div>
        </div>
      </div>

      {/* Messages */}
      <div
        className="messages"
        ref={messagesContainerRef}
        onScroll={messages.length > 100 ? handleScroll : undefined}
      >
        {messages.length > 0 && (
          <div className="messages-count">
            {messages.length} message{messages.length > 1 ? 's' : ''}
          </div>
        )}

        {messages.map((msg, i) => renderMessage(msg, i))}

        {/* Streaming response */}
        {isStreaming && currentResponseRef.current && (
          <div className="message assistant streaming">
            <div className="message-content">
              <pre style={{ whiteSpace: 'pre-wrap', margin: 0 }}>
                {currentResponseRef.current}
              </pre>
            </div>
          </div>
        )}

        <div ref={messagesEndRef} />
      </div>

      {/* Input Area */}
      <div className="input-area">
        <textarea
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={handleKeyDown}
          placeholder={
            !isConnected
              ? "Connecting..."
              : isStreaming
                ? "Waiting for response..."
                : "Type your message... (Enter to send, Shift+Enter for newline)"
          }
          disabled={!isConnected}
        />
        {isStreaming ? (
          <button
            className="btn btn-danger"
            onClick={stopGeneration}
          >
            ■ Stop
          </button>
        ) : (
          <button
            className="btn btn-primary"
            onClick={sendMessage}
            disabled={!isConnected || !input.trim()}
          >
            Send
          </button>
        )}
      </div>
    </div>
  )
}

export default Chat
