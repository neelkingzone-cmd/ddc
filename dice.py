# dice_blocker_dashboard_full.py
# Full Dashboard — Pyrogram 2.0.106 / Python 3.14 compatible
# License-login (license.json with {"keys":[...], ...})
# Live logs show ONLY dice-related events

import os
import sys
import types
import time
import json
import threading
import asyncio

# -----------------------
# PYROGRAM SYNC WORKAROUND
# -----------------------
fake_sync = types.ModuleType("pyrogram.sync")

async def _fake_idle():
    await asyncio.Event().wait()

def _fake_compose(*args, **kwargs):
    return args

fake_sync.idle = _fake_idle
fake_sync.compose = _fake_compose
sys.modules["pyrogram.sync"] = fake_sync
# -----------------------

from pyrogram import Client, filters
from flask import Flask, render_template_string, request, redirect, url_for, session, jsonify
from flask_socketio import SocketIO, emit

# --------------------------
# Configuration / Defaults
# --------------------------
APP_SECRET = os.environ.get('APP_SECRET', 'supersecretkey')
CONFIG_FILE = 'config.json'
LICENSE_FILE = 'license.json'  # expected format: {"keys":["KEY1","KEY2"], ...}
LOG_HISTORY_LIMIT = 500

app = Flask(__name__)
app.secret_key = APP_SECRET
socketio = SocketIO(app, cors_allowed_origins='*')  # use eventlet/gevent in production

# In-memory runtime state
state = {
    'bot_thread': None,
    'bot_running': False,
    'logs': [],         # general internal logs (not emitted)
    'dice_logs': [],    # only dice-related logs (emitted & shown)
    'client_obj': None,
    'bot_loop': None,
    'bot_stop_event': None
}

# --------------------------
# Helpers for logging
# --------------------------
def append_log_internal(msg):
    """Store internal logs (not shown on live UI)."""
    timestamp = time.strftime('%Y-%m-%d %H:%M:%S')
    entry = f"[{timestamp}] {msg}"
    state['logs'].append(entry)
    if len(state['logs']) > LOG_HISTORY_LIMIT:
        state['logs'].pop(0)

def emit_dice_log(msg):
    """Store and emit dice-related log (these are the only logs shown on dashboard)."""
    timestamp = time.strftime('%Y-%m-%d %H:%M:%S')
    entry = f"[{timestamp}] {msg}"
    state['dice_logs'].append(entry)
    if len(state['dice_logs']) > LOG_HISTORY_LIMIT:
        state['dice_logs'].pop(0)
    try:
        socketio.emit('new_log', {'log': entry})
    except Exception:
        pass

# --------------------------
# Config helpers
# --------------------------
def load_config():
    if not os.path.exists(CONFIG_FILE):
        default = {
            'api_id': '',
            'api_hash': '',
            'session_string': '',
            'block_faces': [6, 6],
            'group_id': ''
        }
        with open(CONFIG_FILE, 'w') as f:
            json.dump(default, f, indent=2)
        return default
    with open(CONFIG_FILE, 'r') as f:
        return json.load(f)

def save_config(cfg):
    with open(CONFIG_FILE, 'w') as f:
        json.dump(cfg, f, indent=2)

# --------------------------
# License validation
# --------------------------
def read_license_file():
    """Return dict from license.json or None."""
    if not os.path.exists(LICENSE_FILE):
        return None
    try:
        with open(LICENSE_FILE, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return None

def validate_license(key):
    data = read_license_file()
    if not data:
        return False
    keys = data.get('keys') or []
    return key in keys

# --------------------------
# LOGIN (license-only)
# --------------------------
LOGIN_HTML = '''
<!doctype html>
<html>
<head>
  <title>License Login — Telegram Dice Blocker</title>
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <style>
    body { background:#0b0b0b; color:#eee; font-family:Inter, system-ui; }
    .card { max-width:420px; margin:80px auto; padding:24px; border-radius:12px; background: linear-gradient(180deg,#150000, #2b0000); box-shadow:0 10px 30px rgba(0,0,0,0.6); border:1px solid rgba(255,0,0,0.08)}
    h1 { color:#ff3b3b; text-align:center; margin-bottom:10px }
    input[type=text] { width:100%; padding:10px; margin:6px 0 12px 0; border-radius:8px; border:1px solid #2b2b2b; background:#111; color:#fff }
    button { width:100%; padding:10px; border-radius:10px; background:#ff3b3b; color:#fff; border:0; font-weight:700 }
    .error { color:#ffb3b3; background:#3a0000; padding:8px; border-radius:8px; margin-bottom:10px; text-align:center }
    .small { font-size:12px; color:#ccc; text-align:center; margin-top:8px }
  </style>
</head>
<body>
  <div class="card">
    <h1>Telegram Dice Blocker</h1>
    {% if error %}
      <div class="error">{{ error }}</div>
    {% endif %}
    <form method="post">
      <label>License Key</label>
      <input type="text" name="license_key" placeholder="Enter license key" required>
      <button type="submit">Login</button>
      <div class="small">Designed by <code>Dev0x0</code> with love</div>
    </form>
  </div>
</body>
</html>
'''

@app.route('/login', methods=['GET', 'POST'])
def login():
    error = None
    if request.method == 'POST':
        license_key = request.form.get('license_key', '').strip()
        if validate_license(license_key):
            session['license'] = license_key
            return redirect(url_for('dashboard'))
        else:
            error = 'Invalid license key'
    return render_template_string(LOGIN_HTML, error=error)

@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login'))

# --------------------------
# Dashboard and APIs
# --------------------------
DASH_HTML = '''
<!doctype html>
<html>
<head>
  <title>Dice Blocker — Neon Dashboard</title>
  <meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1">

  <style>
    :root {
      --pink: #ff2e63;
      --neon: #ff4fa3;
      --deep: #050505;
      --glass: rgba(255,255,255,0.06);
      --card: rgba(20,20,20,0.45);
      --txt: #f5f5f5;
      --sub: #c7c7c7;
      --border: rgba(255, 46, 99, 0.35);
    }

    body {
      margin: 0;
      background: radial-gradient(circle at top, #120010, #000000 70%);
      font-family: "Inter", system-ui;
      color: var(--txt);
      overflow-x: hidden;
      user-select: none;
    }

    /* HEADER */
    .top {
      padding: 18px;
      display: flex;
      justify-content: space-between;
      align-items: center;
      background: rgba(0,0,0,0.45);
      border-bottom: 1px solid rgba(255,255,255,0.05);
      backdrop-filter: blur(14px);
      position: sticky;
      top: 0;
      z-index: 200;
    }

    .title {
      font-size: 20px;
      font-weight: 800;
      background: linear-gradient(90deg, var(--pink), var(--neon));
      -webkit-background-clip: text;
      color: transparent;
    }

    /* User Icon */
    .user {
      width: 38px;
      height: 38px;
      border-radius: 50%;
      background: linear-gradient(135deg, var(--pink), var(--neon));
      display: flex;
      justify-content: center;
      align-items: center;
      font-size: 15px;
      font-weight: 700;
      box-shadow: 0 0 10px rgba(255,0,80,0.5);
    }

    .logout {
      color: #ff9bb6;
      font-size: 13px;
      margin-left: 8px;
      text-decoration: none;
    }

    /* SCREENS */
    .screen {
      display: none;
      padding-bottom: 80px;
      animation: fade 0.35s ease forwards;
    }

    .screen.active {
      display: block;
    }

    @keyframes fade {
      from { opacity: 0; transform: translateY(10px); }
      to   { opacity: 1; transform: translateY(0); }
    }

    /* CARDS */
    .panel {
      background: var(--card);
      backdrop-filter: blur(16px);
      margin: 16px;
      padding: 18px;
      border-radius: 20px;
      border: 1px solid var(--border);
      box-shadow: 0 0 25px rgba(255,0,120,0.12);
      animation: pop 0.45s ease;
    }

    @keyframes pop {
      from { transform: scale(0.95); opacity: 0; }
      to   { transform: scale(1); opacity: 1; }
    }

    h3 {
      margin-top: 0;
      font-size: 18px;
      font-weight: 700;
      color: var(--pink);
    }

    /* FORM FIELDS */
    label {
      display: block;
      margin: 10px 0 6px;
      font-size: 13px;
      color: var(--sub);
    }

    input, textarea, select {
      width: 100%;
      padding: 14px;
      background: rgba(0,0,0,0.55);
      color: var(--txt);
      border-radius: 12px;
      border: 1px solid #333;
      font-size: 15px;
      transition: 0.25s;
      outline: none;
    }

    input:focus, textarea:focus, select:focus {
      border-color: var(--neon);
      box-shadow: 0 0 10px rgba(255,0,120,0.28);
    }

    button {
      width: 100%;
      margin-top: 14px;
      padding: 15px;
      font-size: 15px;
      font-weight: 700;
      border: none;
      border-radius: 14px;
      background: linear-gradient(45deg, var(--pink), var(--neon));
      color: white;
      box-shadow: 0 0 18px rgba(255,0,100,0.35);
      transition: 0.2s;
    }

    button:active {
      transform: scale(0.96);
      opacity: 0.7;
    }

    /* LOGS */
    .logs {
      height: 62vh;
      padding: 14px;
      background: rgba(0,0,0,0.6);
      border-radius: 14px;
      border: 1px solid rgba(255,255,255,0.05);
      overflow-y: auto;
      font-family: monospace;
      font-size: 13px;
    }

    .logs div {
      padding: 5px 0;
      border-bottom: 1px solid rgba(255,255,255,0.04);
    }

    /* BOTTOM NAV */
    .bottom-nav {
      position: fixed;
      bottom: 0;
      left: 0;
      right: 0;
      height: 70px;
      background: rgba(0,0,0,0.65);
      backdrop-filter: blur(14px);
      display: flex;
      justify-content: space-around;
      align-items: center;
      border-top: 1px solid rgba(255,255,255,0.05);
      z-index: 300;
    }

    .nav-btn {
      text-align: center;
      font-size: 12px;
      color: #aaa;
      flex: 1;
    }

    .nav-btn.active {
      color: var(--pink);
      font-weight: 700;
      transform: scale(1.15);
    }

    .nav-btn i {
      display: block;
      font-size: 20px;
      margin-bottom: 3px;
    }

    @media (min-width: 650px) {
      body { max-width: 450px; margin: auto; }
    }
  </style>

  <script src="https://cdnjs.cloudflare.com/ajax/libs/socket.io/4.5.4/socket.io.min.js"></script>
</head>
<body>

  <!-- HEADER -->
  <div class="top">
    <div class="title">🎲 Dice Blocker</div>
    <div style="display:flex;align-items:center;">
      <span class="status" id="bot_state">{{ 'Running' if bot_running else 'Stopped' }}</span>
      <div class="user">U</div>
      <a class="logout" href="/logout">Logout</a>
    </div>
  </div>

  <!-- DASHBOARD -->
  <div id="screen_dashboard" class="screen active">
    <div class="panel">
      <h3>Overview</h3>
      <p style="color:var(--sub);font-size:14px;">Monitor bot activity and access tools quickly.</p>
    </div>
  </div>

  <!-- BOT SETTINGS -->
  <div id="screen_bot" class="screen">
    <div class="panel">
      <h3>Bot Settings</h3>

      <form id="settings_form">
        <label>API ID</label>
        <input type="text" name="api_id" value="{{ cfg.api_id }}">

        <label>API HASH</label>
        <input type="text" name="api_hash" value="{{ cfg.api_hash }}">

        <label>SESSION STRING</label>
        <textarea rows="3" name="session_string">{{ cfg.session_string }}</textarea>

        <label>Group Chat ID</label>
        <input type="text" name="group_id" value="{{ cfg.group_id }}">

        <div style="display:flex; gap:14px;">
          <div style="flex:1">
            <label>Block Face #1</label>
            <select name="face1">
              {% for i in range(1,7) %}
              <option value="{{ i }}" {% if cfg.block_faces[0]==i %}selected{% endif %}>{{ i }}</option>
              {% endfor %}
            </select>
          </div>

          <div style="flex:1">
            <label>Block Face #2</label>
            <select name="face2">
              {% for i in range(1,7) %}
              <option value="{{ i }}" {% if cfg.block_faces[1]==i %}selected{% endif %}>{{ i }}</option>
              {% endfor %}
            </select>
          </div>
        </div>

        <button type="button" onclick="saveSettings()">Save Settings</button>
        <button type="button" onclick="startBot()">Start Bot</button>
        <button type="button" onclick="stopBot()">Stop Bot</button>
      </form>
    </div>
  </div>

  <!-- LOGS -->
  <div id="screen_logs" class="screen">
    <div class="panel">
      <h3>Live Logs</h3>
      <div id="logs" class="logs">
        {% for l in dice_logs %}
        <div>{{ l }}</div>
        {% endfor %}
      </div>
    </div>
  </div>

  <!-- NAVIGATION -->
  <div class="bottom-nav">
    <div class="nav-btn active" onclick="showScreen('dashboard')">
      <i>🏠</i> Home
    </div>
    <div class="nav-btn" onclick="showScreen('bot')">
      <i>🤖</i> Bot
    </div>
    <div class="nav-btn" onclick="showScreen('logs')">
      <i>📜</i> Logs
    </div>
  </div>

  <script>
    function showScreen(screen) {
      document.querySelectorAll(".screen").forEach(s => s.classList.remove("active"));
      document.querySelectorAll(".nav-btn").forEach(b => b.classList.remove("active"));

      document.getElementById("screen_" + screen).classList.add("active");
      event.target.closest(".nav-btn").classList.add("active");
    }

    /* Socket Logs */
    const socket = io();
    const logsEl = document.getElementById("logs");

    socket.on("new_log", d => {
      const div = document.createElement("div");
      div.textContent = d.log;
      logsEl.appendChild(div);
      logsEl.scrollTop = logsEl.scrollHeight;
    });

    function saveSettings() {
      const data = new FormData(document.getElementById("settings_form"));
      fetch("/save_settings", { method: "POST", body: data })
        .then(r => r.json())
        .then(j => alert(j.ok ? "Saved" : "Error"));
    }

    function startBot() {
      fetch("/start_bot", { method: "POST" }).then(r => r.json());
      document.getElementById("bot_state").textContent = "Starting...";
    }

    function stopBot() {
      fetch("/stop_bot", { method: "POST" }).then(r => r.json());
      document.getElementById("bot_state").textContent = "Stopping...";
    }
  </script>

</body>
</html>



'''

@app.route('/')
def index():
    if not session.get('license'):
        return redirect(url_for('login'))
    return redirect(url_for('dashboard'))

@app.route('/dashboard')
def dashboard():
    if not session.get('license'):
        return redirect(url_for('login'))
    cfg = load_config()
    return render_template_string(DASH_HTML, cfg=cfg, dice_logs=state['dice_logs'], bot_running=state['bot_running'])

# --------------------------
# Settings / control endpoints
# --------------------------
@app.route('/save_settings', methods=['POST'])
def save_settings():
    if not session.get('license'):
        return jsonify({'ok': False, 'error': 'not logged in'})
    cfg = load_config()
    cfg['api_id'] = request.form.get('api_id', '').strip()
    cfg['api_hash'] = request.form.get('api_hash', '').strip()
    cfg['session_string'] = request.form.get('session_string', '').strip()
    try:
        f1 = int(request.form.get('face1'))
        f2 = int(request.form.get('face2'))
        if f1 < 1 or f1 > 6 or f2 < 1 or f2 > 6:
            raise ValueError
        cfg['block_faces'] = [f1, f2]
    except Exception:
        return jsonify({'ok': False, 'error': 'faces must be integers 1-6'})
    cfg['group_id'] = request.form.get('group_id', '').strip()
    save_config(cfg)
    append_log_internal('Settings saved')
    return jsonify({'ok': True})

@app.route('/start_bot', methods=['POST'])
def start_bot_route():
    if not session.get('license'):
        return jsonify({'ok': False, 'error': 'not logged in'})
    if state['bot_running']:
        return jsonify({'ok': False, 'error': 'bot already running'})
    cfg = load_config()
    if not cfg.get('api_id') or not cfg.get('api_hash') or not cfg.get('session_string'):
        return jsonify({'ok': False, 'error': 'api_id/api_hash/session required'})
    if not cfg.get('group_id'):
        return jsonify({'ok': False, 'error': 'group_id required'})
    t = threading.Thread(target=run_bot_thread, args=(cfg,), daemon=True)
    state['bot_thread'] = t
    t.start()
    append_log_internal('Bot thread started')
    return jsonify({'ok': True})

@app.route('/stop_bot', methods=['POST'])
def stop_bot_route():
    if not session.get('license'):
        return jsonify({'ok': False, 'error': 'not logged in'})
    if state.get('bot_loop') and state.get('bot_stop_event'):
        try:
            state['bot_loop'].call_soon_threadsafe(state['bot_stop_event'].set)
            return jsonify({'ok': True})
        except Exception as e:
            append_log_internal(f'Error signalling stop: {e}')
            return jsonify({'ok': False, 'error': str(e)})
    else:
        state['bot_running'] = False
        state['client_obj'] = None
        return jsonify({'ok': True})

@app.route('/logs')
def get_logs():
    if not session.get('license'):
        return jsonify({'ok': False, 'error': 'not logged in'})
    return jsonify({'ok': True, 'logs': state['dice_logs']})

# --------------------------
# Pyrogram bot runner
# --------------------------
def run_bot_thread(cfg):
    append_log_internal('Bot thread starting')
    state['bot_running'] = True

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    state['bot_loop'] = loop
    stop_event = asyncio.Event()
    state['bot_stop_event'] = stop_event

    api_id = cfg.get('api_id')
    api_hash = cfg.get('api_hash')
    session_str = cfg.get('session_string')
    blocked_faces = cfg.get('block_faces', [6, 6])
    target_group = cfg.get('group_id')

    try:
        api_id_int = int(api_id)
    except Exception:
        api_id_int = None

    if not api_id_int or not api_hash or not session_str:
        append_log_internal('Invalid API credentials — aborting bot start')
        state['bot_running'] = False
        state['bot_loop'] = None
        state['bot_stop_event'] = None
        return

    EMOJI = '🎲'

    client = Client(name='dashboard_controlled', api_id=api_id_int, api_hash=api_hash, session_string=session_str)

    @client.on_message(filters.dice & filters.group)
    async def on_dice(c, m):
        try:
            if m.dice.emoji != EMOJI:
                return
            if str(m.chat.id) != str(target_group) and str(target_group).strip() != '':
                return

            value = m.dice.value
            user_label = (m.from_user.first_name if m.from_user and m.from_user.first_name else 'unknown')

            emit_dice_log(f"Rolled {value} by {user_label} in {m.chat.id}")

            if value not in blocked_faces:
                emit_dice_log(f"Allowed: {value}")
                return

            try:
                await c.delete_messages(m.chat.id, m.id)
                emit_dice_log(f"Blocked: {value} (deleted)")
            except Exception as e:
                append_log_internal(f"Failed to delete original message: {e}")
                return

            # ----------------------------
            # SUPER FAST MODE APPLIED HERE
            # ----------------------------
            reroll_limit = 50  # increased from 12 → 50
            attempts = 0

            while attempts < reroll_limit:
                new = await c.send_dice(m.chat.id, EMOJI)
                attempts += 1
                emit_dice_log(f"Rerolled -> {new.dice.value} (attempt {attempts})")

                if new.dice.value in blocked_faces:
                    try:
                        await c.delete_messages(m.chat.id, new.id)
                        emit_dice_log(f"Deleted blocked reroll {new.dice.value}")
                    except Exception as e:
                        append_log_internal(f"Failed to delete reroll: {e}")
                        break
                    continue

                emit_dice_log(f"Allowed value obtained: {new.dice.value} after {attempts} attempts")
                break
            else:
                emit_dice_log('Reroll limit reached; stopped attempts')

        except Exception as e:
            append_log_internal(f"Handler error: {e}")

    async def runner():
        try:
            append_log_internal('Starting Pyrogram client...')
            await client.start()
            append_log_internal('Pyrogram client started')
            state['client_obj'] = client

            await stop_event.wait()

        except Exception as e:
            append_log_internal(f'Pyrogram runtime error: {e}')
        finally:
            append_log_internal('Stopping Pyrogram client...')
            try:
                await client.stop()
            except Exception as e:
                append_log_internal(f'Error during client.stop(): {e}')
            append_log_internal('Pyrogram client stopped (runner finished)')
            state['bot_running'] = False
            state['client_obj'] = None
            state['bot_loop'] = None
            state['bot_stop_event'] = None

    try:
        loop.run_until_complete(runner())
    except Exception as e:
        append_log_internal(f'Bot thread error: {e}')
    finally:
        append_log_internal('Bot thread exiting')
        state['bot_running'] = False
        state['client_obj'] = None
        state['bot_loop'] = None
        state['bot_stop_event'] = None

# --------------------------
# WebSocket events
# --------------------------
@socketio.on('connect')
def ws_connect():
    for l in state['dice_logs'][-100:]:
        emit('new_log', {'log': l})

@socketio.on('disconnect')
def ws_disconnect():
    pass

# --------------------------
# Main
# --------------------------
if __name__ == '__main__':
    if not os.path.exists(CONFIG_FILE):
        save_config(load_config())
    if not os.path.exists(LICENSE_FILE):
        with open(LICENSE_FILE, 'w', encoding='utf-8') as f:
            json.dump({"keys": ["DEMOFAKE"]}, f, indent=2)

    append_log_internal('Dashboard starting (license-login, dice-only live logs)')
    socketio.run(app, host='0.0.0.0', port=5000)
