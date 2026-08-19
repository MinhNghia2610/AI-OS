/* =============================================
   AIOS — J.A.R.V.I.S. Desktop Environment
   Window management, WebSocket, holographics, telemetry
   Stark System — Iron Man inspired
   ============================================= */

// ============ STATE ============
const state = {
  ws: null,
  connected: false,
  listening: false,
  ttsEnabled: true,
  ttsPreset: 'jarvis',
  windows: {},
  windowZ: 30,
  taskbarApps: [],
  reconnectTimer: null,
  hologramTime: 0,
  jarvisStatus: 'STANDBY',
  cpuUsage: 0,
  memUsage: 0,
  netUsage: 0,
  dskUsage: 0,
  processing: false,
  commandHistory: [],
  historyIndex: 0,
  sessionId: null,
  turnCount: 0,
  suggestions: [],
  chatMode: true,           // true = chat mode (streaming), false = command mode (CEO)
  streamingMessage: null,  // reference to current streaming message element
  streamingBuffer: '',     // accumulated text for current stream
  streamTerminalId: null,  // terminal window id for streaming
};

// ============ DOM REFS ============
const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => document.querySelectorAll(sel);

const DOM = {};

function cacheDOM() {
  DOM.windowsContainer = $('#windows-container');
  DOM.taskbarApps = $('#taskbar-apps');
  DOM.startBtn = $('#start-btn');
  DOM.startMenu = $('#start-menu');
  DOM.clock = $('#clock');
  DOM.connIndicator = $('#conn-indicator');
  DOM.agentCount = $('#agent-count');
  DOM.taskCount = $('#task-count');
  DOM.taskbarConn = $('#taskbar-connection');
  DOM.taskbarCpu = $('#taskbar-cpu');
  DOM.taskbarMem = $('#taskbar-mem');
  DOM.welcome = $('#welcome-overlay');
  DOM.statusAgent = $('#status-agent');
  DOM.wheelHub = $('#wheel-hub');
  DOM.wheelItems = $('#wheel-items');
  DOM.toastContainer = $('#toast-container');
  DOM.desktopIcons = $('#desktop-icons');
  DOM.wallpaperTime = $('#wallpaper-time');
}

// ============ WEBSOCKET ============
function connectWebSocket() {
  const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
  const wsUrl = `${protocol}//${window.location.host}/ws`;

  if (state.ws && (state.ws.readyState === WebSocket.OPEN || state.ws.readyState === WebSocket.CONNECTING)) {
    return;
  }

  try {
    state.ws = new WebSocket(wsUrl);
  } catch (e) {
    setConnectionStatus('connecting');
    scheduleReconnect();
    return;
  }

  state.ws.onopen = () => {
    state.connected = true;
    setConnectionStatus('online');
    addLog('System', 'Connected to AIOS', 'success');
    // Signal that connection is established so welcome screen can finish
    if (window._welcomeConnected) {
      window._welcomeConnected();
    }
    // Send initial status request
    sendWS({ type: 'status' });
  };

  state.ws.onclose = () => {
    state.connected = false;
    setConnectionStatus('offline');
    addLog('System', 'Connection lost', 'warning');
    scheduleReconnect();
  };

  state.ws.onerror = () => {
    state.connected = false;
    setConnectionStatus('offline');
  };

  state.ws.onmessage = (event) => {
    try {
      const msg = JSON.parse(event.data);
      handleMessage(msg);
    } catch (e) {
      console.error('WS message error:', e);
    }
  };

  // Request initial suggestions once connected
  state.ws.onopen = (() => {
    const origOpen = state.ws.onopen;
    return () => {
      if (origOpen) origOpen();
      // Request suggestions after welcome message
      setTimeout(() => {
        sendWS({ type: 'get_suggestions' });
      }, 1500);
    };
  })();
}

function scheduleReconnect() {
  if (state.reconnectTimer) clearTimeout(state.reconnectTimer);
  state.reconnectTimer = setTimeout(() => {
    if (!state.connected) {
      setConnectionStatus('connecting');
      connectWebSocket();
    }
  }, 2000);
}

function sendWS(data) {
  if (state.ws && state.ws.readyState === WebSocket.OPEN) {
    state.ws.send(JSON.stringify(data));
  }
}

function setConnectionStatus(status) {
  const dot = DOM.connIndicator;
  if (!dot) return;
  dot.className = status;
  const label = { online: '● Online', offline: '● Offline', connecting: '⟳ Connecting' };
  if (DOM.taskbarConn) DOM.taskbarConn.textContent = label[status] || '● Unknown';
}

// ============ MESSAGE HANDLER ============
function handleMessage(msg) {
  switch (msg.type) {
    case 'status':
      if (msg.data && msg.data.agents) updateAgentDisplay(msg.data.agents);
      if (msg.data && msg.data.status) updateSystemStats(msg.data.status);
      if (msg.data && msg.data.message) {
        if (msg.data.phase) updatePhaseDisplay(msg.data.phase);
        // Store session info for multi-turn tracking
        if (msg.data.session_id) {
          state.sessionId = msg.data.session_id;
        }
        if (msg.data.turn_count) {
          state.turnCount = msg.data.turn_count;
        }
        // Show follow-up indicator
        if (msg.data.is_follow_up) {
          showToast('JARVIS', 'Context: Continuing previous conversation', 'info', 2000);
        }
        // Update suggestions
        if (msg.data.suggestions && msg.data.suggestions.length > 0) {
          updateSuggestions(msg.data.suggestions);
        }
      }
      break;

    case 'result':
      handleResult(msg.data);
      break;

    case 'error':
      addLog('Error', msg.data?.message || 'Unknown error', 'error');
      break;

    case 'decision':
      addLog('Decision', msg.data?.recommendation || '', 'info');
      break;

    case 'suggestions':
      if (msg.data && msg.data.suggestions) {
        updateSuggestions(msg.data.suggestions);
      }
      break;

    case 'context':
      if (msg.data && msg.data.conversation) {
        const conv = msg.data.conversation;
        state.turnCount = conv.turn_count || 0;
        state.sessionId = conv.session_id;
        if (conv.suggestions) {
          updateSuggestions(conv.suggestions);
        }
        addLog('System', `Conversation: ${conv.turn_count || 0} turns`, 'info');
      }
      break;

    case 'pong':
      break;

    case 'stream':
      handleStream(msg);
      break;

    case 'history':
      if (msg.data && msg.data.turns) {
        displayConversationHistory(msg.data.turns);
      }
      break;

    default:
      console.log('Unknown msg type:', msg.type);
  }
}

// ============ COMMAND EXECUTION ============
function executeCommand(text) {
  if (!text || !state.connected) return;

  // Open or focus terminal window
  let termWin = Object.values(state.windows).find(w => w.name === 'terminal');
  if (termWin) {
    focusWindow(termWin.id);
    // Add user message to terminal
    addWindowMessage(termWin.id, text, 'user');
  } else {
    termWin = openWindow('terminal', { icon: '💻', title: 'AI Terminal', width: 500, height: 360 });
    setTimeout(() => addWindowMessage(termWin.id, text, 'user'), 100);
  }

  // Send via WebSocket
  sendWS({ type: 'command', command: text });

  // Show thinking in terminal
  setTimeout(() => {
    addWindowMessage(termWin.id, '⏳ Processing...', 'ai', true);
  }, 300);

  // JARVIS visual feedback
  setJarvisStatus('PROCESSING');
  state.processing = true;

  addLog('User', text, 'info');

  // Save to command history
  state.commandHistory.push({ text, timestamp: Date.now() });
  if (state.commandHistory.length > 50) state.commandHistory.shift();
}

// ============ DRAG & DROP SUPPORT ============
function setupDragAndDrop() {
  const desktop = document.getElementById('desktop');
  if (!desktop) return;

  let dragCounter = 0;

  desktop.addEventListener('dragenter', (e) => {
    e.preventDefault();
    e.stopPropagation();
    dragCounter++;
    if (dragCounter === 1) {
      desktop.classList.add('drag-over');
      showToast('JARVIS', 'Drop files to upload', 'info', 2000);
    }
  });

  desktop.addEventListener('dragleave', (e) => {
    e.preventDefault();
    e.stopPropagation();
    dragCounter--;
    if (dragCounter === 0) {
      desktop.classList.remove('drag-over');
    }
  });

  desktop.addEventListener('dragover', (e) => {
    e.preventDefault();
    e.stopPropagation();
  });

  desktop.addEventListener('drop', async (e) => {
    e.preventDefault();
    e.stopPropagation();
    dragCounter = 0;
    desktop.classList.remove('drag-over');

    const files = Array.from(e.dataTransfer.files);
    if (files.length === 0) return;

    showToast('JARVIS', `Processing ${files.length} file(s)...`, 'info', 3000);

    for (const file of files) {
      // Read file and send to terminal
      const reader = new FileReader();
      reader.onload = (evt) => {
        const content = evt.target.result;
        const fileInfo = `📄 ${file.name} (${formatBytes(file.size)})`;
        executeCommand(`Process file: ${file.name} (${formatBytes(file.size)})`);

        // Show file info in terminal
        const termWin = Object.values(state.windows).find(w => w.name === 'terminal');
        if (termWin) {
          addWindowMessage(termWin.id, `📎 Dropped: ${fileInfo}`, 'ai');
        }
      };

      if (file.type.startsWith('text/') || file.name.match(/\.(py|js|ts|html|css|json|md|txt|yaml|yml|toml|cfg|ini|sh|bash|zsh|conf|xml|sql|rb|go|rs|java|kt|swift|c|cpp|h|hpp)$/i)) {
        reader.readAsText(file);
      } else {
        showToast('JARVIS', `File dropped: ${file.name}`, 'info');
        executeCommand(`Inspect file: ${file.name}`);
      }
    }
  });
}

// ============ PERSISTENT STATE ============
function saveAppState() {
  const stateData = {
    openWindows: Object.values(state.windows).map(w => w.name),
    jarvisStatus: state.jarvisStatus,
    ttsEnabled: state.ttsEnabled,
    ttsPreset: state.ttsPreset,
    commandHistory: state.commandHistory.slice(-10),
    telemetry: {
      cpu: state.cpuUsage,
      mem: state.memUsage,
      dsk: state.dskUsage,
    },
    timestamp: Date.now(),
  };

  fetch('/api/state', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(stateData),
  }).catch(() => {});
}

function loadAppState() {
  fetch('/api/history?limit=10')
    .then(res => res.json())
    .then(data => {
      const history = data.history || [];
      state.commandHistory = history.map(h => ({
        text: h.command,
        timestamp: h.timestamp * 1000,
      }));
    })
    .catch(() => {
      state.commandHistory = [];
    });
}

// ============ WINDOW MANAGEMENT ============
function openWindow(appName, opts = {}) {
  const id = `win-${appName}-${Date.now()}`;
  const title = opts.title || appName;
  const icon = opts.icon || '📄';
  const width = opts.width || 440;
  const height = opts.height || 320;

  // Create window element
  const win = document.createElement('div');
  win.className = 'desktop-window active';
  win.id = id;
  win.dataset.app = appName;
  state.windowZ++;
  win.style.zIndex = state.windowZ;
  win.style.width = width + 'px';
  win.style.height = height + 'px';

  // Cascade position
  const offset = (Object.keys(state.windows).length % 6) * 28;
  win.style.top = Math.min(40 + offset, window.innerHeight - height - 60) + 'px';
  win.style.left = Math.min(60 + offset, window.innerWidth - width - 40) + 'px';

  // Store state
  state.windows[id] = {
    id,
    name: appName,
    title,
    icon,
    elem: win,
    minimized: false,
    messages: [],
  };

  // Build content
  const content = buildWindowContent(appName);
  win.innerHTML = content;

  // Setup events
  setupWindowEvents(win, id);

  // Cinematic holographic open animation
  win.classList.add('holographic-open');
  setTimeout(() => win.classList.remove('holographic-open'), 600);

  // Add to container
  DOM.windowsContainer.appendChild(win);

  // Add to taskbar
  addTaskbarApp(id, appName, icon, title);

  // Focus
  focusWindow(id);

  // Update wheel active state
  updateWheelActive(appName, true);

  addLog('System', `Opened ${title}`, 'info');
  return state.windows[id];
}

function buildWindowContent(appName) {
  let bodyContent = '';
  let hasInput = false;

  switch (appName) {
    case 'terminal':
      bodyContent = `<div class="window-messages" id="msgs-${appName}">
        <div class="window-msg ai" style="opacity:0.7;">
          <div>AIOS Terminal — Type your command below.</div>
          <div class="msg-time">ready</div>
        </div>
      </div>`;
      hasInput = true;
      break;

    case 'agents':
      bodyContent = `<div id="agent-detail" style="font-size:12px;color:var(--text-secondary);">
        <div style="margin-bottom:12px;font-family:'Orbitron',monospace;font-size:10px;color:var(--cyan);letter-spacing:2px;text-transform:uppercase;">Available Agents</div>
        <div id="agent-list" style="display:flex;flex-direction:column;gap:6px;">
          <div style="color:var(--text-dim);">Waiting for data...</div>
        </div>
      </div>`;
      break;

    case 'monitor':
      bodyContent = `<div id="monitor-content" style="font-size:12px;">
        <div style="margin-bottom:12px;font-family:'Orbitron',monospace;font-size:10px;color:var(--cyan);letter-spacing:2px;text-transform:uppercase;">System Resources</div>
        <div class="stat-grid">
          <div class="stat-card"><div class="stat-num" id="m-cpu">0%</div><div class="stat-lbl">CPU</div></div>
          <div class="stat-card"><div class="stat-num" id="m-mem">0%</div><div class="stat-lbl">Memory</div></div>
          <div class="stat-card"><div class="stat-num" id="m-tasks">0</div><div class="stat-lbl">Tasks</div></div>
          <div class="stat-card"><div class="stat-num" id="m-agents">0</div><div class="stat-lbl">Agents</div></div>
        </div>
      </div>`;
      break;

    case 'files':
      bodyContent = `<div id="files-content" style="font-size:12px;color:var(--text-secondary);height:100%;display:flex;flex-direction:column;">
        <div style="margin-bottom:8px;font-family:'Orbitron',monospace;font-size:10px;color:var(--cyan);letter-spacing:2px;text-transform:uppercase;">File Browser</div>
        <div style="display:flex;gap:6px;margin-bottom:8px;">
          <input type="text" id="file-path-input" value="/" style="flex:1;background:var(--bg-deep);border:1px solid var(--border);border-radius:4px;padding:4px 8px;color:var(--text-primary);font-family:'Share Tech Mono',monospace;font-size:11px;" />
          <button class="window-input-btn" onclick="refreshFileList()" style="padding:4px 12px;">Browse</button>
        </div>
        <div id="file-list" style="flex:1;overflow-y:auto;background:var(--bg-deep);border-radius:6px;padding:8px;font-family:'Share Tech Mono',monospace;font-size:11px;">
          <div style="color:var(--text-dim);">Loading files...</div>
        </div>
        <div style="margin-top:6px;font-size:9px;color:var(--text-dim);">Click a directory to navigate, file to select</div>
      </div>`;
      break;

    case 'network':
      bodyContent = `<div id="network-content" style="font-size:12px;color:var(--text-secondary);">
        <div style="margin-bottom:8px;font-family:'Orbitron',monospace;font-size:10px;color:var(--cyan);letter-spacing:2px;text-transform:uppercase;">Network Interfaces</div>
        <div id="network-list" style="display:flex;flex-direction:column;gap:4px;">
          <div style="color:var(--text-dim);">Loading network data...</div>
        </div>
      </div>`;
      break;

    case 'security':
      bodyContent = `<div style="font-size:12px;color:var(--text-secondary);">
        <div style="margin-bottom:8px;font-family:'Orbitron',monospace;font-size:10px;color:var(--cyan);letter-spacing:2px;text-transform:uppercase;">Security Scanner</div>
        <div style="margin-bottom:8px;">
          <div id="security-status" style="display:flex;gap:12px;margin-bottom:8px;">
            <div class="stat-card" style="flex:1;"><div class="stat-num" id="sec-threats" style="font-size:20px;color:var(--success);">0</div><div class="stat-lbl">Threats</div></div>
            <div class="stat-card" style="flex:1;"><div class="stat-num" id="sec-vulns" style="font-size:20px;color:var(--text-dim);">-</div><div class="stat-lbl">Vulnerabilities</div></div>
          </div>
        </div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;">
          <button class="window-input-btn" onclick="executeCommand('Scan the system for security vulnerabilities')">🔍 Quick Scan</button>
          <button class="window-input-btn" style="background:transparent;border:1px solid var(--border);" onclick="executeCommand('Run a full security audit on the system')">🛡 Full Audit</button>
          <button class="window-input-btn" style="background:transparent;border:1px solid var(--border);" onclick="executeCommand('Check dependencies for known vulnerabilities')">📦 Dependencies</button>
        </div>
        <div id="security-log" style="margin-top:8px;font-size:10px;color:var(--text-dim);font-family:'Share Tech Mono',monospace;">Ready to scan</div>
      </div>`;
      break;

    case 'research':
      bodyContent = `<div style="font-size:12px;color:var(--text-secondary);">
        <div style="margin-bottom:8px;font-family:'Orbitron',monospace;font-size:10px;color:var(--cyan);letter-spacing:2px;text-transform:uppercase;">Research</div>
        <div style="margin-bottom:8px;">
          <input type="text" id="research-input" placeholder="Ask anything about technology, science, or code..." style="width:100%;background:var(--bg-deep);border:1px solid var(--border);border-radius:4px;padding:6px 8px;color:var(--text-primary);font-family:'Fira Code',monospace;font-size:11px;" />
        </div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;">
          <button class="window-input-btn" onclick="executeResearch()">🔬 Research</button>
          <button class="window-input-btn" style="background:transparent;border:1px solid var(--border);" onclick="quickResearch('latest AI frameworks and tools 2026')">🤖 AI News</button>
          <button class="window-input-btn" style="background:transparent;border:1px solid var(--border);" onclick="quickResearch('best Python web frameworks for 2026')">🐍 Web Frameworks</button>
          <button class="window-input-btn" style="background:transparent;border:1px solid var(--border);" onclick="quickResearch('cloud computing trends 2026')">☁ Cloud Trends</button>
        </div>
        <div id="research-results" style="margin-top:8px;font-size:10px;color:var(--text-dim);font-family:'Share Tech Mono',monospace;">Enter a query above and click Research</div>
      </div>`;
      break;

    case 'docs':
      bodyContent = `<div style="font-size:12px;color:var(--text-secondary);">
        <div style="margin-bottom:8px;font-family:'Orbitron',monospace;font-size:10px;color:var(--cyan);letter-spacing:2px;text-transform:uppercase;">Documentation Generator</div>
        <div style="margin-bottom:8px;color:var(--text-dim);font-size:11px;">
          Generate project documentation, API references, and README files through the AI Terminal.
        </div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;">
          <button class="window-input-btn" onclick="executeCommand('Generate API documentation for the current project')">📝 API Docs</button>
          <button class="window-input-btn" style="background:transparent;border:1px solid var(--border);" onclick="executeCommand('Create a comprehensive README.md file for this project')">📖 README</button>
          <button class="window-input-btn" style="background:transparent;border:1px solid var(--border);" onclick="executeCommand('Generate docstrings for all Python files in this project')">🐍 Docstrings</button>
        </div>
        <div id="docs-output" style="margin-top:8px;font-size:10px;color:var(--text-dim);font-family:'Share Tech Mono',monospace;">Select a documentation action above</div>
      </div>`;
      break;

    case 'settings':
      bodyContent = `<div id="settings-content" style="font-size:12px;color:var(--text-secondary);">
        <div style="margin-bottom:8px;font-family:'Orbitron',monospace;font-size:10px;color:var(--cyan);letter-spacing:2px;text-transform:uppercase;">System Settings</div>
        <div id="settings-info" style="background:var(--bg-deep);border-radius:6px;padding:10px;font-family:'Share Tech Mono',monospace;font-size:11px;">
          <div style="color:var(--text-dim);">Loading system information...</div>
        </div>
        <div style="margin-top:8px;display:flex;gap:8px;flex-wrap:wrap;">
          <button class="window-input-btn" onclick="refreshSettings()">🔄 Refresh</button>
        </div>
      </div>`;
      break;
  }

  const inputHtml = hasInput ? `
    <div class="window-input-area">
      <button class="window-input-btn chat-toggle" id="chat-mode-btn" onclick="toggleChatMode()" title="Toggle chat mode">💬 Chat</button>
      <button class="window-input-btn mic" id="mic-btn" onclick="toggleListening()" title="Voice input">🎤</button>
      <input type="text" id="win-input-${appName}" placeholder="Chat with JARVIS..." onkeydown="if(event.key==='Enter')handleWindowInput('${appName}')" />
      <button class="window-input-btn" onclick="handleWindowInput('${appName}')">Send</button>
    </div>` : '';

  return `
    <div class="window-titlebar">
      <div class="window-title">
        <span class="window-title-icon">${icon}</span>
        <span>${title}</span>
      </div>
      <div class="window-controls">
        <button class="window-btn minimize" onclick="minimizeWindow('${appName}')" title="Minimize">−</button>
        <button class="window-btn close" onclick="closeWindow('${appName}')" title="Close">✕</button>
      </div>
    </div>
    <div class="window-body">
      ${bodyContent}
    </div>
    ${inputHtml}`;
}

function setupWindowEvents(win, id) {
  const titlebar = win.querySelector('.window-titlebar');
  let isDragging = false;
  let startX, startY, origX, origY;

  const TOPBAR_H = 48;
  const TASKBAR_H = 42;
  const MIN_VISIBLE = 40;

  titlebar.addEventListener('mousedown', (e) => {
    if (e.target.closest('.window-controls')) return;
    isDragging = true;
    startX = e.clientX;
    startY = e.clientY;
    origX = win.offsetLeft;
    origY = win.offsetTop;
    win.style.transition = 'none';
    focusWindow(id);
    e.preventDefault();
  });

  document.addEventListener('mousemove', (e) => {
    if (!isDragging) return;
    const dx = e.clientX - startX;
    const dy = e.clientY - startY;
    const maxY = window.innerHeight - TASKBAR_H - MIN_VISIBLE;
    const minY = TOPBAR_H - MIN_VISIBLE;
    win.style.left = Math.max(0, Math.min(origX + dx, window.innerWidth - 260)) + 'px';
    win.style.top = Math.max(minY, Math.min(origY + dy, maxY)) + 'px';
  });

  document.addEventListener('mouseup', () => {
    if (isDragging) {
      isDragging = false;
      win.style.transition = '';
    }
  });

  // Click to focus
  win.addEventListener('mousedown', (e) => {
    if (e.target.closest('.window-controls')) return;
    focusWindow(id);
  });
}

function focusWindow(id) {
  const win = state.windows[id];
  if (!win || win.minimized) return;

  state.windowZ++;
  win.elem.style.zIndex = state.windowZ;
  win.elem.classList.add('active');
  win.elem.classList.remove('inactive');

  // Deactivate others
  Object.values(state.windows).forEach(w => {
    if (w.id !== id && !w.minimized) {
      w.elem.classList.remove('active');
      w.elem.classList.add('inactive');
    }
  });

  // Update taskbar
  updateTaskbarActive(id);
}

function updateTaskbarActive(activeId) {
  // Wheel handles active state — update wheel highlighting on focus change
  Object.keys(wheelItemElements).forEach(appName => {
    const wins = Object.values(state.windows).filter(w => w.name === appName);
    const isActive = wins.some(w => w.id === activeId);
    // The wheel active state stays on as long as any window is open
    // Focus is shown via the window's own visual state
  });
}function closeWindow(appName) {
  const wins = Object.values(state.windows).filter(w => w.name === appName);
  wins.forEach(w => {
    if (w.elem.parentNode) w.elem.parentNode.removeChild(w.elem);
    delete state.windows[w.id];
  });

  // Update wheel active state
  if (Object.values(state.windows).filter(w => w.name === appName).length === 0) {
    updateWheelActive(appName, false);
  }

  addLog('System', `Closed ${appName}`, 'info');
}

function minimizeWindow(appName) {
  const wins = Object.values(state.windows).filter(w => w.name === appName);
  wins.forEach(w => {
    w.minimized = !w.minimized;
    w.elem.style.display = w.minimized ? 'none' : 'flex';
    // Wheel active indicator stays on (window is still open)
  });
}

function addTaskbarApp(id, appName, icon, title) {
  // Wheel handles app switching — just update active state
  updateWheelActive(appName, true);
}

function handleWindowInput(appName) {
  const input = document.getElementById(`win-input-${appName}`);
  if (!input || !input.value.trim()) return;
  const text = input.value.trim();
  input.value = '';

  if (state.chatMode) {
    sendChatMessage(text);
  } else {
    executeCommand(text);
  }
}

function toggleChatMode() {
  state.chatMode = !state.chatMode;
  const btn = document.getElementById('chat-mode-btn');
  if (btn) {
    btn.classList.toggle('chat-mode', state.chatMode);
    btn.textContent = state.chatMode ? '💬 Chat' : '⚡ Cmd';
  }
  const input = document.querySelector('.window-input-area input');
  if (input) {
    input.placeholder = state.chatMode
      ? 'Chat with JARVIS...'
      : 'Type a command...';
  }
  showToast('JARVIS', state.chatMode ? 'Chat mode (streaming)' : 'Command mode (CEO)', 'info', 1500);
}

function addWindowMessage(winId, text, type, isThinking = false) {
  const win = state.windows[winId];
  if (!win) return;

  const msgsContainer = win.elem.querySelector('.window-messages');
  if (!msgsContainer) return;

  // Remove thinking indicator if present
  if (!isThinking) {
    const thinking = msgsContainer.querySelector('.thinking-msg');
    if (thinking) thinking.remove();
  }

  const div = document.createElement('div');
  div.className = `window-msg ${type}${isThinking ? ' thinking-msg' : ''}`;
  const time = new Date().toLocaleTimeString('en-US', { hour12: false });
  div.innerHTML = `<div>${text}</div><div class="msg-time">${isThinking ? '...' : time}</div>`;
  msgsContainer.appendChild(div);
  msgsContainer.scrollTop = msgsContainer.scrollHeight;

  // TTS
  if (type === 'ai' && !isThinking && state.ttsEnabled) {
    speakText(text);
  }
}

// ============ STREAMING HANDLER ============
function handleStream(msg) {
  if (!msg || !msg.token && !msg.done) return;

  const termWin = state.streamTerminalId
    ? state.windows[state.streamTerminalId]
    : Object.values(state.windows).find(w => w.name === 'terminal');

  if (!termWin) return;

  const msgsContainer = termWin.elem.querySelector('.window-messages');
  if (!msgsContainer) return;

  if (msg.done) {
    // Streaming complete
    state.processing = false;
    state.streamingMessage = null;
    state.streamTerminalId = null;
    setJarvisStatus('STANDBY');

    // Remove streaming cursor
    const cursors = msgsContainer.querySelectorAll('.stream-cursor');
    cursors.forEach(c => c.remove());

    // Update the final message's time
    const finalMsg = msgsContainer.querySelector('.window-msg.streaming');
    if (finalMsg) {
      finalMsg.classList.remove('streaming');
      const time = new Date().toLocaleTimeString('en-US', { hour12: false });
      const timeEl = finalMsg.querySelector('.msg-time');
      if (timeEl) timeEl.textContent = time;
    }

    return;
  }

  // Get or create streaming message element
  let streamMsg = state.streamingMessage;

  if (!streamMsg) {
    // First token — create new message
    const div = document.createElement('div');
    div.className = 'window-msg ai streaming';
    div.innerHTML = `<div class="stream-content"></div><div class="msg-time">streaming</div>`;
    msgsContainer.appendChild(div);
    msgsContainer.scrollTop = msgsContainer.scrollHeight;
    state.streamingMessage = div;
    streamMsg = div;
    state.streamingBuffer = '';
  }

  // Append token
  state.streamingBuffer += msg.token;
  const contentEl = streamMsg.querySelector('.stream-content');
  if (contentEl) {
    contentEl.textContent = state.streamingBuffer;
    // Auto-scroll
    msgsContainer.scrollTop = msgsContainer.scrollHeight;
  }

  // Show processing status
  setJarvisStatus('PROCESSING');
  state.processing = true;
}

// ============ CHAT MESSAGE ============
function sendChatMessage(text) {
  if (!text || !state.connected) return;

  // Open or focus terminal window
  let termWin = Object.values(state.windows).find(w => w.name === 'terminal');
  if (termWin) {
    focusWindow(termWin.id);
    addWindowMessage(termWin.id, text, 'user');
  } else {
    termWin = openWindow('terminal', { icon: '💻', title: 'AI Terminal', width: 500, height: 360 });
    setTimeout(() => addWindowMessage(termWin.id, text, 'user'), 100);
  }

  // Store terminal id for streaming
  state.streamTerminalId = termWin.id;

  // Send chat message via WebSocket (streaming)
  sendWS({ type: 'chat', message: text });

  // JARVIS visual feedback
  setJarvisStatus('PROCESSING');
  state.processing = true;

  addLog('User', text, 'info');

  // Save to command history
  state.commandHistory.push({ text, timestamp: Date.now() });
  if (state.commandHistory.length > 50) state.commandHistory.shift();
}

// ============ CONVERSATION HISTORY ============
function loadConversationHistory() {
  if (!state.connected) return;
  sendWS({ type: 'get_history' });
}

function displayConversationHistory(turns) {
  if (!turns || turns.length === 0) return;

  const termWin = Object.values(state.windows).find(w => w.name === 'terminal');
  if (!termWin) return;

  const msgsContainer = termWin.elem.querySelector('.window-messages');
  if (!msgsContainer) return;

  // Remove old history section if present
  const oldHistory = msgsContainer.querySelector('.conversation-history');
  if (oldHistory) oldHistory.remove();

  const historyDiv = document.createElement('div');
  historyDiv.className = 'conversation-history';

  let historyHtml = '<div class="history-header">📋 Conversation History</div>';

  turns.forEach((turn, i) => {
    if (turn.user) {
      historyHtml += `<div class="history-turn user">
        <span class="history-label">You:</span>
        <span class="history-text">${escapeHtml(turn.user.substring(0, 120))}</span>
      </div>`;
    }
    if (turn.response && turn.response.summary) {
      const summary = turn.response.summary.substring(0, 150);
      historyHtml += `<div class="history-turn ai">
        <span class="history-label">JARVIS:</span>
        <span class="history-text">${escapeHtml(summary)}</span>
      </div>`;
    }
    if (i < turns.length - 1) {
      historyHtml += `<div class="history-separator"></div>`;
    }
  });

  historyDiv.innerHTML = historyHtml;
  msgsContainer.appendChild(historyDiv);
  msgsContainer.scrollTop = msgsContainer.scrollHeight;
}

// ============ RESULT HANDLING ============
function handleResult(data) {
  if (!data) return;

  // Update terminal with result
  const termWin = Object.values(state.windows).find(w => w.name === 'terminal');
  if (termWin) {
    // Remove thinking message
    const thinking = termWin.elem.querySelector('.thinking-msg');
    if (thinking) thinking.remove();

    let resultText = data.summary || `Completed ${data.completed_count || 0}/${data.task_count || 0} tasks`;
    if (data.agents_used && data.agents_used.length > 0) {
      resultText += `\n\nAgents: ${data.agents_used.join(', ')}`;
    }
    addWindowMessage(termWin.id, resultText, 'ai');
  }

  // Update stats
  if (DOM.taskCount) {
    const current = parseInt(DOM.taskCount.textContent) || 0;
    DOM.taskCount.textContent = current + (data.completed_count || 1);
  }

  // Update turn count (multi-turn tracking)
  if (data._turn_count) {
    state.turnCount = data._turn_count;
  }
  if (data._session_id) {
    state.sessionId = data._session_id;
  }

  // Update proactive suggestions
  if (data._suggestions && data._suggestions.length > 0) {
    updateSuggestions(data._suggestions);
  }

  // JARVIS visual feedback
  state.processing = false;
  setJarvisStatus('STANDBY');

  addLog('JARVIS', data.summary || 'Command executed', data.success ? 'success' : 'warning');
}

// ============ PROACTIVE SUGGESTIONS ============
function updateSuggestions(suggestions) {
  if (!suggestions || suggestions.length === 0) return;
  state.suggestions = suggestions;

  // Render suggestion chips
  const suggestionsContainer = document.getElementById('suggestion-chips');
  if (!suggestionsContainer) return;

  suggestionsContainer.innerHTML = '';
  const maxChips = 4;
  const chipsToShow = suggestions.slice(0, maxChips);

  chipsToShow.forEach((suggestion, i) => {
    const chip = document.createElement('button');
    chip.className = 'suggestion-chip';
    chip.style.animationDelay = (i * 0.05) + 's';
    chip.innerHTML = suggestion.label || suggestion.action || '';
    chip.title = suggestion.action || '';
    chip.addEventListener('click', () => {
      executeCommand(suggestion.action);
    });
    suggestionsContainer.appendChild(chip);
  });

  // Animate container in
  suggestionsContainer.classList.remove('visible');
  void suggestionsContainer.offsetWidth;
  suggestionsContainer.classList.add('visible');
}

// Also show suggestions in the terminal window
function showSuggestionsInTerminal(termWin, suggestions) {
  if (!termWin || !suggestions || suggestions.length === 0) return;
  const msgsContainer = termWin.elem.querySelector('.window-messages');
  if (!msgsContainer) return;

  // Remove old suggestion prompts
  const oldPrompts = msgsContainer.querySelectorAll('.suggestion-prompt');
  oldPrompts.forEach(p => p.remove());

  // Only show if conversation has history
  if (state.turnCount > 0) {
    const promptDiv = document.createElement('div');
    promptDiv.className = 'suggestion-prompt';
    promptDiv.innerHTML = `
      <div class="suggestion-prompt-label">💡 Suggestions</div>
      <div class="suggestion-prompt-chips">
        ${suggestions.slice(0, 3).map(s =>
          `<button class="suggestion-chip mini" onclick="executeCommand('${s.action.replace(/'/g, "\\'")}')">${s.label || s.action}</button>`
        ).join('')}
      </div>
    `;
    msgsContainer.appendChild(promptDiv);
    msgsContainer.scrollTop = msgsContainer.scrollHeight;
  }
}

// ============ UI UPDATES ============
function updateAgentDisplay(agents) {
  if (!agents) return;
  const count = agents.available_agents || agents.total_agents || 0;
  if (DOM.agentCount) DOM.agentCount.textContent = count;

  // Update agent detail window if open
  const agentWin = Object.values(state.windows).find(w => w.name === 'agents');
  if (agentWin) {
    const list = agentWin.elem.querySelector('#agent-list');
    if (list) {
      const categories = agents.by_category || {};
      if (Object.keys(categories).length === 0) {
        list.innerHTML = `<div style="color:var(--text-dim);">${count} registered agents</div>`;
      } else {
        list.innerHTML = Object.entries(categories).map(([cat, cnt]) =>
          `<div style="display:flex;justify-content:space-between;padding:6px 10px;background:var(--bg-deep);border-radius:6px;border:1px solid var(--border);">
            <span style="text-transform:capitalize;">${cat}</span>
            <span style="color:var(--cyan);font-family:'Orbitron',monospace;">${cnt}</span>
          </div>`
        ).join('');
      }
    }
  }

  // Update monitor window
  const monWin = Object.values(state.windows).find(w => w.name === 'monitor');
  if (monWin) {
    const el = monWin.elem.querySelector('#m-agents');
    if (el) el.textContent = count;
  }
}

function updateSystemStats(status) {
  if (!status) return;
  if (DOM.taskCount) DOM.taskCount.textContent = status.total_task_count || 0;

  // Update monitor window
  const monWin = Object.values(state.windows).find(w => w.name === 'monitor');
  if (monWin) {
    const cpuEl = monWin.elem.querySelector('#m-cpu');
    const memEl = monWin.elem.querySelector('#m-mem');
    const taskEl = monWin.elem.querySelector('#m-tasks');
    if (cpuEl) cpuEl.textContent = (status.cpu_usage || 0) + '%';
    if (memEl) memEl.textContent = (status.memory_usage || 0) + '%';
    if (taskEl) taskEl.textContent = status.total_task_count || 0;
  }
}

function updatePhaseDisplay(phase) {
  // Phase updates shown in log
  addLog('Phase', phase || 'idle', 'info');
}

// ============ LEFT EDGE SIDEBAR (Dock-style app launcher) ============
const SIDEBAR_APPS = [
  { name: 'terminal', icon: '💻', label: 'Terminal' },
  { name: 'files', icon: '📁', label: 'Files' },
  { name: 'agents', icon: '🤖', label: 'Agents' },
  { name: 'monitor', icon: '📊', label: 'Monitor' },
  { name: 'network', icon: '🌐', label: 'Network' },
  { name: 'security', icon: '🛡️', label: 'Security' },
  { name: 'research', icon: '🔬', label: 'Research' },
  { name: 'docs', icon: '📝', label: 'Docs' },
  { name: 'settings', icon: '⚙', label: 'Settings' },
];

let wheelItemElements = {};

function initLeftWheel() {
  const container = DOM.wheelItems;
  if (!container) return;

  // Clear container
  container.innerHTML = '';
  wheelItemElements = {};

  // Build sidebar items as a vertical list
  SIDEBAR_APPS.forEach((app, i) => {
    const item = document.createElement('div');
    item.className = 'wheel-item';
    item.dataset.app = app.name;
    item.style.transitionDelay = (i * 0.03) + 's';

    item.innerHTML = `
      <div class="wheel-item-icon">${app.icon}</div>
      <div class="wheel-item-label">${app.label}</div>
    `;

    item.addEventListener('click', (e) => {
      e.stopPropagation();
      launchApp(app.name);
    });

    container.appendChild(item);
    wheelItemElements[app.name] = item;
  });

  // Wire hub click to start menu
  if (DOM.wheelHub) {
    DOM.wheelHub.addEventListener('click', (e) => {
      e.stopPropagation();
      toggleStartMenu();
    });
  }

  // Close start menu on click outside sidebar or start menu
  document.addEventListener('click', (e) => {
    if (!e.target.closest('.left-wheel') && !e.target.closest('.start-menu')) {
      closeStartMenu();
    }
  });

  // Sidebar hover sound (mouseenter with debounced cooldown)
  const sidebarEl = document.getElementById('left-wheel');
  let hoverSoundCooldown = false;
  if (sidebarEl) {
    sidebarEl.addEventListener('mouseenter', () => {
      if (hoverSoundCooldown) return;
      hoverSoundCooldown = true;
      playWheelHoverSound();
      setTimeout(() => { hoverSoundCooldown = false; }, 500);
    });
  }

  addLog('System', 'Edge sidebar initialized', 'success');
}

function updateWheelActive(appName, isActive) {
  const item = wheelItemElements[appName];
  if (!item) return;
  if (isActive) {
    item.classList.add('active');
  } else {
    item.classList.remove('active');
  }
}

function launchApp(appName) {
  // If already open, restore
  const existing = Object.values(state.windows).find(w => w.name === appName);
  if (existing) {
    if (existing.minimized) {
      existing.minimized = false;
      existing.elem.style.display = 'flex';
    }
    focusWindow(existing.id);
    return;
  }

  const appConfigs = {
    terminal: { icon: '💻', title: 'AI Terminal', width: 520, height: 380 },
    files: { icon: '📁', title: 'File Browser', width: 460, height: 340 },
    agents: { icon: '🤖', title: 'Agent Dashboard', width: 440, height: 320 },
    monitor: { icon: '📊', title: 'System Monitor', width: 400, height: 300 },
    network: { icon: '🌐', title: 'Network', width: 440, height: 280 },
    security: { icon: '🛡️', title: 'Security Scanner', width: 420, height: 300 },
    research: { icon: '🔬', title: 'Research', width: 440, height: 300 },
    docs: { icon: '📝', title: 'Documentation', width: 420, height: 280 },
    settings: { icon: '⚙', title: 'Settings', width: 400, height: 280 },
  };

  const config = appConfigs[appName] || { icon: '📄', title: appName, width: 400, height: 300 };
  openWindow(appName, config);

  // Close start menu if open
  closeStartMenu();

  // Pulse the sidebar briefly to show the app launched
  const sidebar = document.getElementById('left-wheel');
  if (sidebar) {
    sidebar.classList.add('expanded');
    setTimeout(() => sidebar.classList.remove('expanded'), 1200);
  }

  // Show Stark Industries splash screen
  showStarkSplash();

  // Play Iron Man suit-up sound when opening Security
  if (appName === 'security') {
    setTimeout(playSuitUpSound, 100);
  }

  // Fetch data for certain apps
  if (appName === 'agents' || appName === 'monitor') {
    setTimeout(() => sendWS({ type: 'status' }), 200);
  }

  // Auto-refresh file browser and network on open
  if (appName === 'files') {
    setTimeout(refreshFileList, 300);
  }
  if (appName === 'network' && lastTelemetryData) {
    setTimeout(() => updateNetworkDisplay(lastTelemetryData), 300);
  }
  if (appName === 'settings' && lastTelemetryData) {
    setTimeout(() => refreshSettings(lastTelemetryData), 300);
  }
}

// ============ START MENU ============
function setupStartMenu() {
  // Start app items
  $$('.start-app').forEach(el => {
    el.addEventListener('click', () => {
      const app = el.dataset.app;
      if (app === 'settings') {
        launchApp('settings');
      } else if (app) {
        launchApp(app);
      }
    });
  });

  // Shutdown
  const shutdownBtn = document.getElementById('start-shutdown');
  if (shutdownBtn) {
    shutdownBtn.addEventListener('click', () => {
      if (confirm('Shutdown AIOS Desktop?')) {
        closeStartMenu();
        addLog('System', 'Shutting down...', 'warning');
        setTimeout(() => {
          document.body.innerHTML = '<div style="display:flex;align-items:center;justify-content:center;height:100vh;background:#06060d;color:#00f0ff;font-family:Orbitron,monospace;font-size:24px;letter-spacing:4px;">AIOS — Goodbye</div>';
        }, 1000);
      }
    });
  }

  // Close on click outside
  document.addEventListener('click', (e) => {
    if (!e.target.closest('.start-menu') && !e.target.closest('.wheel-hub') && !e.target.closest('.left-wheel')) {
      closeStartMenu();
    }
  });
}

function toggleStartMenu() {
  DOM.startMenu.classList.toggle('open');
}

function closeStartMenu() {
  DOM.startMenu.classList.remove('open');
}



// ============ TTS / STT ============
function ensureTerminalOpen() {
  let termWin = Object.values(state.windows).find(w => w.name === 'terminal');
  if (!termWin) {
    termWin = openWindow('terminal', { icon: '💻', title: 'AI Terminal', width: 520, height: 380 });
  }
  return termWin;
}

function selectVoicePreset(preset) {
  state.ttsPreset = preset;
  // Update UI
  $$('.voice-preset').forEach(el => {
    el.classList.toggle('active', el.dataset.preset === preset);
  });
  addLog('JARVIS', `Voice preset: ${preset.toUpperCase()}`, 'info');
}

function toggleTTS() {
  state.ttsEnabled = !state.ttsEnabled;
  const icon = document.getElementById('voice-icon');
  const btn = document.getElementById('voice-toggle');
  if (icon) icon.textContent = state.ttsEnabled ? '🔊' : '🔇';
  if (btn) btn.classList.toggle('muted', !state.ttsEnabled);
  // Sync quick action icon
  const quickIcon = document.getElementById('quick-voice-icon');
  if (quickIcon) quickIcon.textContent = state.ttsEnabled ? '🔊' : '🔇';
  addLog('JARVIS', state.ttsEnabled ? 'Voice enabled' : 'Voice muted', 'info');
}

function speakText(text) {
  if (!window.speechSynthesis || !state.ttsEnabled) return;
  window.speechSynthesis.cancel();

  // Clean text for speech
  const cleanText = text
    .replace(/[•●✅❌⚠️✗✕📋🔄⏳🔍🔒🔑🗄🎤💻📊🎨🌐📦📝💾🔧⚙🚀📁🤖🛡️🔬⬛🧠🔲]/g, '')
    .replace(/\s+/g, ' ')
    .trim();

  if (!cleanText) return;

  const utterance = new SpeechSynthesisUtterance(cleanText);

  // Apply preset settings
  const presets = {
    jarvis: { rate: 0.85, pitch: 0.65, voice_pref: ['Google UK', 'Microsoft David', 'Google US English'] },
    friday: { rate: 0.95, pitch: 1.1, voice_pref: ['Google US English', 'Microsoft Zira'] },
    natural: { rate: 1.0, pitch: 1.0, voice_pref: [] },
    enhanced: { rate: 0.9, pitch: 0.75, voice_pref: ['Google UK', 'Microsoft David', 'Google US English'] },
  };

  const preset = presets[state.ttsPreset] || presets.jarvis;
  utterance.rate = preset.rate;
  utterance.pitch = preset.pitch;
  utterance.volume = 1.0;

  // Try to find preferred voice
  const voices = window.speechSynthesis.getVoices();
  for (const pref of preset.voice_pref) {
    const voice = voices.find(v => v.name.includes(pref));
    if (voice) {
      utterance.voice = voice;
      break;
    }
  }

  // Set JARVIS status to speaking
  setJarvisStatus('SPEAKING');

  utterance.onend = () => {
    if (!state.processing) {
      setJarvisStatus('STANDBY');
    }
  };

  utterance.onerror = () => {
    if (!state.processing) {
      setJarvisStatus('STANDBY');
    }
  };

  window.speechSynthesis.speak(utterance);
}

function toggleListening() {
  if (!('webkitSpeechRecognition' in window || 'SpeechRecognition' in window)) {
    addLog('System', 'Speech recognition not supported', 'error');
    return;
  }

  if (state.listening) {
    stopListening();
    return;
  }

  // Ensure terminal is open so there's somewhere to put the transcript
  ensureTerminalOpen();
  startListening();
}

function startListening() {
  const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SpeechRecognition) return;

  const recognition = new SpeechRecognition();
  state.recognition = recognition;
  recognition.continuous = false;
  recognition.interimResults = true;
  recognition.lang = 'en-US';

  recognition.onresult = (event) => {
    let transcript = '';
    for (let i = event.resultIndex; i < event.results.length; i++) {
      transcript += event.results[i][0].transcript;
    }
    // Find active terminal input
    const termWin = Object.values(state.windows).find(w => w.name === 'terminal');
    if (termWin) {
      const input = termWin.elem.querySelector('.window-input-area input');
      if (input) input.value = transcript;
    }
  };

  recognition.onend = () => {
    state.listening = false;
    const mic = document.getElementById('mic-btn');
    if (mic) mic.classList.remove('listening');
    addLog('System', 'Speech ended', 'info');
    // Auto-send if we got input
    const termWin = Object.values(state.windows).find(w => w.name === 'terminal');
    if (termWin) {
      const input = termWin.elem.querySelector('.window-input-area input');
      if (input && input.value.trim()) {
        executeCommand(input.value.trim());
        input.value = '';
      }
    }
  };

  recognition.onerror = (event) => {
    state.listening = false;
    const mic = document.getElementById('mic-btn');
    if (mic) mic.classList.remove('listening');
    addLog('System', `Speech: ${event.error}`, 'warning');
  };

  state.listening = true;
  const mic = document.getElementById('mic-btn');
  if (mic) mic.classList.add('listening');
  addLog('System', 'Listening...', 'info');
  recognition.start();
}

function stopListening() {
  if (state.recognition) {
    state.recognition.stop();
    state.recognition = null;
  }
  state.listening = false;
  const mic = document.getElementById('mic-btn');
  if (mic) mic.classList.remove('listening');
}

// ============ DESKTOP SHORTCUT ICONS ============
const DESKTOP_APPS = [
  { name: 'terminal', icon: '💻', label: 'Terminal' },
  { name: 'files', icon: '📁', label: 'Files' },
  { name: 'agents', icon: '🤖', label: 'Agents' },
  { name: 'monitor', icon: '📊', label: 'Monitor' },
  { name: 'security', icon: '🛡️', label: 'Security' },
  { name: 'research', icon: '🔬', label: 'Research' },
  { name: 'docs', icon: '📝', label: 'Docs' },
];

function initDesktopIcons() {
  if (!DOM.desktopIcons) return;
  DOM.desktopIcons.innerHTML = '';

  DESKTOP_APPS.forEach((app, i) => {
    const icon = document.createElement('div');
    icon.className = 'desktop-icon';
    icon.dataset.app = app.name;
    icon.style.animationDelay = (i * 0.05) + 's';
    icon.innerHTML = `
      <div class="desktop-icon-icon">${app.icon}</div>
      <div class="desktop-icon-label">${app.label}</div>
    `;
    icon.addEventListener('click', () => launchApp(app.name));
    DOM.desktopIcons.appendChild(icon);
  });
}

// ============ SIDEBAR FILE EXPLORER (Quick directory nav) ============
let sidebarFePath = '/';
let sidebarFeItems = [];
let sidebarFeRefreshTimer = null;

function initSidebarFileExplorer() {
  const container = document.getElementById('sidebar-file-explorer');
  if (!container) return;

  // Refresh button
  const refreshBtn = document.getElementById('sidebar-fe-refresh');
  if (refreshBtn) {
    refreshBtn.addEventListener('click', (e) => {
      e.stopPropagation();
      refreshSidebarFileExplorer();
    });
  }

  // Auto-refresh when sidebar is hovered (fetch on first hover)
  const sidebar = document.getElementById('left-wheel');
  if (sidebar) {
    let fetchedOnHover = false;
    sidebar.addEventListener('mouseenter', () => {
      if (!fetchedOnHover) {
        fetchedOnHover = true;
        refreshSidebarFileExplorer();
      }
    });

    // Also refresh when sidebar is toggled via keyboard/click
    const observer = new MutationObserver(() => {
      if (sidebar.classList.contains('expanded') && !fetchedOnHover) {
        fetchedOnHover = true;
        refreshSidebarFileExplorer();
      }
    });
    observer.observe(sidebar, { attributes: true, attributeFilter: ['class'] });
  }

  addLog('System', 'Sidebar file explorer initialized', 'success');
}

function refreshSidebarFileExplorer() {
  const itemsContainer = document.getElementById('sidebar-fe-items');
  const pathEl = document.getElementById('sidebar-fe-path');
  if (!itemsContainer || !pathEl) return;

  // Show loading state
  itemsContainer.innerHTML = '<div class="sidebar-fe-loading">⟳ Loading…</div>';

  fetch('/api/files?path=' + encodeURIComponent(sidebarFePath))
    .then(res => res.json())
    .then(data => {
      if (data.error) {
        itemsContainer.innerHTML = '<div class="sidebar-fe-loading" style="color:var(--error);">⚠ Error</div>';
        return;
      }

      pathEl.textContent = data.path || sidebarFePath;
      const items = data.items || [];
      sidebarFeItems = items;
      renderSidebarFeItems(items, data.path || sidebarFePath);
    })
    .catch(() => {
      itemsContainer.innerHTML = '<div class="sidebar-fe-loading" style="color:var(--warning);">⚠ Offline</div>';
    });
}

function renderSidebarFeItems(items, currentPath) {
  const container = document.getElementById('sidebar-fe-items');
  if (!container) return;

  // Limit items shown in sidebar (compact view)
  const MAX_VISIBLE = 10;
  let html = '';

  // Parent directory link (if not at root)
  if (currentPath && currentPath !== '/') {
    const parentPath = currentPath.replace(/\/+$/, '').split('/').slice(0, -1).join('/') || '/';
    html += `<div class="sidebar-fe-item fe-parent" data-path="${encodeURIComponent(parentPath)}">
      <span class="fe-icon">⬆</span>
      <span class="fe-name">.. (parent)</span>
    </div>`;
  }

  // Directories first (up to MAX_VISIBLE)
  const dirs = items.filter(i => i.is_dir).slice(0, MAX_VISIBLE);
  dirs.forEach(item => {
    html += `<div class="sidebar-fe-item fe-dir" data-path="${encodeURIComponent(item.path || item.name)}">
      <span class="fe-icon">📁</span>
      <span class="fe-name">${escapeHtml(item.name)}</span>
    </div>`;
  });

  // If there are more directories than MAX_VISIBLE, show count
  const totalDirs = items.filter(i => i.is_dir).length;
  if (totalDirs > MAX_VISIBLE) {
    html += `<div class="sidebar-fe-loading" style="font-size:7px;padding:2px 8px;">+${totalDirs - MAX_VISIBLE} more directories</div>`;
  }

  // Show a few files too (up to 3)
  const files = items.filter(i => !i.is_dir).slice(0, 3);
  files.forEach(item => {
    html += `<div class="sidebar-fe-item" data-path="${encodeURIComponent(item.path || item.name)}" data-file="1">
      <span class="fe-icon">📄</span>
      <span class="fe-name">${escapeHtml(item.name)}</span>
      <span class="fe-size">${formatBytes(item.size)}</span>
    </div>`;
  });

  // If no items at all
  if (items.length === 0) {
    html = '<div class="sidebar-fe-loading">📂 Empty directory</div>';
  }

  container.innerHTML = html;

  // Attach click handlers
  container.querySelectorAll('.sidebar-fe-item').forEach(el => {
    el.addEventListener('click', (e) => {
      e.stopPropagation();
      const rawPath = el.dataset.path;
      if (!rawPath) return;
      const path = decodeURIComponent(rawPath);

      if (el.classList.contains('fe-dir') || el.classList.contains('fe-parent')) {
        // Navigate into directory
        sidebarFePath = path;
        refreshSidebarFileExplorer();
      } else if (el.dataset.file) {
        // Click on file — open in file browser or show info
        showToast('Explorer', `📄 ${el.querySelector('.fe-name')?.textContent || ''}`, 'info', 2000);
        // Also send as quick command
        executeCommand(`Inspect file: ${path}`);
      }
    });
  });
}

function escapeHtml(str) {
  if (!str) return '';
  const div = document.createElement('div');
  div.textContent = str;
  return div.innerHTML;
}

// ============ FILE BROWSER (Real OS directory listing) ============
function refreshFileList() {
  const pathInput = document.getElementById('file-path-input');
  const listEl = document.getElementById('file-list');
  if (!pathInput || !listEl) return;

  const path = pathInput.value.trim() || '/';
  listEl.innerHTML = '<div style="color:var(--text-dim);">Reading directory...</div>';

  fetch('/api/files?path=' + encodeURIComponent(path))
    .then(res => res.json())
    .then(data => {
      if (data.error) {
        listEl.innerHTML = '<div style="color:var(--error);padding:8px;">⚠ ' + data.error + '</div>';
        return;
      }

      const items = data.items || [];
      let html = `<div style="display:flex;justify-content:space-between;padding:4px 8px;background:rgba(0,240,255,0.04);border-radius:4px;margin-bottom:4px;color:var(--cyan);font-size:10px;">
        <span>📁 <span id="file-current-path">${data.path || path}</span></span>
        <span style="color:var(--text-dim);">${data.count || items.length} items</span>
      </div>`;

      // Parent directory link
      if (path !== '/') {
        const parentPath = path.replace(/\/+$/, '').split('/').slice(0, -1).join('/') || '/';
        html += `<div onclick="navigateFileSystem('${parentPath.replace(/'/g, "\\'")}')" style="display:flex;align-items:center;gap:6px;padding:4px 8px;cursor:pointer;border-radius:4px;color:var(--text-dim);font-size:10px;" onmouseenter="this.style.background='rgba(0,240,255,0.08)'" onmouseleave="this.style.background=''">
          <span>⬆️</span><span>.. (parent directory)</span>
        </div>`;
      }

      // Directory listing
      items.forEach(item => {
        const icon = item.is_dir ? '📁' : '📄';
        const color = item.is_dir ? 'var(--cyan)' : 'var(--text-secondary)';
        const size = item.is_dir ? '' : `<span style="color:var(--text-dim);font-size:9px;margin-left:8px;">${formatBytes(item.size)}</span>`;
        const modified = item.modified ? new Date(item.modified * 1000).toLocaleDateString('en-US', { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' }) : '';

        if (item.is_dir) {
          html += `<div onclick="navigateFileSystem('${item.path.replace(/'/g, "\\'")}')" style="display:flex;align-items:center;gap:6px;padding:4px 8px;cursor:pointer;border-radius:4px;" onmouseenter="this.style.background='rgba(0,240,255,0.08)'" onmouseleave="this.style.background=''">
            <span>📁</span>
            <span style="color:var(--cyan);">${item.name}</span>
            <span style="color:var(--text-dim);font-size:9px;margin-left:8px;">— ${modified}</span>
          </div>`;
        } else {
          html += `<div style="display:flex;align-items:center;gap:6px;padding:4px 8px;border-radius:4px;">
            <span>📄</span>
            <span style="color:var(--text-secondary);">${item.name}</span>
            <span style="color:var(--text-dim);font-size:9px;margin-left:8px;">${formatBytes(item.size)}</span>
            <span style="color:var(--text-dim);font-size:9px;margin-left:auto;">${modified}</span>
          </div>`;
        }
      });

      // If empty directory
      if (items.length === 0) {
        html += '<div style="color:var(--text-dim);padding:16px;text-align:center;font-size:10px;">📂 Empty directory</div>';
      }

      listEl.innerHTML = html;
    })
    .catch(err => {
      listEl.innerHTML = '<div style="color:var(--error);padding:8px;">⚠ Error: ' + err.message + '</div>';
    });
}

function navigateFileSystem(path) {
  const input = document.getElementById('file-path-input');
  if (input) {
    input.value = path;
    refreshFileList();
  }
}

// ============ NETWORK MONITOR (Reads from passed telemetry data, no extra fetch) ============
function updateNetworkDisplay(telemetryData) {
  const list = document.getElementById('network-list');
  if (!list) return;

  if (!telemetryData || !telemetryData.network || telemetryData.network.length === 0) {
    list.innerHTML = '<div style="color:var(--text-dim);">No network interfaces found</div>';
    return;
  }

  list.innerHTML = telemetryData.network.map(iface => {
    const rxFormatted = formatBytes(iface.rx_bytes || 0);
    const txFormatted = formatBytes(iface.tx_bytes || 0);
    const state = (iface.rx_bytes > 0 || iface.tx_bytes > 0) ? 'UP' : 'DOWN';
    const stateColor = state === 'UP' ? 'var(--success)' : 'var(--error)';

    return `<div style="display:flex;justify-content:space-between;padding:6px 10px;background:var(--bg-deep);border-radius:6px;border:1px solid var(--border);margin-bottom:4px;">
      <div style="display:flex;align-items:center;gap:6px;">
        <span>🌐</span>
        <span style="color:var(--text-primary);">${iface.name}</span>
        <span style="color:${stateColor};font-size:8px;">● ${state}</span>
      </div>
      <div style="display:flex;gap:12px;font-size:10px;">
        <span style="color:var(--cyan);">⬇ ${rxFormatted}</span>
        <span style="color:var(--blue);">⬆ ${txFormatted}</span>
      </div>
    </div>`;
  }).join('');

  list.innerHTML += '<div style="margin-top:6px;font-size:9px;color:var(--text-dim);text-align:center;">Auto-refreshes every 5s</div>';
}

function formatBytes(bytes) {
  if (!bytes || bytes === 0) return '0 B';
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  const i = Math.floor(Math.log(bytes) / Math.log(1024));
  return (bytes / Math.pow(1024, i)).toFixed(1) + ' ' + units[i];
}

// ============ RESEARCH ============
function executeResearch() {
  const input = document.getElementById('research-input');
  if (!input || !input.value.trim()) {
    showToast('Research', 'Please enter a query', 'warning');
    return;
  }
  const query = input.value.trim();
  const resultEl = document.getElementById('research-results');
  if (resultEl) {
    resultEl.innerHTML = '<div style="color:var(--cyan);">⏳ Researching "' + query + '"...</div>';
  }
  executeCommand('Research: ' + query);
  input.value = '';
}

function quickResearch(query) {
  const resultEl = document.getElementById('research-results');
  if (resultEl) {
    resultEl.innerHTML = '<div style="color:var(--cyan);">⏳ Researching "' + query + '"...</div>';
  }
  executeCommand('Research: ' + query);
}

// ============ SETTINGS (Reads from passed telemetry data, no extra fetch) ============
function refreshSettings(telemetryData) {
  const info = document.getElementById('settings-info');
  if (!info) return;

  const data = telemetryData || {};

  info.innerHTML = `
    <div style="display:grid;grid-template-columns:auto 1fr;gap:4px 12px;">
      <span style="color:var(--cyan);">Hostname</span>
      <span style="color:var(--text-primary);">${data.hostname || 'Unknown'}</span>
      <span style="color:var(--cyan);">Platform</span>
      <span style="color:var(--text-primary);">${data.platform || 'Unknown'}</span>
      <span style="color:var(--cyan);">Uptime</span>
      <span style="color:var(--text-primary);">${data.uptime || 'Unknown'}</span>
      <span style="color:var(--cyan);">CPU</span>
      <span style="color:var(--text-primary);">${data.cpu || 0}%</span>
      <span style="color:var(--cyan);">Memory</span>
      <span style="color:var(--text-primary);">${data.memory || 0}%</span>
      <span style="color:var(--cyan);">Disk</span>
      <span style="color:var(--text-primary);">${data.disk || 0}%</span>
      <span style="color:var(--cyan);">Terminal</span>
      <span style="color:var(--text-primary);">AIOS Desktop v1.0.0</span>
      <span style="color:var(--cyan);">Theme</span>
      <span style="color:var(--text-primary);">J.A.R.V.I.S. Dark</span>
    </div>
  `;
}

// Update app windows using already-fetched telemetry data (no extra API calls)
function updateAllAppWindows(telemetryData) {
  // Update file browser if open and showing initial placeholder
  const filesWin = Object.values(state.windows).find(w => w.name === 'files');
  if (filesWin) {
    const list = filesWin.elem.querySelector('#file-list');
    if (list && list.innerHTML.includes('Loading files...')) {
      refreshFileList();
    }
  }

  // Update network (reuses passed telemetry data)
  updateNetworkDisplay(telemetryData);

  // Update settings (reuses passed telemetry data)
  refreshSettings(telemetryData);
}

// ============ NOTIFICATION TOASTS ============
let toastId = 0;

function showToast(title, message, level = 'info', duration = 3500) {
  if (!DOM.toastContainer) return;

  const id = toastId++;
  const icons = { info: 'ℹ️', success: '✅', warning: '⚠️', error: '❌' };
  const icon = icons[level] || 'ℹ️';

  const toast = document.createElement('div');
  toast.className = `toast ${level}`;
  toast.id = `toast-${id}`;
  toast.innerHTML = `
    <div class="toast-icon">${icon}</div>
    <div class="toast-content">
      <div class="toast-title">${title}</div>
      <div class="toast-message">${message}</div>
    </div>
    <button class="toast-close" onclick="dismissToast(${id})">✕</button>
  `;

  DOM.toastContainer.appendChild(toast);

  // Auto-remove after duration
  setTimeout(() => dismissToast(id), duration);
}

function dismissToast(id) {
  const toast = document.getElementById(`toast-${id}`);
  if (!toast) return;
  toast.classList.add('out');
  setTimeout(() => {
    if (toast.parentNode) toast.parentNode.removeChild(toast);
  }, 300);
}

// ============ ENHANCED JARVIS FACE ============
function setJarvisFaceState(faceState) {
  const face = document.getElementById('jarvis-face');
  if (!face) return;

  // Remove all state classes
  face.classList.remove('idle', 'processing', 'speaking', 'error', 'listening');

  // Add current state class
  face.classList.add(faceState || 'idle');
}

function setJarvisStatus(status) {
  const label = document.getElementById('jarvis-status');
  if (!label) return;

  state.jarvisStatus = status;
  label.textContent = status;

  // Remove all state classes from label
  label.className = 'jarvis-status';

  // Update face state based on status
  switch (status) {
    case 'PROCESSING':
      label.classList.add('active');
      setJarvisFaceState('processing');
      break;
    case 'SPEAKING':
      label.classList.add('speaking-state');
      setJarvisFaceState('speaking');
      break;
    case 'LISTENING':
      label.classList.add('listening-state');
      setJarvisFaceState('listening');
      break;
    case 'ERROR':
      label.classList.add('error-state');
      setJarvisFaceState('error');
      break;
    default:
      setJarvisFaceState('idle');
  }

  // Update taskbar
  const tb = document.getElementById('taskbar-jarvis');
  if (tb) {
    tb.textContent = `J.A.R.V.I.S. ${status === 'STANDBY' || status === 'IDLE' ? '○' : '●'}`;
  }

  // Pulse the face when processing
  const face = document.getElementById('jarvis-face');
  if (face) {
    face.classList.toggle('processing', status === 'PROCESSING');
  }
}

// ============ REAL TELEMETRY ============
let lastTelemetryData = null;

function fetchTelemetry() {
  fetch('/api/telemetry')
    .then(res => res.json())
    .then(data => {
      lastTelemetryData = data;

      // Update gauges with real data
      updateTelemetry(data.cpu || 0, data.memory || 0, 0, data.disk || 0);

      // Update taskbar
      if (DOM.taskbarCpu) DOM.taskbarCpu.textContent = `🔲 ${Math.round(data.cpu || 0)}%`;
      if (DOM.taskbarMem) DOM.taskbarMem.textContent = `🧠 ${Math.round(data.memory || 0)}%`;

      // Update wallpaper time indicator
      if (DOM.wallpaperTime && data.uptime) {
        DOM.wallpaperTime.textContent = `AIOS · ${data.hostname || 'NODE'} · UP ${data.uptime}`;
      }

      // Update all app windows with fresh data (reuses this fetch, no extra API calls)
      updateAllAppWindows(data);
    })
    .catch(() => {
      // Fall back to simulated telemetry
      simulateTelemetry();
    });
}

// ============ DYNAMIC WALLPAPER ============
function initDynamicWallpaper() {
  const canvas = document.getElementById('wallpaper-canvas');
  if (!canvas) return;

  const ctx = canvas.getContext('2d');
  let time = 0;
  let animationId;

  // Mouse parallax state with smooth interpolation
  const parallax = { x: 0, y: 0, tx: 0, ty: 0 };

  function resize() {
    canvas.width = window.innerWidth;
    canvas.height = window.innerHeight;
  }

  function getTimeColors() {
    const hour = new Date().getHours();
    const isNight = hour < 6 || hour >= 20;
    const isDawn = hour >= 6 && hour < 8;
    const isDusk = hour >= 17 && hour < 20;

    if (isNight) {
      return {
        top: [4, 4, 16],
        mid: [6, 6, 26],
        bottom: [2, 2, 10],
      };
    } else if (isDawn) {
      return {
        top: [20, 12, 30],
        mid: [10, 15, 35],
        bottom: [8, 8, 20],
      };
    } else if (isDusk) {
      return {
        top: [25, 10, 20],
        mid: [15, 12, 30],
        bottom: [8, 8, 18],
      };
    } else {
      return {
        top: [8, 8, 30],
        mid: [10, 12, 35],
        bottom: [6, 6, 20],
      };
    }
  }

  function animate() {
    time += 0.003;

    // Smooth mouse interpolation for parallax
    parallax.x += (parallax.tx - parallax.x) * 0.04;
    parallax.y += (parallax.ty - parallax.y) * 0.04;

    const colors = getTimeColors();

    // Draw gradient background
    const gradient = ctx.createLinearGradient(0, 0, 0, canvas.height);
    gradient.addColorStop(0, `rgb(${colors.top[0]}, ${colors.top[1]}, ${colors.top[2]})`);
    gradient.addColorStop(0.5, `rgb(${colors.mid[0]}, ${colors.mid[1]}, ${colors.mid[2]})`);
    gradient.addColorStop(1, `rgb(${colors.bottom[0]}, ${colors.bottom[1]}, ${colors.bottom[2]})`);
    ctx.fillStyle = gradient;
    ctx.fillRect(0, 0, canvas.width, canvas.height);

    // Parallax offset: cursor position normalized to [-1, 1], scaled by maxPx
    const maxOffset = 18;
    const px = parallax.x * maxOffset;
    const py = parallax.y * maxOffset;

    // Draw subtle moving ambient light orbs with parallax shift
    const orbCount = 3;
    for (let i = 0; i < orbCount; i++) {
      // Base position from time-based animation
      const baseX = canvas.width * (0.2 + 0.6 * (i / orbCount + Math.sin(time + i) * 0.15));
      const baseY = canvas.height * (0.3 + 0.4 * Math.cos(time * 0.7 + i * 2));

      // Apply parallax: deeper orbs shift more (inverse square falloff per orb)
      const depth = [0.35, 0.65, 1.0][i]; // foreground → background depth factors
      const orbX = baseX + px * depth;
      const orbY = baseY + py * depth;

      const radius = 150 + Math.sin(time + i) * 30;

      const orbGradient = ctx.createRadialGradient(orbX, orbY, 0, orbX, orbY, radius);
      orbGradient.addColorStop(0, `rgba(0, 240, 255, ${0.015 + Math.sin(time + i) * 0.005})`);
      orbGradient.addColorStop(0.5, `rgba(0, 136, 255, ${0.008})`);
      orbGradient.addColorStop(1, 'rgba(0, 0, 0, 0)');
      ctx.fillStyle = orbGradient;
      ctx.fillRect(0, 0, canvas.width, canvas.height);
    }

    // Draw faint horizontal lines (scanline effect)
    ctx.fillStyle = 'rgba(0, 240, 255, 0.01)';
    for (let y = 0; y < canvas.height; y += 40) {
      ctx.fillRect(0, y, canvas.width, 1);
    }

    animationId = requestAnimationFrame(animate);
  }

  // Mouse event handler
  function onMouseMove(e) {
    // Normalize mouse position to range [-1, 1] where 0 = center
    parallax.tx = ((e.clientX / canvas.width) - 0.5) * 2;
    parallax.ty = ((e.clientY / canvas.height) - 0.5) * 2;
  }

  function onTouchMove(e) {
    const touch = e.touches[0];
    if (touch) {
      parallax.tx = ((touch.clientX / canvas.width) - 0.5) * 2;
      parallax.ty = ((touch.clientY / canvas.height) - 0.5) * 2;
    }
  }

  resize();
  animate();
  document.addEventListener('mousemove', onMouseMove);
  document.addEventListener('touchmove', onTouchMove, { passive: true });
  window.addEventListener('resize', resize);

  return () => {
    cancelAnimationFrame(animationId);
    document.removeEventListener('mousemove', onMouseMove);
    document.removeEventListener('touchmove', onTouchMove);
    window.removeEventListener('resize', resize);
  };
}

// ============ CLOCK ============
function updateClock() {
  const now = new Date();
  const time = now.toLocaleTimeString('en-US', { hour12: false, hour: '2-digit', minute: '2-digit' });
  if (DOM.clock) DOM.clock.textContent = time;

  // Update desktop clock overlay
  const desktopTime = document.getElementById('desktop-clock-time');
  const desktopDate = document.getElementById('desktop-clock-date');
  if (desktopTime) {
    desktopTime.textContent = time;
  }
  if (desktopDate) {
    const dateStr = now.toLocaleDateString('en-US', {
      weekday: 'long',
      month: 'long',
      day: 'numeric',
      year: 'numeric',
    });
    desktopDate.textContent = dateStr.toUpperCase();
  }
}

// ============ STARK INDUSTRIES SPLASH SCREEN ============
let starkSplashTimer = null;

function showStarkSplash() {
  const splash = document.getElementById('stark-splash');
  if (!splash) return;

  // Clear any pending hide timer (prevents premature hide on rapid launches)
  if (starkSplashTimer) {
    clearTimeout(starkSplashTimer);
    starkSplashTimer = null;
  }

  // Reset and show
  splash.classList.remove('visible');
  // Force reflow on both container and content to restart animations
  const content = splash.querySelector('.stark-splash-content');
  if (content) {
    content.style.animation = 'none';
    void content.offsetWidth;
    content.style.animation = '';
  }
  void splash.offsetWidth;
  splash.classList.add('visible');

  // Auto-hide after 1 second
  starkSplashTimer = setTimeout(() => {
    splash.classList.remove('visible');
    starkSplashTimer = null;
  }, 1000);
}

function triggerScreenFlash() {
  const flash = document.createElement('div');
  flash.className = 'screen-flash';
  document.body.appendChild(flash);
  setTimeout(() => flash.remove(), 300);
}

// ============ COMMAND PALETTE (Cmd+K) ============

const COMMAND_PALETTE_ITEMS = [
  // Applications
  { section: 'Applications', id: 'terminal', icon: '💻', label: 'Terminal', desc: 'Open AI Terminal', shortcut: 'Cmd+N' },
  { section: 'Applications', id: 'files', icon: '📁', label: 'File Browser', desc: 'Browse filesystem', shortcut: 'Cmd+⇧N' },
  { section: 'Applications', id: 'agents', icon: '🤖', label: 'Agent Dashboard', desc: 'Agent status & stats' },
  { section: 'Applications', id: 'monitor', icon: '📊', label: 'System Monitor', desc: 'CPU, memory, disk' },
  { section: 'Applications', id: 'network', icon: '🌐', label: 'Network', desc: 'Network interfaces' },
  { section: 'Applications', id: 'security', icon: '🛡️', label: 'Security Scanner', desc: 'Vulnerability scan' },
  { section: 'Applications', id: 'research', icon: '🔬', label: 'Research', desc: 'Web research' },
  { section: 'Applications', id: 'docs', icon: '📝', label: 'Documentation', desc: 'API docs & README' },
  { section: 'Applications', id: 'settings', icon: '⚙', label: 'Settings', desc: 'System configuration' },

  // Commands
  { section: 'Commands', id: 'cmd-clear', icon: '🧹', label: 'Clear Terminal', desc: 'Clear terminal output', shortcut: 'Cmd+K', action: () => clearTerminal() },
  { section: 'Commands', id: 'cmd-voice', icon: '🔊', label: 'Toggle Voice', desc: state.ttsEnabled ? 'Mute JARVIS' : 'Unmute JARVIS', action: () => toggleTTS() },
  { section: 'Commands', id: 'cmd-mic', icon: '🎤', label: 'Voice Input', desc: 'Start/stop speech recognition', action: () => toggleListening() },
  { section: 'Commands', id: 'cmd-refresh', icon: '🔄', label: 'Refresh Telemetry', desc: 'Reload system stats', action: () => fetchTelemetry() },
  { section: 'Commands', id: 'cmd-scan', icon: '🔍', label: 'Quick Security Scan', desc: 'Scan for vulnerabilities', action: () => executeCommand('Scan the system for security vulnerabilities') },
  { section: 'Commands', id: 'cmd-research', icon: '🔬', label: 'Quick Research: AI', desc: 'Research latest AI tools', action: () => executeCommand('Research latest AI frameworks and tools 2026') },
  { section: 'Commands', id: 'cmd-docs', icon: '📝', label: 'Generate API Docs', desc: 'Generate project API docs', action: () => executeCommand('Generate API documentation for the current project') },
];

function openPalette() {
  const overlay = document.getElementById('command-palette-overlay');
  const input = document.getElementById('palette-input');
  if (!overlay || !input) return;

  // Refresh command items (e.g., voice toggle state)
  const cmdItem = COMMAND_PALETTE_ITEMS.find(i => i.id === 'cmd-voice');
  if (cmdItem) {
    cmdItem.desc = state.ttsEnabled ? 'Mute JARVIS' : 'Unmute JARVIS';
  }

  overlay.classList.add('open');
  input.value = '';
  input.focus();
  filterPaletteItems('');
}

function closePalette() {
  const overlay = document.getElementById('command-palette-overlay');
  if (overlay) overlay.classList.remove('open');
}

function filterPaletteItems(query) {
  const results = document.getElementById('palette-results');
  const info = document.getElementById('palette-info');
  if (!results || !info) return;

  const q = query.toLowerCase().trim();

  // Filter items
  let filtered = COMMAND_PALETTE_ITEMS;
  if (q) {
    filtered = filtered.filter(item =>
      item.label.toLowerCase().includes(q) ||
      item.desc.toLowerCase().includes(q) ||
      item.id.toLowerCase().includes(q)
    );
  }

  info.textContent = filtered.length > 0 ? `${filtered.length} results` : 'no results';

  if (filtered.length === 0) {
    results.innerHTML = `<div class="palette-empty">No matching commands for "${escapeHtml(q)}"</div>`;
    return;
  }

  // Group by section
  const sections = {};
  filtered.forEach(item => {
    if (!sections[item.section]) sections[item.section] = [];
    sections[item.section].push(item);
  });

  let html = '';
  Object.entries(sections).forEach(([sectionName, items]) => {
    html += `<div class="palette-section-label">${sectionName}</div>`;
    items.forEach((item, i) => {
      const shortcutHtml = item.shortcut
        ? `<span class="palette-item-shortcut">${item.shortcut}</span>`
        : '';
      html += `<div class="palette-item" data-id="${item.id}" tabindex="0">
        <div class="palette-item-icon">${item.icon}</div>
        <div class="palette-item-label">${escapeHtml(item.label)}</div>
        <div class="palette-item-desc">${escapeHtml(item.desc)}</div>
        ${shortcutHtml}
      </div>`;
    });
  });

  results.innerHTML = html;

  // First item selected by default
  const firstItem = results.querySelector('.palette-item');
  if (firstItem) firstItem.classList.add('selected');

  // Click handlers
  results.querySelectorAll('.palette-item').forEach(el => {
    el.addEventListener('click', () => executePaletteItem(el.dataset.id));
  });
}

function executePaletteItem(id) {
  closePalette();

  // Check if it's an app launch
  const appNames = ['terminal', 'files', 'agents', 'monitor', 'network', 'security', 'research', 'docs', 'settings'];
  if (appNames.includes(id)) {
    launchApp(id);
    return;
  }

  // Check for custom actions
  const item = COMMAND_PALETTE_ITEMS.find(i => i.id === id);
  if (item && item.action) {
    item.action();
    return;
  }
}

function clearTerminal() {
  const termWin = Object.values(state.windows).find(w => w.name === 'terminal');
  if (termWin) {
    const msgs = termWin.elem.querySelector('.window-messages');
    if (msgs) {
      msgs.innerHTML = '<div class="window-msg ai" style="opacity:0.7;"><div>Terminal cleared</div><div class="msg-time">ready</div></div>';
    }
  }
}

// ============ STARK INDUSTRIES EASTER EGG ============
function initStarkEasterEgg() {
  const logo = document.getElementById('welcome-logo-ring');
  if (!logo) return;

  let clickCount = 0;
  let clickTimer = null;
  let eggRevealed = false;

  logo.addEventListener('click', (e) => {
    if (eggRevealed) return;

    clickCount++;

    // Brief visual feedback on each click
    const dot = document.getElementById('welcome-logo-dot');
    if (dot) {
      dot.style.transform = 'scale(1.5)';
      dot.style.opacity = '1';
      setTimeout(() => {
        dot.style.transform = '';
        dot.style.opacity = '';
      }, 150);
    }

    // Show count progress in console
    if (clickCount < 5) {
      addLog('EasterEgg', `Click ${clickCount}/5`, 'info');
    }

    // Reset timer on each click
    if (clickTimer) clearTimeout(clickTimer);
    clickTimer = setTimeout(() => {
      clickCount = 0;
      addLog('EasterEgg', 'Sequence reset', 'info');
    }, 3000);

    if (clickCount >= 5) {
      eggRevealed = true;
      if (clickTimer) clearTimeout(clickTimer);
      revealStarkEasterEgg();
    }
  });

  // Also allow trigger on the hint text
  const hint = document.getElementById('welcome-hint');
  if (hint) {
    hint.addEventListener('click', () => {
      clickCount = Math.min(clickCount + 1, 5);
      if (clickCount >= 5 && !eggRevealed) {
        eggRevealed = true;
        revealStarkEasterEgg();
      }
    });
  }
}

function revealStarkEasterEgg() {
  addLog('JARVIS', '⚠ Stark Industries override initiated...', 'info');

  // Play arc reactor startup sound
  playArcReactorSound();

  // JARVIS voice: "Welcome back, sir" (after arc reactor powers up)
  setTimeout(() => {
    speakText('Welcome back, sir.');
  }, 1200);

  // Screen shake
  document.body.classList.add('screen-shake');
  setTimeout(() => document.body.classList.remove('screen-shake'), 300);

  // Red flash
  const flash = document.createElement('div');
  flash.className = 'stark-flash';
  document.body.appendChild(flash);
  setTimeout(() => flash.remove(), 500);

  // Hide hint
  const hint = document.getElementById('welcome-hint');
  if (hint) hint.classList.add('found');

  // Reveal the Stark Industries logo
  const egg = document.getElementById('stark-easter-egg');
  if (egg) {
    egg.classList.add('visible');
  }

  // Hide the AIOS logo
  const logo = document.getElementById('welcome-logo');
  if (logo) {
    logo.style.opacity = '0';
    logo.style.transform = 'scale(0.5)';
    logo.style.transition = 'all 0.5s ease';
  }

  // Dim the title slightly
  const title = document.getElementById('welcome-title');
  if (title) {
    title.style.opacity = '0.5';
    title.style.transition = 'all 0.5s ease';
  }

  addLog('JARVIS', '🔥 Stark Industries — Proof that Tony Stark has a heart', 'success');
}

// ============ IRON MAN ARC REACTOR STARTUP SOUND ============
// Synthesized using Web Audio API — no external files needed!
function playArcReactorSound() {
  try {
    const audioCtx = new (window.AudioContext || window.webkitAudioContext)();

    // Master gain (volume control)
    const masterGain = audioCtx.createGain();
    masterGain.gain.setValueAtTime(0.3, audioCtx.currentTime);
    masterGain.connect(audioCtx.destination);

    // ─── Layer 1: Deep power thump (low frequency pulse) ───
    const thumpOsc = audioCtx.createOscillator();
    const thumpGain = audioCtx.createGain();
    thumpOsc.type = 'sine';
    thumpOsc.frequency.setValueAtTime(80, audioCtx.currentTime);
    thumpOsc.frequency.exponentialRampToValueAtTime(40, audioCtx.currentTime + 0.3);
    thumpGain.gain.setValueAtTime(0, audioCtx.currentTime);
    thumpGain.gain.linearRampToValueAtTime(0.5, audioCtx.currentTime + 0.05);
    thumpGain.gain.exponentialRampToValueAtTime(0.01, audioCtx.currentTime + 0.4);
    thumpOsc.connect(thumpGain);
    thumpGain.connect(masterGain);
    thumpOsc.start(audioCtx.currentTime);
    thumpOsc.stop(audioCtx.currentTime + 0.4);

    // ─── Layer 2: Rising energy hum ───
    const humOsc = audioCtx.createOscillator();
    const humGain = audioCtx.createGain();
    const humFilter = audioCtx.createBiquadFilter();
    humOsc.type = 'sawtooth';
    humOsc.frequency.setValueAtTime(100, audioCtx.currentTime);
    humOsc.frequency.exponentialRampToValueAtTime(600, audioCtx.currentTime + 0.8);
    humFilter.type = 'lowpass';
    humFilter.frequency.setValueAtTime(300, audioCtx.currentTime);
    humFilter.frequency.linearRampToValueAtTime(1200, audioCtx.currentTime + 0.8);
    humGain.gain.setValueAtTime(0, audioCtx.currentTime);
    humGain.gain.linearRampToValueAtTime(0.15, audioCtx.currentTime + 0.3);
    humGain.gain.linearRampToValueAtTime(0.3, audioCtx.currentTime + 0.6);
    humGain.gain.exponentialRampToValueAtTime(0.01, audioCtx.currentTime + 1.5);
    humOsc.connect(humFilter);
    humFilter.connect(humGain);
    humGain.connect(masterGain);
    humOsc.start(audioCtx.currentTime + 0.05);
    humOsc.stop(audioCtx.currentTime + 1.5);

    // ─── Layer 3: Metallic resonant ping ───
    const pingOsc = audioCtx.createOscillator();
    const pingGain = audioCtx.createGain();
    pingOsc.type = 'triangle';
    pingOsc.frequency.setValueAtTime(800, audioCtx.currentTime + 0.5);
    pingOsc.frequency.exponentialRampToValueAtTime(1200, audioCtx.currentTime + 0.6);
    pingOsc.frequency.exponentialRampToValueAtTime(900, audioCtx.currentTime + 0.8);
    pingGain.gain.setValueAtTime(0, audioCtx.currentTime + 0.5);
    pingGain.gain.linearRampToValueAtTime(0.2, audioCtx.currentTime + 0.55);
    pingGain.gain.exponentialRampToValueAtTime(0.01, audioCtx.currentTime + 1.0);
    pingOsc.connect(pingGain);
    pingGain.connect(masterGain);
    pingOsc.start(audioCtx.currentTime + 0.5);
    pingOsc.stop(audioCtx.currentTime + 1.0);

    // ─── Layer 4: Arc reactor hum (sustained) ───
    const arcOsc = audioCtx.createOscillator();
    const arcGain = audioCtx.createGain();
    const arcFilter = audioCtx.createBiquadFilter();
    arcOsc.type = 'sine';
    arcOsc.frequency.setValueAtTime(180, audioCtx.currentTime + 0.7);
    arcOsc.frequency.linearRampToValueAtTime(160, audioCtx.currentTime + 2.0);
    arcFilter.type = 'bandpass';
    arcFilter.frequency.setValueAtTime(180, audioCtx.currentTime + 0.7);
    arcFilter.Q.setValueAtTime(5, audioCtx.currentTime);
    arcGain.gain.setValueAtTime(0, audioCtx.currentTime + 0.7);
    arcGain.gain.linearRampToValueAtTime(0.1, audioCtx.currentTime + 1.0);
    arcGain.gain.setValueAtTime(0.1, audioCtx.currentTime + 1.5);
    arcGain.gain.exponentialRampToValueAtTime(0.01, audioCtx.currentTime + 3.0);
    arcOsc.connect(arcFilter);
    arcFilter.connect(arcGain);
    arcGain.connect(masterGain);
    arcOsc.start(audioCtx.currentTime + 0.7);
    arcOsc.stop(audioCtx.currentTime + 3.0);

    // ─── Layer 5: Sparkle/fizz (high frequency detail) ───
    const sparkOsc = audioCtx.createOscillator();
    const sparkGain = audioCtx.createGain();
    sparkOsc.type = 'square';
    sparkOsc.frequency.setValueAtTime(3000, audioCtx.currentTime + 0.9);
    sparkOsc.frequency.linearRampToValueAtTime(4000, audioCtx.currentTime + 1.0);
    sparkOsc.frequency.exponentialRampToValueAtTime(2000, audioCtx.currentTime + 1.5);
    sparkGain.gain.setValueAtTime(0, audioCtx.currentTime + 0.9);
    sparkGain.gain.linearRampToValueAtTime(0.03, audioCtx.currentTime + 1.0);
    sparkGain.gain.exponentialRampToValueAtTime(0.001, audioCtx.currentTime + 1.8);
    sparkOsc.connect(sparkGain);
    sparkGain.connect(masterGain);
    sparkOsc.start(audioCtx.currentTime + 0.9);
    sparkOsc.stop(audioCtx.currentTime + 1.8);

    // Resume audio context if suspended (Chrome autoplay policy)
    if (audioCtx.state === 'suspended') {
      audioCtx.resume();
    }

    addLog('JARVIS', '♩ Arc reactor startup sequence initiated', 'info');
  } catch (e) {
    // Web Audio API not available — silently fail
    addLog('JARVIS', 'Sound not available', 'warning');
  }
}

// ============ IRON MAN SUIT-UP SOUND ============
// Mechanical clanking + servo whir + final seal — all synthesized!
function playSuitUpSound() {
  try {
    const audioCtx = new (window.AudioContext || window.webkitAudioContext)();

    // Master gain
    const masterGain = audioCtx.createGain();
    masterGain.gain.setValueAtTime(0.25, audioCtx.currentTime);
    masterGain.connect(audioCtx.destination);

    // ─── Layer 1: Rhythmic metallic clanks (4 sequenced hits) ───
    function playClank(time, freq, duration) {
      const osc = audioCtx.createOscillator();
      const gain = audioCtx.createGain();
      const filter = audioCtx.createBiquadFilter();
      osc.type = 'triangle';
      osc.frequency.setValueAtTime(freq, time);
      osc.frequency.exponentialRampToValueAtTime(freq * 0.5, time + duration);
      filter.type = 'bandpass';
      filter.frequency.setValueAtTime(freq, time);
      filter.Q.setValueAtTime(3, time);
      gain.gain.setValueAtTime(0, time);
      gain.gain.linearRampToValueAtTime(0.3, time + 0.01);
      gain.gain.exponentialRampToValueAtTime(0.001, time + duration);
      osc.connect(filter);
      filter.connect(gain);
      gain.connect(masterGain);
      osc.start(time);
      osc.stop(time + duration);
    }

    // 4 mechanical clanks at staggered times (like armor pieces locking)
    playClank(audioCtx.currentTime + 0.0, 600, 0.12);
    playClank(audioCtx.currentTime + 0.15, 800, 0.1);
    playClank(audioCtx.currentTime + 0.35, 500, 0.15);
    playClank(audioCtx.currentTime + 0.55, 700, 0.12);

    // ─── Layer 2: Servo whir (rising mechanical hum) ───
    const servoOsc = audioCtx.createOscillator();
    const servoGain = audioCtx.createGain();
    const servoFilter = audioCtx.createBiquadFilter();
    servoOsc.type = 'sawtooth';
    servoOsc.frequency.setValueAtTime(120, audioCtx.currentTime);
    servoOsc.frequency.exponentialRampToValueAtTime(400, audioCtx.currentTime + 0.6);
    servoOsc.frequency.exponentialRampToValueAtTime(250, audioCtx.currentTime + 0.9);
    servoFilter.type = 'lowpass';
    servoFilter.frequency.setValueAtTime(200, audioCtx.currentTime);
    servoFilter.frequency.linearRampToValueAtTime(600, audioCtx.currentTime + 0.6);
    servoFilter.frequency.linearRampToValueAtTime(400, audioCtx.currentTime + 0.9);
    servoGain.gain.setValueAtTime(0, audioCtx.currentTime);
    servoGain.gain.linearRampToValueAtTime(0.08, audioCtx.currentTime + 0.1);
    servoGain.gain.linearRampToValueAtTime(0.12, audioCtx.currentTime + 0.4);
    servoGain.gain.linearRampToValueAtTime(0.05, audioCtx.currentTime + 0.8);
    servoGain.gain.exponentialRampToValueAtTime(0.001, audioCtx.currentTime + 1.0);
    servoOsc.connect(servoFilter);
    servoFilter.connect(servoGain);
    servoGain.connect(masterGain);
    servoOsc.start(audioCtx.currentTime);
    servoOsc.stop(audioCtx.currentTime + 1.0);

    // ─── Layer 3: Final seal "clunk" (suit locks into place) ───
    const sealOsc = audioCtx.createOscillator();
    const sealGain = audioCtx.createGain();
    sealOsc.type = 'sine';
    sealOsc.frequency.setValueAtTime(150, audioCtx.currentTime + 0.7);
    sealOsc.frequency.exponentialRampToValueAtTime(60, audioCtx.currentTime + 0.9);
    sealGain.gain.setValueAtTime(0, audioCtx.currentTime + 0.7);
    sealGain.gain.linearRampToValueAtTime(0.5, audioCtx.currentTime + 0.72);
    sealGain.gain.exponentialRampToValueAtTime(0.001, audioCtx.currentTime + 1.0);
    sealOsc.connect(sealGain);
    sealGain.connect(masterGain);
    sealOsc.start(audioCtx.currentTime + 0.7);
    sealOsc.stop(audioCtx.currentTime + 1.0);

    // ─── Layer 4: Metal scrape/rattle (noise burst) ───
    const bufferSize = audioCtx.sampleRate * 0.3;
    const buffer = audioCtx.createBuffer(1, bufferSize, audioCtx.sampleRate);
    const data = buffer.getChannelData(0);
    for (let i = 0; i < bufferSize; i++) {
      data[i] = (Math.random() * 2 - 1) * Math.pow(1 - i / bufferSize, 3);
    }
    const noiseSource = audioCtx.createBufferSource();
    const noiseGain = audioCtx.createGain();
    const noiseFilter = audioCtx.createBiquadFilter();
    noiseSource.buffer = buffer;
    noiseFilter.type = 'highpass';
    noiseFilter.frequency.setValueAtTime(2000, audioCtx.currentTime);
    noiseGain.gain.setValueAtTime(0, audioCtx.currentTime);
    noiseGain.gain.linearRampToValueAtTime(0.04, audioCtx.currentTime + 0.02);
    noiseGain.gain.exponentialRampToValueAtTime(0.001, audioCtx.currentTime + 0.3);
    noiseSource.connect(noiseFilter);
    noiseFilter.connect(noiseGain);
    noiseGain.connect(masterGain);
    noiseSource.start(audioCtx.currentTime + 0.5);
    noiseSource.stop(audioCtx.currentTime + 0.8);

    // Resume if suspended
    if (audioCtx.state === 'suspended') {
      audioCtx.resume();
    }

    addLog('JARVIS', '🦾 Suit-up sequence activated', 'info');
  } catch (e) {
    addLog('JARVIS', 'Sound not available', 'warning');
  }
}

// ============ WEAPON WHEEL HOVER SOUND ============
// Subtle sci-fi "whoosh" when expanding the semicircle wheel
let wheelSoundEnabled = true;

function playWheelHoverSound() {
  if (!wheelSoundEnabled) return;
  try {
    const audioCtx = new (window.AudioContext || window.webkitAudioContext)();

    // Master gain — very quiet, just a whisper
    const masterGain = audioCtx.createGain();
    masterGain.gain.setValueAtTime(0.06, audioCtx.currentTime);
    masterGain.gain.exponentialRampToValueAtTime(0.001, audioCtx.currentTime + 0.35);
    masterGain.connect(audioCtx.destination);

    // Layer 1: Rising sine sweep (gentle whoosh)
    const whooshOsc = audioCtx.createOscillator();
    const whooshGain = audioCtx.createGain();
    whooshOsc.type = 'sine';
    whooshOsc.frequency.setValueAtTime(200, audioCtx.currentTime);
    whooshOsc.frequency.exponentialRampToValueAtTime(800, audioCtx.currentTime + 0.2);
    whooshGain.gain.setValueAtTime(0, audioCtx.currentTime);
    whooshGain.gain.linearRampToValueAtTime(0.5, audioCtx.currentTime + 0.05);
    whooshGain.gain.exponentialRampToValueAtTime(0.001, audioCtx.currentTime + 0.3);
    whooshOsc.connect(whooshGain);
    whooshGain.connect(masterGain);
    whooshOsc.start(audioCtx.currentTime);
    whooshOsc.stop(audioCtx.currentTime + 0.3);

    // Layer 2: Filtered noise burst (holographic shimmer)
    const bufferSize = audioCtx.sampleRate * 0.2;
    const buffer = audioCtx.createBuffer(1, bufferSize, audioCtx.sampleRate);
    const data = buffer.getChannelData(0);
    for (let i = 0; i < bufferSize; i++) {
      data[i] = (Math.random() * 2 - 1) * Math.pow(1 - i / bufferSize, 2);
    }
    const noiseSource = audioCtx.createBufferSource();
    const noiseGain = audioCtx.createGain();
    const noiseFilter = audioCtx.createBiquadFilter();
    noiseSource.buffer = buffer;
    noiseFilter.type = 'bandpass';
    noiseFilter.frequency.setValueAtTime(2000, audioCtx.currentTime);
    noiseFilter.frequency.linearRampToValueAtTime(4000, audioCtx.currentTime + 0.15);
    noiseFilter.Q.setValueAtTime(2, audioCtx.currentTime);
    noiseGain.gain.setValueAtTime(0, audioCtx.currentTime);
    noiseGain.gain.linearRampToValueAtTime(0.3, audioCtx.currentTime + 0.03);
    noiseGain.gain.exponentialRampToValueAtTime(0.001, audioCtx.currentTime + 0.2);
    noiseSource.connect(noiseFilter);
    noiseFilter.connect(noiseGain);
    noiseGain.connect(masterGain);
    noiseSource.start(audioCtx.currentTime);
    noiseSource.stop(audioCtx.currentTime + 0.2);

    // Resume if suspended
    if (audioCtx.state === 'suspended') {
      audioCtx.resume();
    }
  } catch (e) {
    // Silently fail — sound is optional
  }
}

// ============ HOLOGRAPHIC 3D PARTICLE GLOBE ============
function initHologramGlobe() {
  const canvas = document.getElementById('hologram-canvas');
  if (!canvas) return;

  const ctx = canvas.getContext('2d');
  let particles = [];
  let animationId;
  const PARTICLE_COUNT = 300;

  function resize() {
    canvas.width = 380;
    canvas.height = 380;
  }

  function createParticles() {
    particles = [];
    const radius = 120;
    for (let i = 0; i < PARTICLE_COUNT; i++) {
      // Random position on a sphere
      const theta = Math.random() * Math.PI * 2;
      const phi = Math.acos(2 * Math.random() - 1);
      // Add slight random offset for organic feel
      const r = radius + (Math.random() - 0.5) * 15;
      particles.push({
        theta,
        phi,
        r,
        size: Math.random() * 1.8 + 0.5,
        alpha: Math.random() * 0.5 + 0.2,
        speed: 0.002 + Math.random() * 0.003,
        phase: Math.random() * Math.PI * 2,
      });
    }
  }

  function project3D(x, y, z) {
    // Simple perspective projection
    const fl = 300; // focal length
    const scale = fl / (fl + z);
    return {
      sx: canvas.width / 2 + x * scale,
      sy: canvas.height / 2 + y * scale,
      scale: scale,
    };
  }

  function animate() {
    state.hologramTime += 0.005;
    ctx.clearRect(0, 0, canvas.width, canvas.height);

    // Sort by z for depth
    const projected = particles.map(p => {
      const theta = p.theta + state.hologramTime * p.speed;
      const phi = p.phi + state.hologramTime * p.speed * 0.3;
      const x = p.r * Math.sin(phi) * Math.cos(theta);
      const y = p.r * Math.cos(phi);
      const z = p.r * Math.sin(phi) * Math.sin(theta);
      const proj = project3D(x, y, z);
      return { ...p, proj, z };
    }).sort((a, b) => b.z - a.z);

    // Draw connections
    for (let i = 0; i < projected.length; i++) {
      for (let j = i + 1; j < projected.length; j++) {
        const dx = projected[i].proj.sx - projected[j].proj.sx;
        const dy = projected[i].proj.sy - projected[j].proj.sy;
        const dist = Math.sqrt(dx * dx + dy * dy);
        if (dist < 40 && projected[i].z > -50 && projected[j].z > -50) {
          const alpha = (1 - dist / 40) * 0.08 * projected[i].alpha;
          ctx.beginPath();
          ctx.moveTo(projected[i].proj.sx, projected[i].proj.sy);
          ctx.lineTo(projected[j].proj.sx, projected[j].proj.sy);
          ctx.strokeStyle = `rgba(0, 240, 255, ${alpha})`;
          ctx.lineWidth = 0.3;
          ctx.stroke();
        }
      }
    }

    // Draw particles
    projected.forEach(p => {
      const pulseAlpha = p.alpha + Math.sin(state.hologramTime * 2 + p.phase) * 0.1;
      const opacity = pulseAlpha * (0.4 + 0.6 * (p.proj.scale - 0.5));
      ctx.beginPath();
      ctx.arc(p.proj.sx, p.proj.sy, p.size * p.proj.scale, 0, Math.PI * 2);
      ctx.fillStyle = `rgba(100, 200, 255, ${Math.max(0, opacity)})`;
      ctx.fill();

      // Small glow
      ctx.beginPath();
      ctx.arc(p.proj.sx, p.proj.sy, p.size * p.proj.scale * 2, 0, Math.PI * 2);
      ctx.fillStyle = `rgba(0, 240, 255, ${Math.max(0, opacity * 0.15)})`;
      ctx.fill();
    });

    // Draw outer glow ring
    ctx.beginPath();
    ctx.ellipse(canvas.width / 2, canvas.height / 2, 100, 115, 0, 0, Math.PI * 2);
    ctx.strokeStyle = `rgba(0, 240, 255, ${0.06 + Math.sin(state.hologramTime) * 0.02})`;
    ctx.lineWidth = 0.3;
    ctx.stroke();

    animationId = requestAnimationFrame(animate);
  }

  resize();
  createParticles();
  animate();

  return () => cancelAnimationFrame(animationId);
}

// ============ CINEMATIC DATA STREAM ============
function initDataStream() {
  const canvas = document.getElementById('data-stream-canvas');
  if (!canvas) return;

  const ctx = canvas.getContext('2d');
  let columns = [];
  let animationId;
  let resizeHandler;

  function resize() {
    canvas.width = 200;
    canvas.height = window.innerHeight - 90;
    columns = [];
    const colCount = Math.floor(canvas.width / 12);
    for (let i = 0; i < colCount; i++) {
      columns.push({
        x: i * 12 + 6,
        y: Math.random() * canvas.height,
        speed: 0.3 + Math.random() * 0.8,
        chars: 'ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789<>/{}[]|&^%$#@!'.split(''),
      });
    }
  }

  function animate() {
    ctx.fillStyle = 'rgba(6, 6, 13, 0.05)';
    ctx.fillRect(0, 0, canvas.width, canvas.height);

    columns.forEach(col => {
      if (Math.random() > 0.97) return;
      const char = col.chars[Math.floor(Math.random() * col.chars.length)];
      const y = col.y % canvas.height;

      ctx.font = '10px Share Tech Mono, monospace';
      ctx.fillStyle = `rgba(0, 240, 255, ${0.15 + Math.random() * 0.15})`;

      // Trail effect
      for (let j = 0; j < 4; j++) {
        const trailY = y - j * 12;
        if (trailY > 0) {
          ctx.fillStyle = `rgba(0, 240, 255, ${0.04 - j * 0.01})`;
          const trailChar = col.chars[Math.floor(Math.random() * col.chars.length)];
          ctx.fillText(trailChar, col.x, trailY);
        }
      }

      ctx.fillStyle = `rgba(0, 240, 255, ${0.3 + Math.random() * 0.3})`;
      ctx.fillText(char, col.x, y);
      col.y += col.speed;
    });

    animationId = requestAnimationFrame(animate);
  }

  resize();
  animate();
  resizeHandler = resize;
  window.addEventListener('resize', resizeHandler);

  return () => {
    cancelAnimationFrame(animationId);
    window.removeEventListener('resize', resizeHandler);
  };
}

// ============ TELEMETRY GAUGES ============
function updateGauge(id, value, displayValue) {
  const fill = document.getElementById(id);
  if (!fill) return;
  const circumference = 301.6; // 2 * PI * 48
  const offset = circumference * (1 - Math.min(value, 100) / 100);
  fill.style.strokeDashoffset = offset;

  // Update the matching gauge value text by ID convention
  // gauge-{name}-fill → gauge-{name}-value
  const valueId = id.replace('-fill', '-value');
  const valEl = document.getElementById(valueId);
  if (valEl) valEl.textContent = displayValue || Math.round(value) + '%';
}

function updateTelemetry(cpu, mem, net, dsk) {
  state.cpuUsage = cpu;
  state.memUsage = mem;
  state.netUsage = net;
  state.dskUsage = dsk;

  updateGauge('gauge-cpu-fill', cpu);
  updateGauge('gauge-mem-fill', mem);
  updateGauge('gauge-net-fill', net);
  updateGauge('gauge-dsk-fill', dsk);

  // Update taskbar
  if (DOM.taskbarCpu) DOM.taskbarCpu.textContent = `🔲 ${Math.round(cpu)}%`;
  if (DOM.taskbarMem) DOM.taskbarMem.textContent = `🧠 ${Math.round(mem)}%`;
}

function simulateTelemetry() {
  // Simulate realistic telemetry values with random variation
  const cpu = Math.min(95, Math.max(2, state.cpuUsage + (Math.random() - 0.5) * 8));
  const mem = Math.min(90, Math.max(20, state.memUsage + (Math.random() - 0.5) * 3));
  const net = Math.min(85, Math.max(0, state.netUsage + (Math.random() - 0.5) * 5));
  const dsk = Math.min(95, Math.max(10, state.dskUsage + (Math.random() - 0.5) * 1));
  updateTelemetry(cpu, mem, net, dsk);
}

// ============ SYSTEM LOG ============
function addLog(source, message, level = 'info') {
  console.log(`[${source}] ${message}`);
}

// ============ ENHANCED KEYBOARD SHORTCUTS ============
function setupKeyboardShortcuts() {
  document.addEventListener('keydown', (e) => {

    // ── Cmd+K: Command palette (if no terminal input focused) ──
    if ((e.metaKey || e.ctrlKey) && e.key === 'k') {
      // If terminal input is focused, clear it; otherwise open palette
      const activeInput = document.querySelector('.window-input-area input:focus');
      if (activeInput) {
        activeInput.value = '';
      } else {
        openPalette();
      }
      e.preventDefault();
    }

    // ── Escape: Close command palette ─────────────────
    if (e.key === 'Escape') {
      const paletteOverlay = document.getElementById('command-palette-overlay');
      if (paletteOverlay && paletteOverlay.classList.contains('open')) {
        closePalette();
        e.preventDefault();
        return;
      }
    }

    // ── Palette keyboard navigation ──────────────────
    const paletteOpen = document.getElementById('command-palette-overlay')?.classList.contains('open');
    if (paletteOpen) {
      const input = document.getElementById('palette-input');
      const results = document.getElementById('palette-results');

      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault();
        const items = results.querySelectorAll('.palette-item');
        const selected = results.querySelector('.palette-item.selected');
        let idx = Array.from(items).indexOf(selected);
        idx = e.key === 'ArrowDown'
          ? Math.min(idx + 1, items.length - 1)
          : Math.max(idx - 1, 0);
        items.forEach(el => el.classList.remove('selected'));
        if (items[idx]) {
          items[idx].classList.add('selected');
          items[idx].scrollIntoView({ block: 'nearest' });
        }
        return;
      }

      if (e.key === 'Enter') {
        e.preventDefault();
        const selected = results.querySelector('.palette-item.selected');
        if (selected) {
          executePaletteItem(selected.dataset.id);
        }
        return;
      }

      // Live search on input
      if (input && document.activeElement === input) {
        // Let the input event handle filtering
        return;
      }
    }

    // ── Cmd+Return / Ctrl+Enter: Execute command ────────────
    if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') {
      const activeInput = document.querySelector('.window-input-area input:focus');
      if (activeInput) {
        const appName = activeInput.id.replace('win-input-', '');
        handleWindowInput(appName);
      }
      e.preventDefault();
    }

    // ── Cmd+W: Close active window ──────────────────────────
    if ((e.metaKey || e.ctrlKey) && (e.key === 'w' || e.key === 'W')) {
      const activeWin = Object.values(state.windows).find(w => w.elem.classList.contains('active'));
      if (activeWin) {
        closeWindow(activeWin.name);
        e.preventDefault();
      }
    }

    // ── Cmd+N: New terminal ─────────────────────────────────
    if ((e.metaKey || e.ctrlKey) && (e.key === 'n' || e.key === 'N') && !e.shiftKey) {
      launchApp('terminal');
      e.preventDefault();
    }

    // ── Cmd+Shift+N: New file browser ───────────────────────
    if ((e.metaKey || e.ctrlKey) && e.shiftKey && (e.key === 'n' || e.key === 'N')) {
      launchApp('files');
      e.preventDefault();
    }

    // ── Cmd+F: Focus terminal input ─────────────────────────
    if ((e.metaKey || e.ctrlKey) && (e.key === 'f' || e.key === 'F')) {
      const termWin = Object.values(state.windows).find(w => w.name === 'terminal');
      if (termWin) {
        const input = termWin.elem.querySelector('.window-input-area input');
        if (input) {
          focusWindow(termWin.id);
          input.focus();
          input.select();
        }
      }
      e.preventDefault();
    }

    // ── Cmd+D: Toggle JARVIS speech ─────────────────────────
    if ((e.metaKey || e.ctrlKey) && (e.key === 'd' || e.key === 'D') && !e.shiftKey) {
      toggleTTS();
      e.preventDefault();
    }

    // ── Cmd+M: Toggle mic ──────────────────────────────────
    if ((e.metaKey || e.ctrlKey) && (e.key === 'm' || e.key === 'M')) {
      toggleListening();
      e.preventDefault();
    }

    // ── Cmd+R: Refresh telemetry ────────────────────────────
    if ((e.metaKey || e.ctrlKey) && (e.key === 'r' || e.key === 'R') && !e.shiftKey) {
      e.preventDefault();
      fetchTelemetry();
    }

    // ── Cmd+,: Open settings ────────────────────────────────
    if ((e.metaKey || e.ctrlKey) && e.key === ',') {
      launchApp('settings');
      e.preventDefault();
    }

    // ── Cmd+1-9: Quick launch apps from sidebar ────────────
    if ((e.metaKey || e.ctrlKey) && e.key >= '1' && e.key <= '9') {
      const idx = parseInt(e.key) - 1;
      if (idx < SIDEBAR_APPS.length) {
        launchApp(SIDEBAR_APPS[idx].name);
        e.preventDefault();
      }
    }

    // ── Escape: Close windows / start menu ─────────────────
    if (e.key === 'Escape') {
      closeStartMenu();
      // Also collapse the wheel if expanded
      const wheel = document.getElementById('left-wheel');
      if (wheel) wheel.classList.remove('expanded');
      const activeWin = Object.values(state.windows).find(w => w.elem.classList.contains('active'));
      if (activeWin && !e.target.closest('.window-input-area')) {
        closeWindow(activeWin.name);
      }
    }

    // ── Backtick / Tab: Toggle weapon wheel open/closed ────
    if (e.key === '`' || e.key === 'Backquote' || e.key === 'Tab') {
      // Don't hijack Tab when typing in an input field
      if (e.target.closest('input, textarea, [contenteditable]')) return;
      // Prevent Tab from moving focus
      if (e.key === 'Tab') e.preventDefault();
      const wheel = document.getElementById('left-wheel');
      if (wheel) {
        wheel.classList.toggle('expanded');
        // Play hover sound on manual open
        if (wheel.classList.contains('expanded')) {
          playWheelHoverSound();
        }
      }
    }

    // ── Up/Down arrows in terminal input: command history ──
    if ((e.key === 'ArrowUp' || e.key === 'ArrowDown') && e.target.closest('.window-input-area')) {
      const input = e.target;
      if (input.tagName === 'INPUT') {
        const history = state.commandHistory || [];
        if (history.length > 0) {
          if (e.key === 'ArrowUp') {
            state.historyIndex = Math.max(0, (state.historyIndex || history.length) - 1);
            input.value = history[state.historyIndex].text || '';
          } else {
            state.historyIndex = Math.min(history.length, (state.historyIndex || 0) + 1);
            if (state.historyIndex >= history.length) {
              input.value = '';
              state.historyIndex = history.length;
            } else {
              input.value = history[state.historyIndex].text || '';
            }
          }
          e.preventDefault();
        }
      }
    }
  });
}

// ============ PARTICLE SYSTEM ============
function initParticles() {
  const canvas = document.getElementById('particles-canvas');
  if (!canvas) return;

  const ctx = canvas.getContext('2d');
  let particles = [];
  let animationId;

  // Mouse state with smooth interpolation
  const mouse = { x: -1000, y: -1000, tx: -1000, ty: -1000, inCanvas: false };

  function resize() {
    canvas.width = window.innerWidth;
    canvas.height = window.innerHeight;
  }

  // Color themes for particles
  const COLORS = [
    { r: 0, g: 240, b: 255 },
    { r: 0, g: 180, b: 255 },
    { r: 100, g: 100, b: 255 },
    { r: 136, g: 68, b: 255 },
    { r: 0, g: 255, b: 200 },
  ];

  function weightedColorSelect() {
    const r = Math.random();
    if (r < 0.40) return COLORS[0];
    if (r < 0.65) return COLORS[1];
    if (r < 0.80) return COLORS[2];
    if (r < 0.90) return COLORS[3];
    return COLORS[4];
  }

  function createParticles(count = 120) {
    particles = [];
    for (let i = 0; i < count; i++) {
      const color = weightedColorSelect();
      particles.push({
        x: Math.random() * canvas.width,
        y: Math.random() * canvas.height,
        vx: (Math.random() - 0.5) * 0.3,
        vy: (Math.random() - 0.5) * 0.3,
        baseSize: Math.random() * 1.8 + 0.4,
        baseAlpha: Math.random() * 0.45 + 0.08,
        color,
        phase: Math.random() * Math.PI * 2,
        pulseSpeed: 0.003 + Math.random() * 0.008,
        driftX: (Math.random() - 0.5) * 0.0003,
        driftY: (Math.random() - 0.5) * 0.0003,
      });
    }
  }

  function connectParticles() {
    const maxDist = 140;
    for (let i = 0; i < particles.length; i++) {
      if (i % 2 !== 0) continue;
      for (let j = i + 1; j < particles.length; j += 2) {
        const dx = particles[i].x - particles[j].x;
        const dy = particles[i].y - particles[j].y;
        const dist = Math.sqrt(dx * dx + dy * dy);
        if (dist < maxDist) {
          const mx = (particles[i].x + particles[j].x) / 2;
          const my = (particles[i].y + particles[j].y) / 2;
          const mDist = Math.sqrt((mx - mouse.x) ** 2 + (my - mouse.y) ** 2);
          const mouseBoost = mouse.inCanvas
            ? Math.max(0, 1 - mDist / 280) * 0.35
            : 0;
          const alpha = Math.min((1 - dist / maxDist) * 0.12 + mouseBoost, 0.5);
          const lineWidth = 0.3 + mouseBoost * 2;
          ctx.beginPath();
          ctx.moveTo(particles[i].x, particles[i].y);
          ctx.lineTo(particles[j].x, particles[j].y);
          ctx.strokeStyle = `rgba(0, 200, 255, ${alpha})`;
          ctx.lineWidth = lineWidth;
          ctx.stroke();
        }
      }
    }
  }

  function drawMouseGlow() {
    if (!mouse.inCanvas) return;
    const gradient = ctx.createRadialGradient(mouse.x, mouse.y, 0, mouse.x, mouse.y, 160);
    gradient.addColorStop(0, 'rgba(0, 240, 255, 0.04)');
    gradient.addColorStop(0.3, 'rgba(0, 180, 255, 0.02)');
    gradient.addColorStop(0.6, 'rgba(100, 100, 255, 0.01)');
    gradient.addColorStop(1, 'rgba(0, 0, 0, 0)');
    ctx.fillStyle = gradient;
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.beginPath();
    ctx.arc(mouse.x, mouse.y, 4, 0, Math.PI * 2);
    ctx.fillStyle = 'rgba(0, 240, 255, 0.15)';
    ctx.fill();
    ctx.beginPath();
    ctx.arc(mouse.x, mouse.y, 8 + Math.sin(Date.now() * 0.003) * 2, 0, Math.PI * 2);
    ctx.strokeStyle = 'rgba(0, 240, 255, 0.06)';
    ctx.lineWidth = 0.5;
    ctx.stroke();
  }

  function animate() {
    mouse.x += (mouse.tx - mouse.x) * 0.06;
    mouse.y += (mouse.ty - mouse.y) * 0.06;

    // Expose interpolated mouse state for globe trails & other systems
    window._desktopParticleMouse = {
      x: mouse.x / canvas.width,
      y: mouse.y / canvas.height,
      active: mouse.inCanvas,
    };

    ctx.clearRect(0, 0, canvas.width, canvas.height);
    drawMouseGlow();
    particles.forEach(p => {
      if (mouse.inCanvas) {
        const dx = mouse.x - p.x;
        const dy = mouse.y - p.y;
        const dist = Math.sqrt(dx * dx + dy * dy);
        if (dist < 220 && dist > 0) {
          const force = (1 - dist / 220) * 0.012;
          p.vx += (dx / dist) * force;
          p.vy += (dy / dist) * force;
        }
      }
      p.vx += p.driftX;
      p.vy += p.driftY;
      p.vx *= 0.995;
      p.vy *= 0.995;
      const speed = Math.sqrt(p.vx * p.vx + p.vy * p.vy);
      if (speed > 1.2) {
        p.vx = (p.vx / speed) * 1.2;
        p.vy = (p.vy / speed) * 1.2;
      }
      p.x += p.vx;
      p.y += p.vy;
      if (p.x < -30) p.x = canvas.width + 30;
      if (p.x > canvas.width + 30) p.x = -30;
      if (p.y < -30) p.y = canvas.height + 30;
      if (p.y > canvas.height + 30) p.y = -30;
      const now = performance.now();
      const pulse = Math.sin(now * p.pulseSpeed + p.phase) * 0.25 + 0.75;
      let mouseBoost = 0;
      if (mouse.inCanvas) {
        const mDist = Math.sqrt((mouse.x - p.x) ** 2 + (mouse.y - p.y) ** 2);
        mouseBoost = Math.max(0, 1 - mDist / 280) * 0.7;
      }
      const size = p.baseSize * (pulse + mouseBoost * 0.5);
      const alpha = Math.min(p.baseAlpha * (pulse + mouseBoost * 0.9), 0.95);
      ctx.beginPath();
      ctx.arc(p.x, p.y, size * 3.5, 0, Math.PI * 2);
      ctx.fillStyle = `rgba(${p.color.r}, ${p.color.g}, ${p.color.b}, ${alpha * 0.06})`;
      ctx.fill();
      ctx.beginPath();
      ctx.arc(p.x, p.y, size, 0, Math.PI * 2);
      ctx.fillStyle = `rgba(${p.color.r}, ${p.color.g}, ${p.color.b}, ${alpha})`;
      ctx.fill();
      if (mouseBoost > 0.1) {
        ctx.beginPath();
        ctx.arc(p.x, p.y, size * 0.4, 0, Math.PI * 2);
        ctx.fillStyle = `rgba(255, 255, 255, ${alpha * 0.5})`;
        ctx.fill();
      }
    });
    connectParticles();
    animationId = requestAnimationFrame(animate);
  }

  function onMouseMove(e) {
    mouse.tx = e.clientX;
    mouse.ty = e.clientY;
    if (!mouse.inCanvas) mouse.inCanvas = true;
  }

  function onMouseLeave() {
    mouse.inCanvas = false;
  }

  function onTouchMove(e) {
    const touch = e.touches[0];
    if (touch) {
      mouse.tx = touch.clientX;
      mouse.ty = touch.clientY;
      mouse.inCanvas = true;
    }
  }

  function onTouchEnd() {
    mouse.inCanvas = false;
  }

  resize();
  createParticles();
  animate();

  document.addEventListener('mousemove', onMouseMove);
  document.addEventListener('mouseleave', onMouseLeave);
  document.addEventListener('touchmove', onTouchMove, { passive: true });
  document.addEventListener('touchend', onTouchEnd);
  const onResize = () => { resize(); createParticles(); };
  window.addEventListener('resize', onResize);

  return () => {
    cancelAnimationFrame(animationId);
    window.removeEventListener('resize', onResize);
    document.removeEventListener('mousemove', onMouseMove);
    document.removeEventListener('mouseleave', onMouseLeave);
    document.removeEventListener('touchmove', onTouchMove);
    document.removeEventListener('touchend', onTouchEnd);
    window.removeEventListener('resize', resize);
  };
}

// ============ ENHANCED WELCOME LOADING SCREEN ============
let _welcomeProgress = 0;
let _welcomeTimer = null;
let _welcomeBootIndex = 0;
let _welcomeDismissed = false;

const BOOT_LINES = [
  { icon: '🔲', text: 'Loading system kernel...', result: '[OK]', cls: 'boot-ok' },
  { icon: '🧠', text: 'Initializing memory tiers...', result: '[OK]', cls: 'boot-ok' },
  { icon: '⚙', text: 'Mounting filesystems...', result: '[OK]', cls: 'boot-ok' },
  { icon: '🔌', text: 'Configuring network interfaces...', result: '[OK]', cls: 'boot-ok' },
  { icon: '🤖', text: 'Starting AI CEO engine...', result: '[OK]', cls: 'boot-ok' },
  { icon: '👤', text: 'Registering agent modules...', result: '[OK]', cls: 'boot-ok' },
  { icon: '🛡', text: 'Applying security policies...', result: '[OK]', cls: 'boot-ok' },
  { icon: '📡', text: 'Calibrating J.A.R.V.I.S. interface...', result: '[OK]', cls: 'boot-ok' },
  { icon: '🌀', text: 'Syncing holographic display...', result: '[OK]', cls: 'boot-ok' },
  { icon: '✨', text: 'System ready.', result: '[READY]', cls: 'boot-ready' },
];

const PROMPT_MESSAGES = [
  'Initializing AIOS environment...',
  'Establishing secure connection...',
  'Loading desktop interface...',
  'Almost there...',
  'AIOS environment ready.',
];

function initWelcomeScreen() {
  const overlay = document.getElementById('welcome-overlay');
  if (!overlay) return;

  const promptEl = document.getElementById('welcome-prompt');
  const cursorEl = document.getElementById('welcome-prompt-cursor');
  const progressEl = document.getElementById('welcome-progress-fill');
  const bootEl = document.getElementById('boot-sequences');
  const skipBtn = document.getElementById('welcome-skip-btn');
  const connStatus = document.getElementById('welcome-connection-status');

  let totalLines = BOOT_LINES.length;
  let lineDelay = 350; // ms between boot lines

  // --- Typewriter effect on prompt ---
  function typePrompt(text, callback) {
    let i = 0;
    promptEl.textContent = '';
    cursorEl.classList.remove('done');
    function type() {
      if (i < text.length) {
        promptEl.textContent += text[i];
        i++;
        setTimeout(type, 20 + Math.random() * 15);
      } else {
        if (callback) setTimeout(callback, 300);
      }
    }
    type();
  }

  // --- Update progress bar ---
  function updateProgress(pct) {
    _welcomeProgress = Math.min(pct, 100);
    if (progressEl) progressEl.style.width = _welcomeProgress + '%';
  }

  // --- Show next boot line ---
  function showNextBootLine() {
    if (_welcomeDismissed || _welcomeBootIndex >= totalLines) return;

    const line = BOOT_LINES[_welcomeBootIndex];
    const div = document.createElement('div');
    div.className = 'boot-line';
    div.innerHTML = `<span class="boot-line-icon">${line.icon}</span><span class="boot-line-text">${line.text}</span><span class="${line.cls}">${line.result}</span>`;
    bootEl.appendChild(div);

    // Trigger CSS animation via forced reflow
    void div.offsetWidth;
    div.classList.add('visible');

    _welcomeBootIndex++;

    // Update progress (last line = 100%, others proportional)
    const progress = Math.round((_welcomeBootIndex / totalLines) * 100);
    updateProgress(progress);

    // Schedule next line
    const delay = _welcomeBootIndex === totalLines ? 500 : lineDelay;
    _welcomeTimer = setTimeout(showNextBootLine, delay);

    // If last line, auto-dismiss after showing
    if (_welcomeBootIndex >= totalLines) {
      setTimeout(() => {
        dismissWelcome();
      }, 1200);
    }
  }

  // --- Type prompts in sequence ---
  function startPromptSequence() {
    let idx = 0;
    function nextPrompt() {
      if (_welcomeDismissed) return;
      if (idx < PROMPT_MESSAGES.length) {
        typePrompt(PROMPT_MESSAGES[idx], () => {
          idx++;
          setTimeout(nextPrompt, 400);
        });
      }
    }
    nextPrompt();
  }

  // --- Connection status ---
  function updateConnStatus(text) {
    if (connStatus) {
      connStatus.textContent = text;
      connStatus.classList.add('visible');
    }
  }

  // Expose connection callback for WebSocket
  window._welcomeConnected = () => {
    if (_welcomeDismissed) return;
    updateConnStatus('● Connected to AIOS');
    updateProgress(Math.min(_welcomeProgress + 20, 95));
  };

  // --- Dismiss welcome screen ---
  function dismissWelcome() {
    if (_welcomeDismissed) return;
    _welcomeDismissed = true;

    if (_welcomeTimer) {
      clearTimeout(_welcomeTimer);
      _welcomeTimer = null;
    }

    // Finish progress bar
    updateProgress(100);

    // Animate: add dismissed class for smooth opacity fade
    overlay.classList.add('dismissed');

    // Reveal desktop background layers
    document.body.classList.add('welcome-dismissed');

    // After fade completes, hide the overlay
    setTimeout(() => {
      overlay.classList.add('hidden');
      overlay.classList.remove('dismissed');
    }, 700);

    // Completion sound (subtle)
    try {
      const audioCtx = new (window.AudioContext || window.webkitAudioContext)();
      if (audioCtx.state === 'suspended') audioCtx.resume();
      const osc = audioCtx.createOscillator();
      const gain = audioCtx.createGain();
      osc.type = 'sine';
      osc.frequency.setValueAtTime(600, audioCtx.currentTime);
      osc.frequency.exponentialRampToValueAtTime(1200, audioCtx.currentTime + 0.15);
      gain.gain.setValueAtTime(0.05, audioCtx.currentTime);
      gain.gain.exponentialRampToValueAtTime(0.001, audioCtx.currentTime + 0.3);
      osc.connect(gain);
      gain.connect(audioCtx.destination);
      osc.start(audioCtx.currentTime);
      osc.stop(audioCtx.currentTime + 0.3);
    } catch (e) { /* sound optional */ }
  }

  // --- Skip button ---
  skipBtn.addEventListener('click', dismissWelcome);

  // Show skip button after 2.5s
  setTimeout(() => {
    if (!_welcomeDismissed) skipBtn.classList.add('visible');
  }, 2500);

  // Also allow dismissing by clicking anywhere (but not on content)
  overlay.addEventListener('click', (e) => {
    if (e.target === overlay) {
      // Only dismiss if progress is over 30%
      if (_welcomeProgress > 30) {
        dismissWelcome();
      }
    }
  });

  // Start
  startPromptSequence();

  // Small initial delay for boot lines to start after page paints
  setTimeout(showNextBootLine, 200);

  // Show connecting status after 1.5s
  setTimeout(() => {
    if (!_welcomeDismissed) updateConnStatus('⟳ Connecting to server...');
  }, 1500);

  addLog('System', 'Welcome screen initialized', 'success');
}

// ============ INIT ============
document.addEventListener('DOMContentLoaded', () => {
  cacheDOM();
  connectWebSocket();
  initParticles();
  initWelcomeScreen();
  setupStartMenu();
  setupKeyboardShortcuts();
  updateClock();
  setInterval(updateClock, 1000);

  // Initialize desktop shortcut icons
  initDesktopIcons();

  // Initialize dynamic wallpaper
  initDynamicWallpaper();

  // Initialize left semicircle wheel
  initLeftWheel();

  // Initialize sidebar file explorer
  initSidebarFileExplorer();

  // Replace addLog with enhanced version that shows toasts
  const origLog = addLog;
  addLog = function(source, message, level = 'info') {
    origLog(source, message, level);
    if (level !== 'info' || source === 'JARVIS' || message.includes('error') || message.includes('Error') || message.includes('success')) {
      showToast(source, message, level);
    }
  };

  addLog('System', 'AIOS Desktop initialized', 'success');

  // Load TTS voices
  if (window.speechSynthesis) {
    window.speechSynthesis.getVoices();
    window.speechSynthesis.onvoiceschanged = () => {
      window.speechSynthesis.getVoices();
    };
  }

  // Welcome message
  setTimeout(() => {
    addLog('JARVIS', 'All systems operational', 'success');
    setJarvisStatus('STANDBY');
  }, 3000);

  // Initialize Stark Industries Easter egg
  initStarkEasterEgg();

  // Initialize Three.js holographic 3D globe
  // Falls back to Canvas 2D version if Three.js fails
  if (typeof window.initThreeGlobe === 'function') {
    window.initThreeGlobe('hologram-globe');
  } else {
    // Wait a tick for module to load, then try
    setTimeout(() => {
      if (typeof window.initThreeGlobe === 'function') {
        window.initThreeGlobe('hologram-globe');
      } else {
        initHologramGlobe();
      }
    }, 500);
  }

  // Initialize drag-and-drop support
  setupDragAndDrop();

  // Load persistent state
  loadAppState();

  // Command palette input handler
  const paletteInput = document.getElementById('palette-input');
  if (paletteInput) {
    paletteInput.addEventListener('input', (e) => {
      filterPaletteItems(e.target.value);
    });

    paletteInput.addEventListener('keydown', (e) => {
      // Arrow keys and Enter are handled in the global handler
      // Tab closes palette
      if (e.key === 'Tab') {
        closePalette();
        e.preventDefault();
      }
    });
  }

  // Bottom sheet visibility based on screen width
  function updateBottomSheet() {
    const sheet = document.getElementById('bottom-sheet');
    if (!sheet) return;
    if (window.innerWidth <= 768) {
      sheet.style.display = 'flex';
    } else {
      sheet.style.display = 'none';
    }
  }
  updateBottomSheet();
  window.addEventListener('resize', updateBottomSheet);

  // Quick action voice icon sync
  window.toggleTTS = function() {
    const quickIcon = document.getElementById('quick-voice-icon');
    if (quickIcon) quickIcon.textContent = state.ttsEnabled ? '🔊' : '🔇';
  };

  // Save state periodically (every 30 seconds)
  setInterval(saveAppState, 30000);

  // Save state on page unload
  window.addEventListener('beforeunload', saveAppState);

  // Initialize cinematic data stream
  initDataStream();

  // Initialize real telemetry (fetch from server every 5 seconds)
  fetchTelemetry();
  setInterval(fetchTelemetry, 5000);

  // Set initial JARVIS status
  setJarvisStatus('INITIALIZING');

  console.log('%c AIOS J.A.R.V.I.S. Desktop Environment ', 'background:#00f0ff;color:#06060d;font-size:14px;font-weight:bold;padding:4px 8px;border-radius:4px;');
  console.log('%c Stark System — Iron Man Inspired ', 'background:#ff3355;color:#fff;font-size:10px;padding:2px 6px;border-radius:2px;');

});
