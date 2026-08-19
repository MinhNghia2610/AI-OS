# Terminal Dashboard (TUI)

> **📝 Status:** ✅ Implemented — native full-screen terminal desktop environment

---

## Overview

The AIOS Terminal Dashboard is a **native full-screen desktop environment for the terminal** — the TUI counterpart to the web-based JARVIS interface. Built on [Textual](https://textual.textualize.io/), it provides window management, a file browser, process manager, network monitor, system monitor, taskbar, start menu, and AI agent integration — all inside a terminal emulator.

It embodies **ADR-012 (Interface Parity)**: the terminal is a first-class desktop environment, not a CLI afterthought.

## Launch

```bash
# Via the aios CLI
aios desktop

# Or directly
python -m aios.tui.app
```

## Key Features

- **Window management** — floating, resizable windows with titlebars, minimize/maximize/close buttons, focus management, and z-order stacking
- **Alt+Tab window switcher** — modal overlay for cycling between open windows
- **Taskbar** — start menu button, open-window buttons, system tray (CPU/MEM), clock
- **Start menu** — searchable app launcher with F1–F5 quick launch
- **File Browser** — filesystem tree with expandable directories
- **Process Manager** — view running processes
- **Network Monitor** — network interfaces and traffic
- **System Monitor** — CPU, memory, disk gauges (pinned top-right)
- **AI Agent Dashboard** — live AI CEO status, agent stats, task progress
- **Code Review Dashboard** — live review results consumed from the Event Bus
- **Command Terminal** — embedded terminal that sends commands to the AI CEO
- **Keyboard shortcuts** — Ctrl+Alt+T/F/P/N/M/A/R for apps, F1 start menu, Ctrl+Q quit

## Architecture

```
AIOSTUI (Textual App)
    │
    └── DesktopScreen
        ├── WindowManager ── AIOSWindow (floating, resizable)
        │     ├── FileBrowser        (widget)
        │     ├── ProcessManager     (widget)
        │     ├── NetworkMonitor     (widget)
        │     ├── SystemMonitorGrid  (widget)
        │     ├── CodeReviewDashboard(widget, event-bus driven)
        │     └── CommandTerminalContent (AI CEO terminal)
        ├── Taskbar (start menu + windows + tray + clock)
        └── StartMenu (modal, searchable)
```

## Implementation

The TUI is implemented in `aios/tui/`:

| Component | File | Description |
|---|---|---|
| **AIOSTUI** | `app.py` | Main Textual App — installs the desktop screen, applies desktop CSS |
| **run_tui()** | `app.py` | Entry point (launched by `aios desktop`) |
| **CommandTerminalContent** | `app.py` | Terminal widget embedding the AI CEO command interface |
| **DesktopScreen** | `desktop.py` | Main desktop screen — window manager, taskbar, bindings |
| **Taskbar** | `desktop.py` | Start button, window buttons, system tray, clock |
| **StartMenu** | `desktop.py` | Searchable modal app launcher (F1–F5 quick launch) |
| **AIOSDesktopState** | `desktop.py` | Shared desktop state (AI CEO instance, agent stats) |
| **WindowManager** | `window_manager.py` | Window lifecycle: create, focus, close, minimize, restore, z-order |
| **AIOSWindow** | `window_manager.py` | Floating window container with titlebar + controls |
| **WindowState** | `window_manager.py` | Window geometry/state data model |
| **WindowSwitcher** | `window_manager.py` | Alt+Tab modal overlay |
| **FileBrowser** | `widgets.py` | Filesystem tree browser |
| **ProcessManager** | `widgets.py` | Running-process viewer |
| **NetworkMonitor** | `widgets.py` | Network interface and traffic monitor |
| **SystemMonitorGrid** | `widgets.py` | CPU/memory/disk gauges |
| **CodeReviewDashboard** | `widgets.py` | Live code review results from the event bus |

## Keyboard Bindings

| Shortcut | Action |
|---|---|
| `F1` / `Super+M` | Open Start Menu |
| `Alt+Tab` | Window switcher |
| `Ctrl+Alt+T` | Terminal |
| `Ctrl+Alt+F` | File Browser |
| `Ctrl+Alt+P` | Process Manager |
| `Ctrl+Alt+N` | Network Monitor |
| `Ctrl+Alt+M` | System Monitor |
| `Ctrl+Alt+A` | Agent Dashboard |
| `Ctrl+Alt+R` | Code Review Dashboard |
| `Ctrl+Q` | Quit Desktop |
| `Esc` | Focus desktop / close modal |

## Related Components

| Component | Relationship |
|---|---|
| [AI CEO](AI_CEO.md) | Terminal embeds CEO command interface; agent dashboard reads CEO state |
| [Event Bus](EVENT_BUS.md) | Code Review Dashboard subscribes to review events |
| [Applications](APPS.md) | Start menu launches app windows |
| [JARVIS](../phases/PHASE_5_DESKTOP.md) | Web-based counterpart interface (interface parity, ADR-012) |
