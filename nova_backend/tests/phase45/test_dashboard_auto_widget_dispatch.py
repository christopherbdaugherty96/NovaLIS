from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[3]
CHAT_NEWS_PATH = PROJECT_ROOT / "nova_backend" / "static" / "dashboard-chat-news.js"
FRONTEND_CHAT_NEWS_PATH = PROJECT_ROOT / "Nova-Frontend-Dashboard" / "dashboard-chat-news.js"


def _extract_js_function(source: str, name: str) -> str:
    start = source.index(f"function {name}")
    brace_start = source.index("{", start)
    depth = 0
    for idx in range(brace_start, len(source)):
        char = source[idx]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return source[start : idx + 1]
    raise AssertionError(f"Could not extract function {name}")


def test_websocket_open_does_not_dispatch_governed_widget_refreshes():
    source = CHAT_NEWS_PATH.read_text(encoding="utf-8")
    match = re.search(r"ws\.onopen\s*=\s*\(\)\s*=>\s*\{(?P<body>.*?)\};", source, flags=re.DOTALL)
    assert match is not None
    body = match.group("body")
    assert "startWidgetAutoRefresh()" not in body
    assert "scheduleStartupHydration()" not in body


def test_dashboard_refreshes_only_from_explicit_controls():
    source = CHAT_NEWS_PATH.read_text(encoding="utf-8")
    assert 'window.addEventListener("focus", hydrateDashboardWidgets)' not in source
    assert 'if (!document.hidden) hydrateDashboardWidgets();' not in source.split('function startWidgetAutoRefresh()', 1)[0]
    assert 'snapshotRefreshBtn.addEventListener("click", hydrateDashboardWidgets)' in source
    assert 'weatherRefreshBtn.addEventListener("click"' in source
    assert 'newsRefreshBtn.addEventListener("click"' in source


def test_dashboard_stops_auto_refresh_on_socket_close():
    source = CHAT_NEWS_PATH.read_text(encoding="utf-8")
    match = re.search(r"ws\.onclose\s*=\s*\(\)\s*=>\s*\{(?P<body>.*?)\};", source, flags=re.DOTALL)
    assert match is not None
    body = match.group("body")
    assert "stopWidgetAutoRefresh()" in body


def test_dashboard_keepalive_prevents_idle_reconnect_hydration_loop():
    backend_source = CHAT_NEWS_PATH.read_text(encoding="utf-8")
    frontend_source = FRONTEND_CHAT_NEWS_PATH.read_text(encoding="utf-8")

    for source in (backend_source, frontend_source):
        assert "const WS_KEEPALIVE_INTERVAL_MS = 25000;" in source
        assert "function startWsKeepalive()" in source
        assert 'ws.send(JSON.stringify({ type: "ping" }))' in source

        open_match = re.search(r"ws\.onopen\s*=\s*\(\)\s*=>\s*\{(?P<body>.*?)\};", source, flags=re.DOTALL)
        assert open_match is not None
        assert "startWsKeepalive();" in open_match.group("body")

        close_match = re.search(r"ws\.onclose\s*=\s*\(\)\s*=>\s*\{(?P<body>.*?)\};", source, flags=re.DOTALL)
        assert close_match is not None
        assert "stopWsKeepalive();" in close_match.group("body")


def test_dashboard_hidden_tabs_do_not_schedule_reconnect_loop():
    backend_source = CHAT_NEWS_PATH.read_text(encoding="utf-8")
    frontend_source = FRONTEND_CHAT_NEWS_PATH.read_text(encoding="utf-8")
    node = os.environ.get("NODE_EXE") or shutil.which("node")
    if not node:
        pytest.skip("Node.js is required for the dashboard reconnect behavior regression")

    for source in (backend_source, frontend_source):
        reconnect_function = _extract_js_function(source, "scheduleWebSocketReconnect")
        assert 'document.addEventListener("visibilitychange", () => {' in source
        assert "scheduleWebSocketReconnect(0);" in source

        script = f"""
const WebSocket = {{ CONNECTING: 0, OPEN: 1 }};
let ws = null;
let wsReconnectTimer = null;
let document = {{ hidden: true }};
let connectCalls = 0;
let scheduled = [];
function connectWebSocket() {{ connectCalls += 1; }}
function setTimeout(fn, delayMs) {{
  scheduled.push({{ fn, delayMs }});
  return scheduled.length;
}}
function clearTimeout(_) {{}}
{reconnect_function}

scheduleWebSocketReconnect(1200);
if (scheduled.length !== 0) throw new Error("hidden tab scheduled reconnect");

document.hidden = false;
scheduleWebSocketReconnect(1200);
if (scheduled.length !== 1) throw new Error("visible tab did not schedule reconnect once");
scheduled[0].fn();
if (connectCalls !== 1) throw new Error("visible reconnect did not connect once");

scheduleWebSocketReconnect(1200);
if (scheduled.length !== 2) throw new Error("second visible reconnect did not schedule");
document.hidden = true;
scheduled[1].fn();
if (connectCalls !== 1) throw new Error("hidden timeout callback connected");
"""
        subprocess.run([node, "-e", script], check=True)


def test_dashboard_hydration_dispatch_includes_ui_invocation_source():
    source = CHAT_NEWS_PATH.read_text(encoding="utf-8")
    assert 'function requestInlineAssistantAction(text, statusText = "", invocationSource = "ui_surface")' in source
    assert 'sendTrackedChatRequest(clean, "text", invocationSource)' in source


def test_dashboard_handles_run_status_websocket_events():
    source = CHAT_NEWS_PATH.read_text(encoding="utf-8")
    assert 'case "run_status":' in source
    assert "applyOpenClawRunStatusEvent(msg.data || {})" in source


def test_dashboard_pauses_widget_hydration_during_manual_chat_turn():
    source = CHAT_NEWS_PATH.read_text(encoding="utf-8")

    assert "let manualTurnInFlight = false;" in (PROJECT_ROOT / "nova_backend" / "static" / "dashboard.js").read_text(
        encoding="utf-8"
    )
    assert "if (manualTurnInFlight || waitingForAssistant || now < suppressWidgetHydrationUntil) return;" in source
    assert "payload.silent_widget_refresh" in (PROJECT_ROOT / "nova_backend" / "static" / "dashboard-control-center.js").read_text(
        encoding="utf-8"
    )
    assert "clearStartupHydrationTimers();" in source
    assert "stopWidgetAutoRefresh();" in source


def test_dashboard_does_not_clear_manual_turn_until_assistant_reply_arrives():
    source = CHAT_NEWS_PATH.read_text(encoding="utf-8")
    node = os.environ.get("NODE_EXE") or shutil.which("node")
    if not node:
        pytest.skip("Node.js is required for dashboard turn behavior coverage")

    cases = "\n".join(
        re.search(rf'      case "{kind}":.*?(?=^      (?:case |default:))', source, re.S | re.M)[0]
        for kind in ("chat", "chat_done", "chat_stream", "error")
    )
    helpers = "\n".join(
        _extract_js_function(source, name)
        for name in (
            "finalizeStreamBubble", "clearActiveManualTurn", "beginTrackedChatTurn",
            "sendTrackedChatRequest", "stopCurrentTurn", "requestInlineAssistantAction",
            "requestDeepSeekSecondOpinion",
        )
    )
    abandon_guard = next(line for line in source.splitlines() if "abandonedTurns.has(msg.turn_id)" in line)
    quick_take_handlers = "\n".join(
        re.search(rf'{button}\.addEventListener\("click", (\(\) => \{{.*?\n\s*\}})\);', source, re.S)[1]
        .join((f"const {button}Click = ", ";"))
        for button in ("summarizeBtn", "summarizeCategoryBtn")
    )
    script = """
const assert = require("node:assert/strict");
let activeManualTurnId, manualTurnInFlight, manualTurnAssistantSeen, manualTurnStartedAt;
let workflowFocusState, waitingForAssistant, terminal;
let activeTurnExceedsInputLimit, manualTurnTerminalState, suppressWidgetHydrationUntil, composerBusy;
let manualTurnCounter = 0, queuedUserMessages = [], sent = [];
let simulateQueue = false;
const abandonedTurns = new Set();
const ABANDON_STATUS_MESSAGE = "Stopped waiting.";
const _streamBubbles = new Map();
function reset() {
  activeManualTurnId = "current";
  manualTurnInFlight = true;
  manualTurnAssistantSeen = false;
  manualTurnStartedAt = Date.now();
  workflowFocusState = {awaitingResponse: true, now: "Waiting"};
  waitingForAssistant = false;
  activeTurnExceedsInputLimit = false;
  composerBusy = false;
  terminal = "";
  _streamBubbles.clear();
}
function markManualTurnTerminal(status) { terminal = status; }
function clearManualTurnTimeout() {}
function scheduleManualTurnTimeout() {}
function clearStartupHydrationTimers() {}
function stopWidgetAutoRefresh() {}
function setChatComposerBusy(busy) { composerBusy = busy; }
function setLoadingHint() {}
function setThinkingBar() {}
function reconnectForStop() {}
function tryRouteLiveHelpCommand() { return false; }
function loadingHintForInput() { return "Loading"; }
function updateWorkflowFocusProgress() {}
function updateWorkflowFocusFromUserInput() { workflowFocusState = {awaitingResponse: true, now: "Loading"}; }
function safeWSSend(payload) { sent.push(payload); return !simulateQueue; }
function updateWorkflowFocusFromAssistant(message) {
  if (workflowFocusState.awaitingResponse) {
    workflowFocusState.now = message;
    workflowFocusState.awaitingResponse = false;
  }
}
function updateWorkflowFocusFromError(message) { updateWorkflowFocusFromAssistant(message); }
function appendChatMessage() {}
function startWidgetAutoRefresh() {}
function renderWorkflowFocusWidget() {}
function translateError(_code, message) { return message; }
function appendStreamChunk(text, id) {
  if (!_streamBubbles.has(id)) {
    _streamBubbles.set(id, {chunks: [], span: {}, div: {classList: {remove() {}}}});
  }
  _streamBubbles.get(id).chunks.push(text);
}
function appendLinkedText() {}
function shouldCollapseMessage() { return false; }
function appendTrustStrip() {}
function appendUsageStrip() {}
function addMessageUtilities() {}
function appendAssistantActions() {}
""" + helpers + "\n" + quick_take_handlers + """
function receive(msg) {
""" + abandon_guard + """
switch (msg.type) {
""" + cases + """
}}
const send = (type, turn_id, message, code) => receive({type, turn_id, message, text: message, code});
reset();
send("chat", undefined, "Background");
send("chat", "old", "Stale");
send("chat_stream", "old", "Stale stream");
send("error", "old", "Stale error");
send("chat_done", "old");
send("chat_done", "current");
assert.equal(terminal, "");
assert.equal(workflowFocusState.now, "Waiting");
send("chat", "current", "Actual reply");
send("chat_done", "current");
assert.equal(terminal, "Completed");
assert.equal(workflowFocusState.now, "Actual reply");
for (const hosted_attempt_state of ["denied", "uncertain", "settled"]) {
  reset();
  send("chat", "current", "The simulated pilot did not complete.");
  receive({
    type: "chat_done", turn_id: "current",
    usage_meta: {
      route: "offline_hosted_pilot", hosted_attempt_state,
      hosted_response_success: false, summary: `Simulated ${hosted_attempt_state} outcome.`,
    },
  });
  assert.equal(terminal, "Failed");
  assert.equal(workflowFocusState.status, "Needs adjustment");
  assert.equal(workflowFocusState.now, `Simulated ${hosted_attempt_state} outcome.`);
}
reset();
send("chat_stream", "current", "Actual ");
send("chat_stream", "current", "stream");
send("chat_done", "current");
assert.equal(terminal, "Completed");
assert.equal(workflowFocusState.now, "Actual stream");
reset();
send("error", "current", "Model unavailable");
assert.equal(terminal, "Failed");
assert.equal(workflowFocusState.now, "Model unavailable");

reset();
setChatComposerBusy(true);
sendTrackedChatRequest("Short");
send("error", undefined, "Unrelated oversized frame", "input_too_long");
assert.equal(composerBusy, true);
sendTrackedChatRequest("é".repeat(2100));
send("error", undefined, "Unrelated error", "invalid_json");
send("error", "old", "Old rejection", "input_too_long");
assert.equal(composerBusy, true);
send("error", undefined, "Input rejected", "input_too_long");
assert.equal(terminal, "Failed");
assert.equal(composerBusy, false);
assert.equal(workflowFocusState.now, "Input rejected");

for (const [start, source] of [
  [() => requestInlineAssistantAction("summary of article 1"), "ui_surface"],
  [requestDeepSeekSecondOpinion, "deepseek_button"],
]) {
  reset();
  clearActiveManualTurn();
  start();
  const id = sent.at(-1).turn_id;
  assert.ok(id);
  assert.equal(sent.at(-1).invocation_source, source);
  send("chat", undefined, "Background");
  send("chat", "old", "Stale");
  send("chat_done", undefined);
  assert.equal(workflowFocusState.now, "Loading");
  send("chat", id, "Actual inline response");
  send("chat_done", id);
  assert.equal(workflowFocusState.now, "Actual inline response");
  assert.equal(composerBusy, false);
  start();
  send("error", sent.at(-1).turn_id, "Inline request failed");
  assert.equal(workflowFocusState.now, "Inline request failed");
  assert.equal(composerBusy, false);
}

reset();
queuedUserMessages = [{turn_id: "current"}, {turn_id: "other"}];
stopCurrentTurn();
assert.equal(workflowFocusState.status, "Stopped");
assert.equal(workflowFocusState.awaitingResponse, false);
assert.equal(composerBusy, false);
assert.deepEqual(queuedUserMessages, [{turn_id: "other"}]);
send("chat", "current", "Abandoned reply");
send("chat_done", "current");
send("error", undefined, "Unrelated error", "invalid_json");
assert.equal(workflowFocusState.now, ABANDON_STATUS_MESSAGE);
assert.equal(terminal, "Stopped");

const storyIndex = 1, categoryKey = "tech", titleText = "Tech", bucket = {};
const latestNewsItems = [], latestNewsCategories = {};
const latestNewsSummaryState = {pendingStories: {}, pendingCategories: {}};
const $ = () => null;
let renders = 0;
function renderNewsWidget() { renders += 1; }
function renderNewsCategoryPage() { renders += 1; }
reset();
const priorSendCount = sent.length;
summarizeBtnClick();
summarizeCategoryBtnClick();
assert.equal(sent.length, priorSendCount);
assert.equal(renders, 0);
assert.deepEqual(latestNewsSummaryState, {pendingStories: {}, pendingCategories: {}});
clearActiveManualTurn();
summarizeBtnClick();
assert.equal(latestNewsSummaryState.pendingStories[storyIndex], true);
assert.equal(sent.at(-1).text, "summary of article 1");
assert.equal(renders, 1);
clearActiveManualTurn();
simulateQueue = true;
summarizeCategoryBtnClick();
assert.equal(latestNewsSummaryState.pendingCategories[categoryKey], true);
assert.equal(sent.at(-1).text, "summarize tech news");
assert.equal(renders, 2);
"""
    result = subprocess.run([node, "-"], input=script, text=True, capture_output=True, check=False)
    assert result.returncode == 0, result.stderr


def test_dashboard_blocks_overlapping_manual_chat_sends():
    source = CHAT_NEWS_PATH.read_text(encoding="utf-8")

    assert "if (waitingForAssistant || manualTurnInFlight)" in source
    assert "Nova is still working on this. Please wait before sending another message. Nothing new has run from this extra send." in source
    assert "function setChatComposerBusy(isBusy)" in source
    assert "input.disabled = busy;" in source
    assert "sendBtn.disabled = busy;" in source


def test_dashboard_sends_and_filters_manual_turn_ids():
    source = CHAT_NEWS_PATH.read_text(encoding="utf-8")
    state_source = (PROJECT_ROOT / "nova_backend" / "static" / "dashboard.js").read_text(encoding="utf-8")

    assert "let activeManualTurnId = \"\";" in state_source
    assert "activeManualTurnId = `ui-turn-${manualTurnStartedAt}-${manualTurnCounter}`;" in source
    assert "turn_id: activeManualTurnId" in source
    assert "msg.turn_id && msg.turn_id !== activeManualTurnId" in source


def test_dashboard_dedupes_repeated_assistant_text_within_turn():
    source = CHAT_NEWS_PATH.read_text(encoding="utf-8")
    state_source = (PROJECT_ROOT / "nova_backend" / "static" / "dashboard.js").read_text(encoding="utf-8")

    assert "let lastAssistantTurnKey = \"\";" in state_source
    assert "role === \"assistant\" && activeManualTurnId" in source
    assert "const turnKey = `${activeManualTurnId}:${msgText.trim()}`;" in source
    assert "if (turnKey && turnKey === lastAssistantTurnKey) return;" in source


def test_dashboard_surfaces_unsupported_widget_messages():
    source = CHAT_NEWS_PATH.read_text(encoding="utf-8")

    assert "function renderUnsupportedWidgetEvent(msg)" in source
    assert "Unsupported dashboard message" in source  # console-only internal diagnostic
    assert "Nova could not understand that dashboard request. Nothing was executed." in source
    assert "I couldn't retrieve connection status right now. Nothing was executed." in source
    assert "renderUnsupportedWidgetEvent(msg);" in source


def test_dashboard_unsupported_widget_fallback_is_mirrored_to_frontend_copy():
    backend_source = CHAT_NEWS_PATH.read_text(encoding="utf-8")
    frontend_source = FRONTEND_CHAT_NEWS_PATH.read_text(encoding="utf-8")

    for expected in (
        "function renderUnsupportedWidgetEvent(msg)",
        "Unsupported dashboard message",
        "Nova could not understand that dashboard request. Nothing was executed.",
        "I couldn't retrieve connection status right now. Nothing was executed.",
        "renderUnsupportedWidgetEvent(msg);",
    ):
        assert expected in backend_source
        assert expected in frontend_source


def test_dashboard_manual_submit_binding_is_single_use():
    source = CHAT_NEWS_PATH.read_text(encoding="utf-8")

    assert 'if (sendBtn && sendBtn.dataset.bound !== "1")' in source
    assert 'sendBtn.dataset.bound = "1";' in source
    assert 'sendBtn.addEventListener("click", sendChat);' in source
