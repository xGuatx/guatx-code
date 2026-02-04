import React from 'react'

function Terminal({ command, output, error, success, isExecuting }) {
  return (
    <div className="terminal">
      <div className="terminal-header">
        <span className="terminal-dot red"></span>
        <span className="terminal-dot yellow"></span>
        <span className="terminal-dot green"></span>
      </div>
      <div className="terminal-body">
        {command && (
          <div className="terminal-command">
            <span style={{ color: '#7ee787' }}>$</span> {command}
            {isExecuting && <span style={{ marginLeft: '0.5rem', color: '#fbbf24' }}>...</span>}
          </div>
        )}
        {output && (
          <pre className="terminal-output">{output}</pre>
        )}
        {error && (
          <pre className="terminal-error">{error}</pre>
        )}
        {success !== undefined && !isExecuting && (
          <div style={{
            marginTop: '0.5rem',
            color: success ? 'var(--success)' : 'var(--error)',
            fontSize: '0.8rem'
          }}>
            Exit: {success ? '0' : '1'}
          </div>
        )}
      </div>
    </div>
  )
}

export default Terminal
