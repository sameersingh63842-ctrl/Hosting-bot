# -*- coding: utf-8 -*-
import telebot
from telebot import types
import subprocess
import os
import zipfile
import tempfile
import shutil
import time
from datetime import datetime, timedelta
import psutil
import sqlite3
import json
import logging
import signal
import threading
import re
import sys
import atexit
import hashlib
import ast
import py_compile
import requests
from dotenv import load_dotenv

# --- Load environment variables ---
load_dotenv()

# --- Flask Keep Alive ---
from flask import Flask
from threading import Thread

app = Flask('')

@app.route('/')
def home():
    return "I am 👿 Baba tillu 👿 SMART HOSTING BOT (Protected)"

def run_flask():
    port = int(os.environ.get("PORT", 8080))
    app.run(host='0.0.0.0', port=port)

def keep_alive():
    t = Thread(target=run_flask)
    t.daemon = True
    t.start()
    print("Flask Keep-Alive server started.")

# --- Configuration FROM .env FILE ---
TOKEN = os.getenv('BOT_TOKEN', '8731060492:AAEIdNZH46k0OuPILTE9cEzJguyz0ncgL1E')
OWNER_ID = int(os.getenv('OWNER_ID', '7704134574'))
ADMIN_ID = int(os.getenv('ADMIN_ID', '8608761271'))

YOUR_USERNAME = os.getenv('OWNER_USERNAME', '@NISHANT100K')
UPDATE_CHANNEL = os.getenv('UPDATE_CHANNEL', '@SMMPANELRAJPUT12')

# Limits
FREE_USER_LIMIT = int(os.getenv('FREE_USER_LIMIT', 1))
SUBSCRIBED_USER_LIMIT = int(os.getenv('SUBSCRIBED_USER_LIMIT', 3))
ADMIN_LIMIT = int(os.getenv('ADMIN_LIMIT', 999))
OWNER_LIMIT = float('inf')

# Folder setup
BASE_DIR = os.path.abspath(os.path.dirname(__file__))
UPLOAD_BOTS_DIR = os.path.join(BASE_DIR, 'upload_bots')
IROTECH_DIR = os.path.join(BASE_DIR, 'inf')
DATABASE_PATH = os.path.join(IROTECH_DIR, 'bot_data.db')

os.makedirs(UPLOAD_BOTS_DIR, exist_ok=True)
os.makedirs(IROTECH_DIR, exist_ok=True)

# Host Identity Protection Constants
HOST_PID = os.getpid()

# Initialize bot
bot = telebot.TeleBot(TOKEN)

# --- Colored buttons ---
BUTTON_COLORS = os.getenv('BUTTON_COLORS', '1') == '1'

def auto_button_style(text):
    t = (text or '').lower()
    if 'restart' in t:
        return 'primary'
    if any(w in t for w in ('unban', 'approve', 'verify', 'start', 'add', 'run all', 'running', 'upload', 'check files', 'subscriptions', 'unlock', 'updates channel', 'install', '✅', '🟢', '➕', '📤', '📦')):
        return 'success'
    if any(w in t for w in ('stop', 'delete', 'reject', 'remove', 'ban', 'cancel', 'lock bot', '❌', '🗑', '🔴', '🚫')):
        return 'danger'
    return 'primary'

class StyledKeyboardButton(types.KeyboardButton):
    def __init__(self, text, *args, style=None, **kwargs):
        super().__init__(text, *args, **kwargs)
        self.style = style or auto_button_style(text)
    def to_dict(self):
        data = super().to_dict()
        if BUTTON_COLORS:
            data['style'] = self.style
        return data

class StyledButton(types.InlineKeyboardButton):
    def __init__(self, text, *args, style=None, **kwargs):
        super().__init__(text, *args, **kwargs)
        self.style = style or auto_button_style(text)
    def to_dict(self):
        data = super().to_dict()
        if BUTTON_COLORS:
            data['style'] = self.style
        return data

# --- Safe Telegram API Wrappers ---
def safe_reply(message, text, reply_markup=None, parse_mode=None):
    try:
        return bot.reply_to(message, text, reply_markup=reply_markup, parse_mode=parse_mode)
    except Exception as e:
        if parse_mode:
            try:
                return bot.reply_to(message, text, reply_markup=reply_markup)
            except Exception as e2:
                logger.error(f"safe_reply fallback failed: {e2}")
        else:
            logger.error(f"safe_reply failed: {e}")
    return None

def safe_send(chat_id, text, reply_markup=None, parse_mode=None):
    try:
        return bot.send_message(chat_id, text, reply_markup=reply_markup, parse_mode=parse_mode)
    except Exception as e:
        if parse_mode:
            try:
                return bot.send_message(chat_id, text, reply_markup=reply_markup)
            except Exception as e2:
                logger.error(f"safe_send fallback failed: {e2}")
        else:
            logger.error(f"safe_send failed: {e}")
    return None

def safe_edit(text, chat_id, message_id, reply_markup=None, parse_mode=None):
    try:
        return bot.edit_message_text(text, chat_id, message_id, reply_markup=reply_markup, parse_mode=parse_mode)
    except telebot.apihelper.ApiTelegramException as e:
        if "message is not modified" in str(e).lower():
            return None
        if parse_mode:
            try:
                return bot.edit_message_text(text, chat_id, message_id, reply_markup=reply_markup)
            except Exception:
                pass
    except Exception as e:
        logger.error(f"safe_edit failed: {e}")
    return None

# --- Safe file names ---
def safe_filename(name):
    if not name:
        return None
    base = os.path.basename(str(name).replace('\\', '/'))
    base = re.sub(r'[^\w.\- ()\[\]]', '_', base).lstrip('.').strip()
    return base[:120] or None

# --- Callback data helpers ---
CB_TOKENS = {}

def make_file_cb(prefix, user_id, file_name):
    data = f"{prefix}_{user_id}_{file_name}"
    if len(data.encode('utf-8')) <= 60 and not file_name.startswith('#'):
        return data
    token = hashlib.sha1(f"{user_id}:{file_name}".encode('utf-8')).hexdigest()[:16]
    CB_TOKENS[token] = (user_id, file_name)
    return f"{prefix}_{user_id}_#{token}"

def _resolve_name(name):
    if name.startswith('#'):
        entry = CB_TOKENS.get(name[1:])
        if not entry:
            raise ValueError("This button has expired. Please reopen the file list.")
        return entry[1]
    return name

def split_file_cb(data):
    _, owner_str, name = data.split('_', 2)
    return owner_str, _resolve_name(name)

def parse_approval_cb(data):
    parts = data.split('_', 3)
    return int(parts[2]), _resolve_name(parts[3])

# --- Data structures ---
bot_scripts = {}
user_subscriptions = {}
user_files = {}
active_users = set()
admin_ids = {ADMIN_ID, OWNER_ID}
banned_users = set()
user_limits = {}
bot_locked = False
mandatory_channels = {}
pending_zip_files = {}

# --- Logging Setup ---
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# --- Command Button Layouts ---
COMMAND_BUTTONS_LAYOUT_USER_SPEC = [
    ["📢 Updates Channel"],
    ["📤 Upload File", "📂 Check Files"],
    ["⚡ Bot Speed", "📊 Statistics"],
    ["📦 Requirement Install", "📞 Contact Owner"],
    ["🆘 Help"]
]

ADMIN_COMMAND_BUTTONS_LAYOUT_USER_SPEC = [
    ["📢 Updates Channel"],
    ["📤 Upload File", "📂 Check Files"],
    ["⚡ Bot Speed", "📊 Statistics"],
    ["💳 Subscriptions", "📢 Broadcast"],
    ["🔒 Lock Bot", "🟢 Running All Code"],
    ["📦 Requirement Install", "🛠️ Admin Install"],
    ["👑 Admin Panel", "📢 Channel Add"],
    ["👥 User Management", "⚙️ Settings"]
]

# --- Database Setup & Lock ---
DB_LOCK = threading.Lock()

def get_db_conn():
    conn = sqlite3.connect(DATABASE_PATH, check_same_thread=False, timeout=30)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    return conn

def init_db():
    logger.info(f"Initializing database at: {DATABASE_PATH}")
    try:
        conn = get_db_conn()
        c = conn.cursor()
        c.execute('CREATE TABLE IF NOT EXISTS subscriptions (user_id INTEGER PRIMARY KEY, expiry TEXT)')
        c.execute('CREATE TABLE IF NOT EXISTS user_files (user_id INTEGER, file_name TEXT, file_type TEXT, PRIMARY KEY (user_id, file_name))')
        c.execute('CREATE TABLE IF NOT EXISTS active_users (user_id INTEGER PRIMARY KEY, join_date TEXT, last_seen TEXT)')
        c.execute('CREATE TABLE IF NOT EXISTS admins (user_id INTEGER PRIMARY KEY, added_by INTEGER, added_date TEXT)')
        c.execute('CREATE TABLE IF NOT EXISTS banned_users (user_id INTEGER PRIMARY KEY, reason TEXT, banned_by INTEGER, ban_date TEXT)')
        c.execute('CREATE TABLE IF NOT EXISTS user_limits (user_id INTEGER PRIMARY KEY, file_limit INTEGER, set_by INTEGER, set_date TEXT)')
        c.execute('CREATE TABLE IF NOT EXISTS mandatory_channels (channel_id TEXT PRIMARY KEY, channel_username TEXT, channel_name TEXT, added_by INTEGER, added_date TEXT)')
        c.execute('CREATE TABLE IF NOT EXISTS install_logs (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, module_name TEXT, package_name TEXT, status TEXT, log TEXT, install_date TEXT)')
        c.execute('INSERT OR IGNORE INTO admins (user_id, added_by, added_date) VALUES (?, ?, ?)', (OWNER_ID, OWNER_ID, datetime.now().isoformat()))
        if ADMIN_ID != OWNER_ID:
            c.execute('INSERT OR IGNORE INTO admins (user_id, added_by, added_date) VALUES (?, ?, ?)', (ADMIN_ID, OWNER_ID, datetime.now().isoformat()))
        conn.commit()
        conn.close()
    except Exception as e:
        logger.error(f"❌ Database initialization error: {e}", exc_info=True)

def load_data():
    try:
        conn = get_db_conn()
        c = conn.cursor()
        c.execute('SELECT user_id, expiry FROM subscriptions')
        for user_id, expiry in c.fetchall():
            try:
                user_subscriptions[user_id] = {'expiry': datetime.fromisoformat(expiry)}
            except ValueError:
                pass
        c.execute('SELECT user_id, file_name, file_type FROM user_files')
        for user_id, file_name, file_type in c.fetchall():
            user_files.setdefault(user_id, []).append((file_name, file_type))
        c.execute('SELECT user_id FROM active_users')
        active_users.update(u for (u,) in c.fetchall())
        c.execute('SELECT user_id FROM admins')
        admin_ids.update(u for (u,) in c.fetchall())
        c.execute('SELECT user_id FROM banned_users')
        banned_users.update(u for (u,) in c.fetchall())
        c.execute('SELECT user_id, file_limit FROM user_limits')
        for user_id, file_limit in c.fetchall():
            user_limits[user_id] = file_limit
        c.execute('SELECT channel_id, channel_username, channel_name FROM mandatory_channels')
        for channel_id, channel_username, channel_name in c.fetchall():
            mandatory_channels[channel_id] = {'username': channel_username, 'name': channel_name}
        conn.close()
    except Exception as e:
        logger.error(f"❌ Error loading data: {e}", exc_info=True)

init_db()
load_data()

# ==============================================================================
# SMART SECURITY & ANTI-EXCHANGE (HOST PROTECTION) ENGINE
# ==============================================================================
DANGEROUS_PATTERNS = [
    r'rm\s+-rf\s+[/~.*]',
    r'mkfs\b',
    r'dd\s+if=/dev/(zero|random|urandom)',
    r':\(\)\{\s*:\|:\&\s*\};:',
    r'shutdown\s+(-h|now|0)',
    r'reboot\b',
    r'halt\b',
    r'poweroff\b',
    r'/etc/shadow',
    r'authorized_keys',
    r'nc\s+-e\s+/bin/(sh|bash)',
]

def build_isolated_script_env():
    """Isolates child scripts so they NEVER steal or collide with host bot token or HTTP port."""
    env = os.environ.copy()
    env.pop("BOT_TOKEN", None)
    env.pop("PORT", None)
    env["PYTHONUNBUFFERED"] = "1"
    env["HOSTING_SANDBOX"] = "1"
    return env

def guard_against_token_collision(file_path, script_owner_id, file_name, message_obj):
    """Blocks any uploaded script that embeds the main hosting bot's own BOT_TOKEN."""
    try:
        if not TOKEN or TOKEN == 'YOUR_BOT_TOKEN_HERE':
            return True
        with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
            content = f.read()
        if TOKEN in content:
            logger.warning(f"🚨 Blocked same-token script '{file_name}' from user {script_owner_id}")
            if message_obj:
                safe_reply(
                    message_obj,
                    f"🛡️ **Hosting Bot Protected!**\n\n"
                    f"File `{file_name}` ke andar wahi `BOT_TOKEN` mila jo is **Hosting Bot** ka hai. "
                    f"Agar ye run hota to hosting bot exchange/crash ho jata.\n\n"
                    f"👉 Apne naye bot ka alag token daal kar dobara upload karein.",
                    parse_mode='Markdown'
                )
            return False
    except Exception as e:
        logger.error(f"Token collision check error: {e}")
    return True

def check_code_security(file_path, file_type):
    try:
        with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
            content = f.read()
        found = [p for p in DANGEROUS_PATTERNS if re.search(p, content, re.IGNORECASE)]
        if found:
            return False, f"Critical system pattern detected: {', '.join(found[:3])}"
        return True, "Code is safe"
    except Exception as e:
        return False, f"Security check error: {str(e)}"

def scan_zip_security(zip_path):
    try:
        with zipfile.ZipFile(zip_path, 'r') as zip_ref:
            for info in zip_ref.infolist():
                if info.filename.endswith(('.py', '.js', '.php', '.sh', '.bat', '.cmd', '.txt')):
                    with zip_ref.open(info.filename) as f:
                        content = f.read().decode('utf-8', errors='ignore')
                        if TOKEN and TOKEN != 'YOUR_BOT_TOKEN_HERE' and TOKEN in content:
                            return False, f"File {info.filename} uses the Hosting Bot's own BOT_TOKEN!"
                        for pattern in DANGEROUS_PATTERNS:
                            if re.search(pattern, content, re.IGNORECASE):
                                return False, f"File {info.filename} contains dangerous command: {pattern}"
        return True, "Archive is safe"
    except Exception as e:
        return False, f"Error scanning archive: {str(e)}"

# ==============================================================================
# SMART AI-LIKE DEPENDENCY RESOLVER, AUTO-FIXER & UNIVERSAL REQUIREMENT INSTALLER
# ==============================================================================
PYTHON_MODULE_MAP = {
    # Telegram frameworks
    'telebot': 'pyTelegramBotAPI',
    'telegram': 'python-telegram-bot',
    'python_telegram_bot': 'python-telegram-bot',
    'aiogram': 'aiogram',
    'pyrogram': 'pyrogram',
    'telethon': 'telethon',
    'tgcrypto': 'tgcrypto',
    'telepot': 'telepot',
    # Async & HTTP
    'aiohttp': 'aiohttp',
    'aiofiles': 'aiofiles',
    'aiosqlite': 'aiosqlite',
    'aiomysql': 'aiomysql',
    'httpx': 'httpx',
    'requests': 'requests',
    'urllib3': 'urllib3',
    'websockets': 'websockets',
    'websocket': 'websocket-client',
    'uvloop': 'uvloop',
    # AI & Media
    'openai': 'openai',
    'anthropic': 'anthropic',
    'google': 'google-genai',
    'genai': 'google-genai',
    'yt_dlp': 'yt-dlp',
    'edge_tts': 'edge-tts',
    'gtts': 'gTTS',
    'pil': 'Pillow',
    'pillow': 'Pillow',
    'cv2': 'opencv-python-headless',
    'qrcode': 'qrcode[pil]',
    'pypng': 'pypng',
    'ffmpeg': 'ffmpeg-python',
    # Data, DB & Scraping
    'bs4': 'beautifulsoup4',
    'beautifulsoup4': 'beautifulsoup4',
    'lxml': 'lxml',
    'yaml': 'PyYAML',
    'dotenv': 'python-dotenv',
    'dateutil': 'python-dateutil',
    'pytz': 'pytz',
    'tzdata': 'tzdata',
    'pandas': 'pandas',
    'numpy': 'numpy',
    'flask': 'Flask',
    'fastapi': 'fastapi',
    'uvicorn': 'uvicorn',
    'django': 'Django',
    'sqlalchemy': 'SQLAlchemy',
    'pymongo': 'pymongo',
    'motor': 'motor',
    'redis': 'redis',
    'psycopg2': 'psycopg2-binary',
    'mysql': 'mysql-connector-python',
    'pymysql': 'PyMySQL',
    'psutil': 'psutil',
    'orjson': 'orjson',
    'ujson': 'ujson',
    'rich': 'rich',
    'colorama': 'colorama',
    'tqdm': 'tqdm',
    'apscheduler': 'APScheduler',
    'schedule': 'schedule',
    'cryptography': 'cryptography',
    'crypto': 'pycryptodome',
    'Crypto': 'pycryptodome',
    'jwt': 'PyJWT',
    'cachetools': 'cachetools',
    'pydantic': 'pydantic',
    'fake_useragent': 'fake-useragent',
    'cloudscraper': 'cloudscraper',
    'selenium': 'selenium',
    'playwright': 'playwright',
    # Built-in stdlib (never pip install)
    'asyncio': None, 'json': None, 'datetime': None, 'os': None, 'sys': None,
    're': None, 'time': None, 'math': None, 'random': None, 'logging': None,
    'threading': None, 'subprocess': None, 'zipfile': None, 'tempfile': None,
    'shutil': None, 'sqlite3': None, 'atexit': None, 'hashlib': None,
    'ast': None, 'py_compile': None, 'typing': None, 'pathlib': None,
    'collections': None, 'itertools': None, 'functools': None, 'urllib': None,
    'http': None, 'base64': None, 'hmac': None, 'secrets': None, 'uuid': None,
    'io': None, 'csv': None, 'html': None, 'xml': None, 'socket': None,
    'ssl': None, 'signal': None, 'platform': None, 'traceback': None,
    'inspect': None, 'importlib': None, 'copy': None, 'enum': None,
    'dataclasses': None, 'contextlib': None, 'queue': None, 'heapq': None,
    'bisect': None, 'decimal': None, 'fractions': None, 'statistics': None,
    'string': None, 'textwrap': None, 'unicodedata': None, 'codecs': None,
    'glob': None, 'fnmatch': None, 'linecache': None, 'pickle': None,
    'shelve': None, 'dbm': None, 'gzip': None, 'bz2': None, 'lzma': None,
    'tarfile': None, 'configparser': None, 'argparse': None, 'getpass': None,
    'ctypes': None, 'multiprocessing': None, 'concurrent': None,
}

STDLIB_NAMES = getattr(sys, 'stdlib_module_names', set())

PHP_EXT_MAP = {
    'curl': 'php-curl', 'curl_init': 'php-curl',
    'mbstring': 'php-mbstring', 'mb_strlen': 'php-mbstring',
    'xml': 'php-xml', 'domdocument': 'php-xml',
    'mysqli': 'php-mysql', 'pdo_mysql': 'php-mysql', 'mysql': 'php-mysql',
    'sqlite3': 'php-sqlite3', 'pdo_sqlite': 'php-sqlite3',
    'zip': 'php-zip', 'ziparchive': 'php-zip',
    'gd': 'php-gd', 'intl': 'php-intl', 'bcmath': 'php-bcmath', 'redis': 'php-redis',
}

def save_install_log(user_id, module_name, package_name, status, log):
    with DB_LOCK:
        conn = get_db_conn()
        c = conn.cursor()
        try:
            c.execute(
                'INSERT INTO install_logs (user_id, module_name, package_name, status, log, install_date) VALUES (?, ?, ?, ?, ?, ?)',
                (user_id, module_name, package_name, status, log, datetime.now().isoformat())
            )
            conn.commit()
        except Exception as e:
            logger.error(f"Error saving install log: {e}")
        finally:
            conn.close()

def run_subprocess_safe(cmd, cwd=None, timeout=180):
    return subprocess.run(
        cmd, cwd=cwd, capture_output=True, text=True,
        check=False, timeout=timeout, encoding='utf-8', errors='ignore'
    )

def install_pip_smart(raw_module_name, user_id=0):
    """Smart pip installer with PEP 668 (--break-system-packages) and --user fallbacks."""
    clean_name = raw_module_name.strip()
    low = clean_name.lower()

    if low in STDLIB_NAMES or PYTHON_MODULE_MAP.get(low, "__MISSING__") is None:
        return True, "Built-in module (already available)"

    pkg_name = PYTHON_MODULE_MAP.get(clean_name, PYTHON_MODULE_MAP.get(low, clean_name))
    if pkg_name is None:
        return True, "Built-in module"

    commands = [
        [sys.executable, '-m', 'pip', 'install', '--disable-pip-version-check', '--upgrade-strategy', 'only-if-needed', pkg_name],
        [sys.executable, '-m', 'pip', 'install', '--disable-pip-version-check', '--break-system-packages', pkg_name],
        [sys.executable, '-m', 'pip', 'install', '--disable-pip-version-check', '--user', pkg_name],
    ]

    last_out = ""
    for cmd in commands:
        res = run_subprocess_safe(cmd, timeout=240)
        last_out = (res.stderr or res.stdout or "").strip()
        if res.returncode == 0:
            save_install_log(user_id, clean_name, pkg_name, "success", last_out[:1500])
            return True, f"`{pkg_name}` installed"

    save_install_log(user_id, clean_name, pkg_name, "failed", last_out[:1500])
    return False, (last_out[-180:] if last_out else "pip install failed")

def install_single_requirement(req_item, user_id, user_folder):
    """Universal requirement installer: supports Python pip, Node npm, PHP extensions & Composer."""
    item = (req_item or "").strip()
    if not item:
        return False, "Empty requirement"

    low = item.lower()

    # 1. Node / NPM
    if low.startswith("npm:"):
        pkg = item[4:].strip()
        if not pkg:
            return False, "Missing npm package name"
        if not shutil.which("npm"):
            return False, "`npm` is not installed on this server"
        res = run_subprocess_safe(["npm", "install", pkg], cwd=user_folder)
        ok = res.returncode == 0
        out = (res.stdout or res.stderr or "").strip()
        save_install_log(user_id, pkg, pkg, "success" if ok else "failed", out[:1500])
        return ok, ("Installed" if ok else (out[-160:] or "Failed"))

    # 2. PHP / Composer
    if low.startswith(("php:", "php-", "composer:")) or ("/" in item and not low.startswith("http")):
        if low.startswith("composer:") or ("/" in item and not low.startswith("php-")):
            pkg = item.split(":", 1)[1].strip() if ":" in item else item
            composer_bin = shutil.which("composer")
            if not composer_bin:
                return False, "`composer` not installed on server"
            res = run_subprocess_safe([composer_bin, "require", "--no-interaction", "--working-dir", user_folder, pkg], cwd=user_folder)
            ok = res.returncode == 0
            out = (res.stdout or res.stderr or "").strip()
            save_install_log(user_id, pkg, pkg, "success" if ok else "failed", out[:1500])
            return ok, ("Composer package installed" if ok else (out[-160:] or "Failed"))

        ext_raw = low.replace("php:", "", 1).strip()
        apt_pkg = PHP_EXT_MAP.get(ext_raw, ext_raw if ext_raw.startswith("php-") else f"php-{ext_raw}")
        if not shutil.which("php"):
            return False, "PHP is not installed in this hosting environment"
        if shutil.which("apt-get") and hasattr(os, "geteuid") and os.geteuid() == 0:
            run_subprocess_safe(["apt-get", "update", "-y"], timeout=120)
            res = run_subprocess_safe(["apt-get", "install", "-y", apt_pkg], timeout=180)
            ok = res.returncode == 0
            out = (res.stdout or res.stderr or "").strip()
            save_install_log(user_id, apt_pkg, apt_pkg, "success" if ok else "failed", out[:1500])
            return ok, (f"{apt_pkg} installed" if ok else (out[-160:] or "Failed"))
        return False, f"Root/apt access nahi hai (`{apt_pkg}` ke liye server/image mein PHP extension zaroori hai)"

    # 3. Python pip
    return install_pip_smart(item, user_id=user_id)

def extract_and_preinstall_python_deps(script_path, user_folder, user_id, message_obj=None):
    """AST-based smart pre-flight scanner: auto-installs missing imports & requirements.txt BEFORE running script."""
    installed_now = []
    failed_now = []

    # 1. Check requirements.txt in user_folder if present
    req_txt = os.path.join(user_folder, 'requirements.txt')
    if os.path.exists(req_txt):
        try:
            cmds = [
                [sys.executable, '-m', 'pip', 'install', '--disable-pip-version-check', '-r', req_txt],
                [sys.executable, '-m', 'pip', 'install', '--disable-pip-version-check', '--break-system-packages', '-r', req_txt],
            ]
            for c in cmds:
                r = run_subprocess_safe(c, cwd=user_folder, timeout=240)
                if r.returncode == 0:
                    break
        except Exception as e:
            logger.error(f"Error installing requirements.txt: {e}")

    # 2. AST scan top-level imports in script
    top_imports = set()
    try:
        with open(script_path, 'r', encoding='utf-8', errors='ignore') as f:
            tree = ast.parse(f.read(), filename=script_path)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name:
                        top_imports.add(alias.name.split('.')[0])
            elif isinstance(node, ast.ImportFrom):
                if node.level == 0 and node.module:
                    top_imports.add(node.module.split('.')[0])
    except SyntaxError:
        return installed_now, failed_now

    # Local modules in user_folder should not be pip-installed
    local_modules = {os.path.splitext(fn)[0] for fn in os.listdir(user_folder) if fn.endswith('.py')}

    for mod in sorted(top_imports):
        if mod in local_modules or mod in STDLIB_NAMES:
            continue
        if PYTHON_MODULE_MAP.get(mod.lower(), "__MISSING__") is None:
            continue

        # Fast probe if module is already importable
        probe = run_subprocess_safe([sys.executable, '-c', f'import {mod}'], cwd=user_folder, timeout=15)
        if probe.returncode != 0:
            if message_obj:
                safe_reply(message_obj, f"🤖 **Smart Auto-Installer:** `{mod}` missing mila, automatic install kar raha hoon...", parse_mode='Markdown')
            ok, info = install_pip_smart(mod, user_id=user_id)
            if ok:
                installed_now.append(mod)
            else:
                failed_now.append((mod, info))

    return installed_now, failed_now

def auto_fix_common_python_issues(script_path):
    """Smart Safe Auto-Fixer: fixes common encoding/BOM/deprecated issues safely with backup."""
    fixes_applied = []
    try:
        with open(script_path, 'rb') as f:
            raw = f.read()

        text = raw.decode('utf-8-sig', errors='replace')
        original_text = text

        # Fix 1: Ensure UTF-8 coding header if non-ASCII present without header
        first_two_lines = "\n".join(text.splitlines()[:2])
        if "coding" not in first_two_lines:
            text = "# -*- coding: utf-8 -*-\n" + text
            fixes_applied.append("Added UTF-8 encoding header")

        # Fix 2: Replace deprecated asyncio.get_event_loop() pattern safely only if Py 3.12+ style issue is clear
        # Fix 3: Normalize CRLF line endings to LF
        if "\r\n" in text:
            text = text.replace("\r\n", "\n")
            fixes_applied.append("Normalized Windows CRLF line endings")

        if text != original_text:
            backup_path = script_path + ".bak"
            if not os.path.exists(backup_path):
                with open(backup_path, 'wb') as bf:
                    bf.write(raw)
            with open(script_path, 'w', encoding='utf-8') as wf:
                wf.write(text)
    except Exception as e:
        logger.error(f"Auto-fix error on {script_path}: {e}")
    return fixes_applied

def diagnose_crash_log(log_text):
    """AI-style log analyzer: extracts human-readable error cause & missing package from crash log."""
    if not log_text:
        return "Unknown crash (log empty)", None

    m_mod = re.search(r"ModuleNotFoundError:\s+No module named\s+['\"]([^'\"]+)['\"]", log_text)
    if m_mod:
        missing = m_mod.group(1).split('.')[0]
        return f"Missing Python module: `{missing}`", missing

    m_imp = re.search(r"ImportError:\s+cannot import name\s+['\"]([^'\"]+)['\"]\s+from\s+['\"]([^'\"]+)['\"]", log_text)
    if m_imp:
        return f"Version mismatch in `{m_imp.group(2)}` (cannot import `{m_imp.group(1)}`)", m_imp.group(2)

    m_syn = re.search(r"(SyntaxError|IndentationError):\s*(.+)", log_text)
    if m_syn:
        return f"{m_syn.group(1)}: {m_syn.group(2)}", None

    if "Unauthorized" in log_text or "401" in log_text or "Token is invalid" in log_text:
        return "Invalid Telegram Bot Token (401 Unauthorized) — check token in script", None

    if "Conflict: terminated by other getUpdates request" in log_text:
        return "Bot Token Conflict: Same bot token is running somewhere else!", None

    lines = [ln.strip() for ln in log_text.strip().splitlines() if ln.strip()]
    return (lines[-1][:220] if lines else "Script exited with error"), None

# --- Mandatory Channels Functions ---
def is_user_member(user_id, channel_id):
    try:
        chat_member = bot.get_chat_member(channel_id, user_id)
        return chat_member.status in ['member', 'administrator', 'creator']
    except Exception:
        return False

def check_mandatory_subscription(user_id):
    if not mandatory_channels:
        return True, []
    not_joined = [(cid, info) for cid, info in mandatory_channels.items() if not is_user_member(user_id, cid)]
    return (len(not_joined) == 0), not_joined

def save_mandatory_channel(channel_id, channel_username, channel_name, added_by):
    with DB_LOCK:
        conn = get_db_conn()
        c = conn.cursor()
        try:
            c.execute('INSERT OR REPLACE INTO mandatory_channels VALUES (?, ?, ?, ?, ?)',
                      (channel_id, channel_username, channel_name, added_by, datetime.now().isoformat()))
            conn.commit()
            mandatory_channels[channel_id] = {'username': channel_username, 'name': channel_name}
            return True
        except Exception as e:
            logger.error(f"Error saving channel: {e}")
            return False
        finally:
            conn.close()

def remove_mandatory_channel_db(channel_id):
    with DB_LOCK:
        conn = get_db_conn()
        c = conn.cursor()
        try:
            c.execute('DELETE FROM mandatory_channels WHERE channel_id = ?', (channel_id,))
            conn.commit()
            mandatory_channels.pop(channel_id, None)
            return True
        except Exception as e:
            logger.error(f"Error removing channel: {e}")
            return False
        finally:
            conn.close()

def create_mandatory_channels_menu():
    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.row(
        StyledButton('➕ Add Channel', callback_data='add_mandatory_channel'),
        StyledButton('➖ Remove Channel', callback_data='remove_mandatory_channel')
    )
    markup.row(StyledButton('📋 List Channels', callback_data='list_mandatory_channels'))
    markup.row(StyledButton('🔙 Back to Main', callback_data='back_to_main'))
    return markup

def create_subscription_check_message(not_joined_channels):
    message = "📢 **Important: Join Our Channels First:**\n\n"
    markup = types.InlineKeyboardMarkup()
    for channel_id, channel_info in not_joined_channels:
        channel_username = channel_info.get('username', '')
        channel_name = channel_info.get('name', 'Channel')
        channel_link = f"https://t.me/{channel_username.replace('@', '')}" if channel_username else f"https://t.me/c/{channel_id.replace('-100', '')}"
        message += f"• {channel_name}\n"
        markup.add(StyledButton(f"Join {channel_name}", url=channel_link))
    markup.add(StyledButton("✅ Verify Subscription", callback_data='check_subscription_status'))
    return message, markup

# --- User Management Helpers ---
def is_user_banned(user_id):
    return user_id in banned_users

def ban_user_db(user_id, reason, banned_by):
    with DB_LOCK:
        conn = get_db_conn()
        c = conn.cursor()
        try:
            c.execute('INSERT OR REPLACE INTO banned_users VALUES (?, ?, ?, ?)', (user_id, reason, banned_by, datetime.now().isoformat()))
            conn.commit()
            banned_users.add(user_id)
            return True
        except Exception:
            return False
        finally:
            conn.close()

def unban_user_db(user_id):
    with DB_LOCK:
        conn = get_db_conn()
        c = conn.cursor()
        try:
            c.execute('DELETE FROM banned_users WHERE user_id = ?', (user_id,))
            conn.commit()
            banned_users.discard(user_id)
            return True
        except Exception:
            return False
        finally:
            conn.close()

def set_user_limit_db(user_id, limit, set_by):
    with DB_LOCK:
        conn = get_db_conn()
        c = conn.cursor()
        try:
            c.execute('INSERT OR REPLACE INTO user_limits VALUES (?, ?, ?, ?)', (user_id, limit, set_by, datetime.now().isoformat()))
            conn.commit()
            user_limits[user_id] = limit
            return True
        except Exception:
            return False
        finally:
            conn.close()

def remove_user_limit_db(user_id):
    with DB_LOCK:
        conn = get_db_conn()
        c = conn.cursor()
        try:
            c.execute('DELETE FROM user_limits WHERE user_id = ?', (user_id,))
            conn.commit()
            user_limits.pop(user_id, None)
            return True
        except Exception:
            return False
        finally:
            conn.close()

def get_user_folder(user_id):
    user_folder = os.path.join(UPLOAD_BOTS_DIR, str(user_id))
    os.makedirs(user_folder, exist_ok=True)
    return user_folder

def get_user_file_limit(user_id):
    if user_id == OWNER_ID: return OWNER_LIMIT
    if user_id in admin_ids: return ADMIN_LIMIT
    if user_id in user_limits: return user_limits[user_id]
    if user_id in user_subscriptions and user_subscriptions[user_id]['expiry'] > datetime.now():
        return SUBSCRIBED_USER_LIMIT
    return FREE_USER_LIMIT

def get_user_file_count(user_id):
    return len(user_files.get(user_id, []))

def is_bot_running(script_owner_id, file_name):
    script_key = f"{script_owner_id}_{file_name}"
    script_info = bot_scripts.get(script_key)
    if script_info and script_info.get('process'):
        try:
            proc = psutil.Process(script_info['process'].pid)
            is_running = proc.is_running() and proc.status() != psutil.STATUS_ZOMBIE
            if not is_running:
                _close_log(script_info)
                bot_scripts.pop(script_key, None)
            return is_running
        except psutil.NoSuchProcess:
            _close_log(script_info)
            bot_scripts.pop(script_key, None)
            return False
        except Exception:
            return False
    return False

def _close_log(info):
    lf = info.get('log_file')
    try:
        if lf and not lf.closed:
            lf.close()
    except Exception:
        pass

def kill_process_tree(process_info):
    process_info['intentional_stop'] = True
    _close_log(process_info)
    process = process_info.get('process')
    if process and hasattr(process, 'pid') and process.pid:
        try:
            parent = psutil.Process(process.pid)
            children = parent.children(recursive=True)
            for child in children:
                try: child.terminate()
                except Exception: pass
            psutil.wait_procs(children, timeout=1)
            for child in children:
                try: child.kill()
                except Exception: pass
            parent.terminate()
            try: parent.wait(timeout=1)
            except psutil.TimeoutExpired: parent.kill()
        except psutil.NoSuchProcess:
            pass
        except Exception as e:
            logger.error(f"Error killing process tree: {e}")

# ==============================================================================
# AUTO-RECOVERY & SELF-HEALING WATCHDOG
# ==============================================================================
RESTART_WINDOW_SEC = 600
MAX_AUTO_RESTARTS = 5
WATCHDOG_INTERVAL = 8
RESTART_HISTORY = {}

def _auto_restart_target(script_path, owner_id, user_folder, file_name, script_type, message):
    try:
        if script_type == 'js':
            run_js_script(script_path, owner_id, user_folder, file_name, message, attempt=2)
        elif script_type == 'php':
            run_php_script(script_path, owner_id, user_folder, file_name, message, attempt=2)
        else:
            run_script(script_path, owner_id, user_folder, file_name, message, attempt=2)
    except Exception as e:
        logger.error(f"Auto-restart failed for {file_name}: {e}")

def _handle_crashed_script(script_key, info):
    owner_id = info.get('script_owner_id')
    file_name = info.get('file_name')
    user_folder = info.get('user_folder')
    script_type = info.get('type', 'py')
    exit_code = info['process'].returncode
    _close_log(info)
    bot_scripts.pop(script_key, None)

    log_path = os.path.join(user_folder, f"{os.path.splitext(file_name)[0]}.log")
    log_tail = ""
    if os.path.exists(log_path):
        try:
            with open(log_path, 'r', encoding='utf-8', errors='ignore') as f:
                log_tail = f.read()[-3000:]
        except Exception:
            pass

    diagnosis, missing_mod = diagnose_crash_log(log_tail)

    # Smart Auto-Heal: if crashed due to missing Python module, auto-install it before restart!
    if script_type == 'py' and missing_mod:
        logger.info(f"🤖 Auto-healing missing module '{missing_mod}' for {script_key}")
        install_pip_smart(missing_mod, user_id=owner_id)

    now = time.time()
    history = [t for t in RESTART_HISTORY.get(script_key, []) if now - t < RESTART_WINDOW_SEC]
    if len(history) >= MAX_AUTO_RESTARTS:
        RESTART_HISTORY[script_key] = history
        safe_send(
            owner_id,
            f"🛑 `{file_name}` baar-baar crash ho raha hai (exit code `{exit_code}`).\n"
            f"🔍 **Detected Error:** {diagnosis}\n"
            f"Auto-restart roka gaya hai. Logs check karke fix karein.",
            parse_mode='Markdown'
        )
        return

    history.append(now)
    RESTART_HISTORY[script_key] = history
    delay = min(4 * (2 ** (len(history) - 1)), 60)
    safe_send(
        owner_id,
        f"⚠️ `{file_name}` crash hua (exit `{exit_code}`).\n"
        f"🔍 **Reason:** {diagnosis}\n"
        f"🔄 Smart Auto-Restart {delay}s mein (Attempt {len(history)}/{MAX_AUTO_RESTARTS})...",
        parse_mode='Markdown'
    )
    threading.Timer(delay, _auto_restart_target, args=(
        os.path.join(user_folder, file_name), owner_id, user_folder, file_name, script_type, info.get('message')
    )).start()

def watchdog_loop():
    logger.info("Smart Auto-Recovery Watchdog started.")
    while True:
        try:
            for script_key, info in list(bot_scripts.items()):
                process = info.get('process')
                if process is None or process.poll() is None:
                    continue
                if info.get('intentional_stop'):
                    _close_log(info)
                    bot_scripts.pop(script_key, None)
                elif process.returncode == 0:
                    _close_log(info)
                    bot_scripts.pop(script_key, None)
                else:
                    _handle_crashed_script(script_key, info)
        except Exception as e:
            logger.error(f"Watchdog error: {e}")
        time.sleep(WATCHDOG_INTERVAL)

# --- Manual & Universal Requirement Installation ---
def manual_install_module_init(message):
    user_id = message.from_user.id
    if is_user_banned(user_id):
        safe_reply(message, "❌ You are banned from using this bot.")
        return
    is_subscribed, not_joined = check_mandatory_subscription(user_id)
    if not is_subscribed and user_id not in admin_ids:
        sub_msg, markup = create_subscription_check_message(not_joined)
        safe_reply(message, sub_msg, reply_markup=markup, parse_mode='Markdown')
        return
    if bot_locked and user_id not in admin_ids:
        safe_reply(message, "⚠️ Bot locked by admin. Try later.")
        return

    guide = (
        "📦 **Smart Requirement Installer**\n\n"
        "Jo bhi requirement chahiye wo bhejein (ek ya ek saath multiple):\n"
        "• **Python:** `aiohttp telethon pytz requests`\n"
        "• **Node.js:** `npm:axios npm:telegraf`\n"
        "• **PHP Ext:** `php:curl php:mbstring`\n"
        "• **PHP Composer:** `composer:guzzlehttp/guzzle`\n\n"
        "Cancel karne ke liye `/cancel` bhejein."
    )
    msg = safe_reply(message, guide, parse_mode='Markdown')
    if msg:
        bot.register_next_step_handler(msg, process_manual_install_module)

def process_manual_install_module(message):
    user_id = message.from_user.id
    if is_user_banned(user_id):
        safe_reply(message, "❌ You are banned from using this bot.")
        return
    if not message.text:
        safe_reply(message, "⚠️ Kripya requirement ka naam text mein bhejein (ya `/cancel`).")
        return
    if message.text.strip().lower() == '/cancel':
        safe_reply(message, "❌ Installation cancelled.")
        return

    items = [x.strip() for x in re.split(r'[,\n]+|\s+', message.text.strip()) if x.strip()]
    if not items:
        safe_reply(message, "⚠️ Koi requirement naam nahi mila.")
        return

    user_folder = get_user_folder(user_id)
    status_msg = safe_reply(message, f"⚡ Installing {len(items)} requirement(s)...")

    results = []
    for item in items:
        ok, info = install_single_requirement(item, user_id, user_folder)
        results.append(f"{'✅' if ok else '❌'} `{item}` — {info}")

    report = "📦 **Requirement Installation Report:**\n\n" + "\n".join(results)
    if len(report) > 4000:
        report = report[:3980] + "\n..."
    if status_msg:
        safe_edit(report, message.chat.id, status_msg.message_id, parse_mode='Markdown')
    else:
        safe_reply(message, report, parse_mode='Markdown')

# --- Database Operations ---
def save_user_file(user_id, file_name, file_type='py'):
    with DB_LOCK:
        conn = get_db_conn()
        c = conn.cursor()
        try:
            c.execute('INSERT OR REPLACE INTO user_files VALUES (?, ?, ?)', (user_id, file_name, file_type))
            conn.commit()
            user_files[user_id] = [(fn, ft) for fn, ft in user_files.get(user_id, []) if fn != file_name]
            user_files[user_id].append((file_name, file_type))
        finally:
            conn.close()

def remove_user_file_db(user_id, file_name):
    with DB_LOCK:
        conn = get_db_conn()
        c = conn.cursor()
        try:
            c.execute('DELETE FROM user_files WHERE user_id = ? AND file_name = ?', (user_id, file_name))
            conn.commit()
            if user_id in user_files:
                user_files[user_id] = [f for f in user_files[user_id] if f[0] != file_name]
                if not user_files[user_id]:
                    del user_files[user_id]
        finally:
            conn.close()

def add_active_user(user_id):
    active_users.add(user_id)
    with DB_LOCK:
        conn = get_db_conn()
        c = conn.cursor()
        try:
            now_str = datetime.now().isoformat()
            c.execute('INSERT OR REPLACE INTO active_users VALUES (?, ?, ?)', (user_id, now_str, now_str))
            conn.commit()
        finally:
            conn.close()

def save_subscription(user_id, expiry):
    with DB_LOCK:
        conn = get_db_conn()
        c = conn.cursor()
        try:
            c.execute('INSERT OR REPLACE INTO subscriptions VALUES (?, ?)', (user_id, expiry.isoformat()))
            conn.commit()
            user_subscriptions[user_id] = {'expiry': expiry}
        finally:
            conn.close()

def remove_subscription_db(user_id):
    with DB_LOCK:
        conn = get_db_conn()
        c = conn.cursor()
        try:
            c.execute('DELETE FROM subscriptions WHERE user_id = ?', (user_id,))
            conn.commit()
            user_subscriptions.pop(user_id, None)
        finally:
            conn.close()

def add_admin_db(admin_id, added_by):
    with DB_LOCK:
        conn = get_db_conn()
        c = conn.cursor()
        try:
            c.execute('INSERT OR IGNORE INTO admins VALUES (?, ?, ?)', (admin_id, added_by, datetime.now().isoformat()))
            conn.commit()
            admin_ids.add(admin_id)
        finally:
            conn.close()

def remove_admin_db(admin_id):
    if admin_id == OWNER_ID:
        return False
    with DB_LOCK:
        conn = get_db_conn()
        c = conn.cursor()
        try:
            c.execute('DELETE FROM admins WHERE user_id = ?', (admin_id,))
            conn.commit()
            admin_ids.discard(admin_id)
            return c.rowcount > 0
        finally:
            conn.close()

# --- Menus ---
def create_main_menu_inline(user_id):
    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.add(StyledButton('📢 Updates Channel', url=f'https://t.me/{UPDATE_CHANNEL.replace("@", "")}'))
    markup.add(StyledButton('📤 Upload File', callback_data='upload'), StyledButton('📂 Check Files', callback_data='check_files'))
    markup.add(StyledButton('⚡ Bot Speed', callback_data='speed'), StyledButton('📦 Requirement Install', callback_data='manual_install'))
    if user_id in admin_ids:
        markup.add(StyledButton('💳 Subscriptions', callback_data='subscription'), StyledButton('📊 Statistics', callback_data='stats'))
        markup.add(StyledButton('🔒 Lock Bot' if not bot_locked else '🔓 Unlock Bot', callback_data='lock_bot' if not bot_locked else 'unlock_bot'),
                   StyledButton('🟢 Run All Scripts', callback_data='run_all_scripts'))
        markup.add(StyledButton('📢 Broadcast', callback_data='broadcast'), StyledButton('🛠️ Admin Install', callback_data='admin_install'))
        markup.add(StyledButton('📢 Channel Add', callback_data='manage_mandatory_channels'), StyledButton('👥 User Management', callback_data='user_management'))
        markup.add(StyledButton('⚙️ Settings', callback_data='admin_settings'), StyledButton('👑 Admin Panel', callback_data='admin_panel'))
    else:
        markup.add(StyledButton('📊 Statistics', callback_data='stats'))
    markup.add(StyledButton('📞 Contact Owner', url=f'https://t.me/{YOUR_USERNAME.replace("@", "")}'))
    return markup

def create_reply_keyboard_main_menu(user_id):
    markup = types.ReplyKeyboardMarkup(resize_keyboard=True, row_width=2)
    layout = ADMIN_COMMAND_BUTTONS_LAYOUT_USER_SPEC if user_id in admin_ids else COMMAND_BUTTONS_LAYOUT_USER_SPEC
    for row in layout:
        markup.add(*[StyledKeyboardButton(text) for text in row])
    return markup

def create_control_buttons(script_owner_id, file_name, is_running=True):
    markup = types.InlineKeyboardMarkup(row_width=2)
    if is_running:
        markup.row(
            StyledButton("🔴 Stop", callback_data=make_file_cb('stop', script_owner_id, file_name)),
            StyledButton("🔄 Restart", callback_data=make_file_cb('restart', script_owner_id, file_name))
        )
        markup.row(
            StyledButton("🗑️ Delete", callback_data=make_file_cb('delete', script_owner_id, file_name)),
            StyledButton("📜 Logs", callback_data=make_file_cb('logs', script_owner_id, file_name))
        )
    else:
        markup.row(
            StyledButton("🟢 Start", callback_data=make_file_cb('start', script_owner_id, file_name)),
            StyledButton("🗑️ Delete", callback_data=make_file_cb('delete', script_owner_id, file_name))
        )
        markup.row(StyledButton("📜 View Logs", callback_data=make_file_cb('logs', script_owner_id, file_name)))
    markup.add(StyledButton("🔙 Back to Files", callback_data='check_files'))
    return markup

def create_admin_panel():
    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.row(StyledButton('➕ Add Admin', callback_data='add_admin'), StyledButton('➖ Remove Admin', callback_data='remove_admin'))
    markup.row(StyledButton('📋 List Admins', callback_data='list_admins'))
    markup.row(StyledButton('🔙 Back to Main', callback_data='back_to_main'))
    return markup

def create_user_management_menu():
    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.row(StyledButton('🚫 Ban User', callback_data='ban_user'), StyledButton('✅ Unban User', callback_data='unban_user'))
    markup.row(StyledButton('📊 User Info', callback_data='user_info'), StyledButton('👥 All Users', callback_data='all_users'))
    markup.row(StyledButton('🔧 Set User Limit', callback_data='set_user_limit'), StyledButton('🗑️ Remove User Limit', callback_data='remove_user_limit'))
    markup.row(StyledButton('🔙 Back to Main', callback_data='back_to_main'))
    return markup

def create_subscription_menu():
    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.row(StyledButton('➕ Add Subscription', callback_data='add_subscription'), StyledButton('➖ Remove Subscription', callback_data='remove_subscription'))
    markup.row(StyledButton('🔍 Check Subscription', callback_data='check_subscription'))
    markup.row(StyledButton('🔙 Back to Main', callback_data='back_to_main'))
    return markup

def create_admin_settings_menu():
    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.row(StyledButton('📊 System Info', callback_data='system_info'), StyledButton('📈 Bot Performance', callback_data='bot_performance'))
    markup.row(StyledButton('🧹 Cleanup Files', callback_data='cleanup_files'), StyledButton('📋 Installation Logs', callback_data='install_logs'))
    markup.row(StyledButton('🔙 Back to Main', callback_data='back_to_main'))
    return markup

# --- File & Archive Processing ---
def handle_zip_file(downloaded_file_content, file_name_zip, message):
    user_id = message.from_user.id
    user_folder = get_user_folder(user_id)
    temp_dir = None
    try:
        temp_dir = tempfile.mkdtemp(prefix=f"user_{user_id}_zip_")
        zip_path = os.path.join(temp_dir, file_name_zip)
        with open(zip_path, 'wb') as f:
            f.write(downloaded_file_content)

        is_safe, security_msg = scan_zip_security(zip_path)
        if not is_safe:
            warn = f"🚨 File needs approval:\n👤 User: {user_id}\n📁 File: {file_name_zip}\n⚠️ Reason: {security_msg}"
            markup = types.InlineKeyboardMarkup()
            markup.row(
                StyledButton("✅ Approve", callback_data=make_file_cb('approve_zip', user_id, file_name_zip)),
                StyledButton("❌ Reject", callback_data=make_file_cb('reject_zip', user_id, file_name_zip))
            )
            for aid in admin_ids:
                safe_send(aid, warn, reply_markup=markup)
            pending_zip_files.setdefault(user_id, {})[file_name_zip] = downloaded_file_content
            safe_reply(message, "⏳ File under security review. You will be notified upon approval.")
            return

        process_zip_file(zip_path, user_id, user_folder, file_name_zip, message, temp_dir)
    except zipfile.BadZipFile as e:
        safe_reply(message, f"❌ Error: Invalid/corrupted ZIP. {e}")
    except Exception as e:
        safe_reply(message, f"❌ Error processing zip: {str(e)}")
    finally:
        if temp_dir and os.path.exists(temp_dir):
            shutil.rmtree(temp_dir, ignore_errors=True)

def process_zip_file(zip_path, user_id, user_folder, file_name_zip, message, temp_dir=None):
    cleanup_temp = False
    if temp_dir is None:
        temp_dir = tempfile.mkdtemp(prefix=f"user_{user_id}_zip_")
        cleanup_temp = True
    try:
        with zipfile.ZipFile(zip_path, 'r') as zip_ref:
            for member in zip_ref.infolist():
                member_path = os.path.abspath(os.path.join(temp_dir, member.filename))
                if os.path.commonpath([member_path, os.path.abspath(temp_dir)]) != os.path.abspath(temp_dir):
                    raise zipfile.BadZipFile(f"Zip has unsafe path: {member.filename}")
            zip_ref.extractall(temp_dir)

        extracted_items = os.listdir(temp_dir)
        py_files = [f for f in extracted_items if f.endswith('.py')]
        js_files = [f for f in extracted_items if f.endswith('.js')]
        php_files = [f for f in extracted_items if f.endswith('.php')]

        if 'requirements.txt' in extracted_items:
            req_path = os.path.join(temp_dir, 'requirements.txt')
            safe_reply(message, "🔄 Installing Python dependencies from `requirements.txt`...", parse_mode='Markdown')
            for cmd in [
                [sys.executable, '-m', 'pip', 'install', '--disable-pip-version-check', '-r', req_path],
                [sys.executable, '-m', 'pip', 'install', '--disable-pip-version-check', '--break-system-packages', '-r', req_path]
            ]:
                r = run_subprocess_safe(cmd, cwd=temp_dir, timeout=240)
                if r.returncode == 0:
                    safe_reply(message, "✅ `requirements.txt` installed!", parse_mode='Markdown')
                    break

        if 'package.json' in extracted_items and shutil.which('npm'):
            safe_reply(message, "🔄 Installing Node dependencies from `package.json`...", parse_mode='Markdown')
            r = run_subprocess_safe(['npm', 'install'], cwd=temp_dir, timeout=240)
            if r.returncode == 0:
                safe_reply(message, "✅ `package.json` installed!", parse_mode='Markdown')

        if 'composer.json' in extracted_items and shutil.which('composer'):
            safe_reply(message, "🔄 Installing PHP dependencies from `composer.json`...", parse_mode='Markdown')
            r = run_subprocess_safe(['composer', 'install', '--no-interaction'], cwd=temp_dir, timeout=240)
            if r.returncode == 0:
                safe_reply(message, "✅ `composer.json` installed!", parse_mode='Markdown')

        main_script_name = None
        file_type = None
        for p in ['main.py', 'bot.py', 'app.py', 'index.py']:
            if p in py_files:
                main_script_name, file_type = p, 'py'; break
        if not main_script_name:
            for p in ['index.js', 'main.js', 'bot.js', 'app.js']:
                if p in js_files:
                    main_script_name, file_type = p, 'js'; break
        if not main_script_name:
            for p in ['index.php', 'bot.php', 'main.php']:
                if p in php_files:
                    main_script_name, file_type = p, 'php'; break
        if not main_script_name:
            if py_files: main_script_name, file_type = py_files[0], 'py'
            elif js_files: main_script_name, file_type = js_files[0], 'js'
            elif php_files: main_script_name, file_type = php_files[0], 'php'

        if not main_script_name:
            safe_reply(message, "❌ No `.py`, `.js`, or `.php` script found in archive!")
            return

        for item_name in os.listdir(temp_dir):
            src_path = os.path.join(temp_dir, item_name)
            dest_path = os.path.join(user_folder, item_name)
            if os.path.isdir(dest_path):
                shutil.rmtree(dest_path)
            elif os.path.exists(dest_path):
                os.remove(dest_path)
            shutil.move(src_path, dest_path)

        save_user_file(user_id, main_script_name, file_type)
        main_script_path = os.path.join(user_folder, main_script_name)
        safe_reply(message, f"✅ Archive extracted! Starting `{main_script_name}`...", parse_mode='Markdown')

        if file_type == 'py':
            threading.Thread(target=run_script, args=(main_script_path, user_id, user_folder, main_script_name, message)).start()
        elif file_type == 'js':
            threading.Thread(target=run_js_script, args=(main_script_path, user_id, user_folder, main_script_name, message)).start()
        elif file_type == 'php':
            threading.Thread(target=run_php_script, args=(main_script_path, user_id, user_folder, main_script_name, message)).start()
    except Exception as e:
        safe_reply(message, f"❌ Error processing zip: {str(e)}")
    finally:
        if cleanup_temp and temp_dir and os.path.exists(temp_dir):
            shutil.rmtree(temp_dir, ignore_errors=True)

def handle_js_file(file_path, script_owner_id, user_folder, file_name, message):
    save_user_file(script_owner_id, file_name, 'js')
    threading.Thread(target=run_js_script, args=(file_path, script_owner_id, user_folder, file_name, message)).start()

def handle_php_file(file_path, script_owner_id, user_folder, file_name, message):
    save_user_file(script_owner_id, file_name, 'php')
    threading.Thread(target=run_php_script, args=(file_path, script_owner_id, user_folder, file_name, message)).start()

def handle_py_file(file_path, script_owner_id, user_folder, file_name, message):
    save_user_file(script_owner_id, file_name, 'py')
    threading.Thread(target=run_script, args=(file_path, script_owner_id, user_folder, file_name, message)).start()

# ==============================================================================
# SMART SCRIPT RUNNERS (PYTHON, NODE.JS, PHP) WITH ISOLATION & AUTO-FIX
# ==============================================================================
def run_script(script_path, script_owner_id, user_folder, file_name, message_obj_for_reply, attempt=1):
    script_key = f"{script_owner_id}_{file_name}"
    if not os.path.exists(script_path):
        safe_reply(message_obj_for_reply, f"❌ Script `{file_name}` not found!", parse_mode='Markdown')
        remove_user_file_db(script_owner_id, file_name)
        return

    # 1. Anti-Exchange Host Token Protection
    if not guard_against_token_collision(script_path, script_owner_id, file_name, message_obj_for_reply):
        return

    # 2. Safe Auto-Fixer (BOM/UTF-8/CRLF)
    fixes = auto_fix_common_python_issues(script_path)
    if fixes and attempt == 1:
        logger.info(f"Auto-fixes applied to {file_name}: {fixes}")

    # 3. Fast Syntax Check (0.05s)
    try:
        py_compile.compile(script_path, doraise=True)
    except py_compile.PyCompileError as syn_err:
        safe_reply(
            message_obj_for_reply,
            f"❌ **Python Syntax Error in `{file_name}`:**\n```\n{str(syn_err)[:1000]}\n```",
            parse_mode='Markdown'
        )
        return

    # 4. Smart AST Dependency Auto-Installer
    installed_now, failed_now = extract_and_preinstall_python_deps(script_path, user_folder, script_owner_id, message_obj_for_reply)
    if installed_now:
        safe_reply(message_obj_for_reply, f"✅ Auto-installed modules: `{', '.join(installed_now)}`", parse_mode='Markdown')
    if failed_now:
        fail_lines = "\n".join([f"• `{m}`: {err[:100]}" for m, err in failed_now[:5]])
        safe_reply(message_obj_for_reply, f"⚠️ Kuch modules auto-install nahi ho paye:\n{fail_lines}", parse_mode='Markdown')

    # 5. Launch isolated process
    log_file_path = os.path.join(user_folder, f"{os.path.splitext(file_name)[0]}.log")
    try:
        log_file = open(log_file_path, 'w', encoding='utf-8', errors='ignore')
    except Exception as e:
        safe_reply(message_obj_for_reply, f"❌ Log file error: {e}")
        return

    try:
        startupinfo = None
        if os.name == 'nt':
            startupinfo = subprocess.STARTUPINFO()
            startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            startupinfo.wShowWindow = subprocess.SW_HIDE

        popen_kwargs = dict(
            cwd=user_folder, stdout=log_file, stderr=log_file,
            stdin=subprocess.PIPE, startupinfo=startupinfo,
            env=build_isolated_script_env(), encoding='utf-8', errors='ignore'
        )
        if os.name != 'nt':
            popen_kwargs['start_new_session'] = True

        process = subprocess.Popen([sys.executable, '-u', script_path], **popen_kwargs)
        bot_scripts[script_key] = {
            'process': process, 'log_file': log_file, 'file_name': file_name,
            'chat_id': message_obj_for_reply.chat.id if message_obj_for_reply else script_owner_id,
            'script_owner_id': script_owner_id, 'start_time': datetime.now(),
            'user_folder': user_folder, 'type': 'py', 'script_key': script_key,
            'message': message_obj_for_reply
        }
        safe_reply(message_obj_for_reply, f"✅ Python script `{file_name}` started! (PID: `{process.pid}`)", parse_mode='Markdown')
    except Exception as e:
        _close_log({'log_file': log_file})
        safe_reply(message_obj_for_reply, f"❌ Failed to start `{file_name}`: {str(e)}", parse_mode='Markdown')

def run_js_script(script_path, script_owner_id, user_folder, file_name, message_obj_for_reply, attempt=1):
    script_key = f"{script_owner_id}_{file_name}"
    if not shutil.which('node'):
        safe_reply(message_obj_for_reply, "❌ `node` (Node.js) is not installed on this server.")
        return
    if not guard_against_token_collision(script_path, script_owner_id, file_name, message_obj_for_reply):
        return

    log_file_path = os.path.join(user_folder, f"{os.path.splitext(file_name)[0]}.log")
    log_file = open(log_file_path, 'w', encoding='utf-8', errors='ignore')
    try:
        popen_kwargs = dict(
            cwd=user_folder, stdout=log_file, stderr=log_file,
            stdin=subprocess.PIPE, env=build_isolated_script_env(),
            encoding='utf-8', errors='ignore'
        )
        if os.name != 'nt':
            popen_kwargs['start_new_session'] = True
        process = subprocess.Popen(['node', script_path], **popen_kwargs)
        bot_scripts[script_key] = {
            'process': process, 'log_file': log_file, 'file_name': file_name,
            'chat_id': message_obj_for_reply.chat.id if message_obj_for_reply else script_owner_id,
            'script_owner_id': script_owner_id, 'start_time': datetime.now(),
            'user_folder': user_folder, 'type': 'js', 'script_key': script_key,
            'message': message_obj_for_reply
        }
        safe_reply(message_obj_for_reply, f"✅ JS script `{file_name}` started! (PID: `{process.pid}`)", parse_mode='Markdown')
    except Exception as e:
        _close_log({'log_file': log_file})
        safe_reply(message_obj_for_reply, f"❌ Error starting JS script `{file_name}`: {e}")

def run_php_script(script_path, script_owner_id, user_folder, file_name, message_obj_for_reply, attempt=1):
    script_key = f"{script_owner_id}_{file_name}"
    php_bin = shutil.which('php')
    if not php_bin:
        safe_reply(message_obj_for_reply, "❌ `php` is not installed on this server.")
        return
    if not guard_against_token_collision(script_path, script_owner_id, file_name, message_obj_for_reply):
        return

    log_file_path = os.path.join(user_folder, f"{os.path.splitext(file_name)[0]}.log")
    log_file = open(log_file_path, 'w', encoding='utf-8', errors='ignore')
    try:
        popen_kwargs = dict(
            cwd=user_folder, stdout=log_file, stderr=log_file,
            stdin=subprocess.PIPE, env=build_isolated_script_env(),
            encoding='utf-8', errors='ignore'
        )
        if os.name != 'nt':
            popen_kwargs['start_new_session'] = True
        process = subprocess.Popen([php_bin, script_path], **popen_kwargs)
        bot_scripts[script_key] = {
            'process': process, 'log_file': log_file, 'file_name': file_name,
            'chat_id': message_obj_for_reply.chat.id if message_obj_for_reply else script_owner_id,
            'script_owner_id': script_owner_id, 'start_time': datetime.now(),
            'user_folder': user_folder, 'type': 'php', 'script_key': script_key,
            'message': message_obj_for_reply
        }
        safe_reply(message_obj_for_reply, f"✅ PHP script `{file_name}` started! (PID: `{process.pid}`)", parse_mode='Markdown')
    except Exception as e:
        _close_log({'log_file': log_file})
        safe_reply(message_obj_for_reply, f"❌ Error starting PHP script `{file_name}`: {e}")

# --- Logic Functions ---
def _logic_send_welcome(message):
    user_id = message.from_user.id
    chat_id = message.chat.id
    user_name = message.from_user.first_name

    if is_user_banned(user_id):
        safe_send(chat_id, "❌ You are banned from using this bot.")
        return

    is_subscribed, not_joined = check_mandatory_subscription(user_id)
    if not is_subscribed and user_id not in admin_ids:
        sub_msg, markup = create_subscription_check_message(not_joined)
        safe_send(chat_id, sub_msg, reply_markup=markup, parse_mode='Markdown')
        return

    if bot_locked and user_id not in admin_ids:
        safe_send(chat_id, "⚠️ Bot locked by admin. Try later.")
        return

    if user_id not in active_users:
        add_active_user(user_id)
        safe_send(OWNER_ID, f"🎉 New user!\n👤 Name: {user_name}\n🆔 ID: `{user_id}`", parse_mode='Markdown')

    file_limit = get_user_file_limit(user_id)
    current_files = get_user_file_count(user_id)
    limit_str = str(file_limit) if file_limit != float('inf') else "Unlimited"
    expiry_info = ""

    if user_id == OWNER_ID:
        user_status = "👑 Owner"
    elif user_id in admin_ids:
        user_status = "🛡️ Admin"
    elif user_id in user_subscriptions:
        expiry_date = user_subscriptions[user_id].get('expiry')
        if expiry_date and expiry_date > datetime.now():
            user_status = "⭐ Premium"
            expiry_info = f"\n⏳ Subscription expires in: {(expiry_date - datetime.now()).days} days"
        else:
            user_status = "🆓 Free User (Expired Sub)"
            remove_subscription_db(user_id)
    else:
        user_status = "🆓 Free User"

    welcome_msg_text = (
        f"〽️ Welcome, {user_name}!\n\n"
        f"🆔 Your User ID: `{user_id}`\n"
        f"🔰 Your Status: {user_status}{expiry_info}\n"
        f"📁 Files Uploaded: {current_files} / {limit_str}\n\n"
        f"🤖 Host & run Python (`.py`), JS (`.js`), PHP (`.php`), ya `.zip` projects.\n"
        f"⚡ Smart Auto-Installer & Auto-Fixer Active!\n"
        f"🛡️ Anti-Exchange Host Guard Active!"
    )
    safe_send(chat_id, welcome_msg_text, reply_markup=create_reply_keyboard_main_menu(user_id), parse_mode='Markdown')

def _logic_updates_channel(message):
    markup = types.InlineKeyboardMarkup()
    markup.add(StyledButton('📢 Updates Channel', url=f'https://t.me/{UPDATE_CHANNEL.replace("@", "")}'))
    safe_reply(message, "Visit our Updates Channel:", reply_markup=markup)

def _logic_upload_file(message):
    user_id = message.from_user.id
    if is_user_banned(user_id):
        safe_reply(message, "❌ You are banned from using this bot."); return
    is_subscribed, not_joined = check_mandatory_subscription(user_id)
    if not is_subscribed and user_id not in admin_ids:
        sub_msg, markup = create_subscription_check_message(not_joined)
        safe_reply(message, sub_msg, reply_markup=markup, parse_mode='Markdown'); return
    if bot_locked and user_id not in admin_ids:
        safe_reply(message, "⚠️ Bot locked by admin, cannot accept files."); return

    file_limit = get_user_file_limit(user_id)
    current_files = get_user_file_count(user_id)
    if current_files >= file_limit:
        limit_str = str(file_limit) if file_limit != float('inf') else "Unlimited"
        safe_reply(message, f"⚠️ File limit ({current_files}/{limit_str}) reached. Delete files first."); return
    safe_reply(message, "📤 Send your Python (`.py`), JS (`.js`), PHP (`.php`), or ZIP (`.zip`) file.", parse_mode='Markdown')

def _logic_check_files(message):
    user_id = message.from_user.id
    if is_user_banned(user_id):
        safe_reply(message, "❌ You are banned."); return
    is_subscribed, not_joined = check_mandatory_subscription(user_id)
    if not is_subscribed and user_id not in admin_ids:
        sub_msg, markup = create_subscription_check_message(not_joined)
        safe_reply(message, sub_msg, reply_markup=markup, parse_mode='Markdown'); return

    user_files_list = user_files.get(user_id, [])
    if not user_files_list:
        safe_reply(message, "📂 Your files:\n\n(No files uploaded yet)"); return
    markup = types.InlineKeyboardMarkup(row_width=1)
    for file_name, file_type in sorted(user_files_list):
        status_icon = "🟢 Running" if is_bot_running(user_id, file_name) else "🔴 Stopped"
        markup.add(StyledButton(f"{file_name} ({file_type}) - {status_icon}", callback_data=make_file_cb('file', user_id, file_name)))
    safe_reply(message, "📂 Your files:\nClick to manage.", reply_markup=markup)

def _logic_bot_speed(message):
    user_id = message.from_user.id
    chat_id = message.chat.id
    start_t = time.time()
    wait_msg = safe_reply(message, "🏃 Testing speed...")
    bot.send_chat_action(chat_id, 'typing')
    response_time = round((time.time() - start_t) * 1000, 2)
    status = "🔓 Unlocked" if not bot_locked else "🔒 Locked"
    speed_msg = (
        f"⚡ Bot Speed & Health:\n\n"
        f"⏱️ API Response Time: `{response_time} ms`\n"
        f"🚦 Bot Status: {status}\n"
        f"🛡️ Host PID: `{HOST_PID}` (Protected)"
    )
    if wait_msg:
        safe_edit(speed_msg, chat_id, wait_msg.message_id, parse_mode='Markdown')

def _logic_contact_owner(message):
    markup = types.InlineKeyboardMarkup()
    markup.add(StyledButton('📞 Contact Owner', url=f'https://t.me/{YOUR_USERNAME.replace("@", "")}'))
    safe_reply(message, "Click to contact Owner:", reply_markup=markup)

def _logic_manual_install(message):
    manual_install_module_init(message)

def _logic_help(message):
    help_text = (
        "🤖 **SMART Hosting Bot Guide**\n\n"
        "• **Supported Files:** `.py`, `.js`, `.php`, `.zip`\n"
        "• **Auto-Requirements:** Script run hone se pehle missing Python modules automatically install hote hain.\n"
        "• **Requirement Install Button:** Kisi bhi naye Python (`requests`), Node (`npm:axios`), ya PHP (`php:curl`, `composer:pkg`) requirement ko directly chat se install karein.\n"
        "• **Anti-Exchange Protection:** Hosted bots isolated environment mein chalte hain taaki aapka main hosting bot kabhi replace/crash na ho."
    )
    safe_reply(message, help_text, parse_mode='Markdown')

# --- Admin Logic Functions ---
def _logic_subscriptions_panel(message):
    if message.from_user.id not in admin_ids:
        safe_reply(message, "⚠️ Admin permissions required."); return
    safe_reply(message, "💳 Subscription Management", reply_markup=create_subscription_menu())

def _logic_statistics(message):
    user_id = message.from_user.id
    running_bots_count = sum(
        1 for k, info in list(bot_scripts.items())
        if is_bot_running(int(k.split('_', 1)[0]), info['file_name'])
    )
    stats_msg = (
        f"📊 Bot Statistics:\n\n"
        f"👥 Total Users: {len(active_users)}\n"
        f"🚫 Banned Users: {len(banned_users)}\n"
        f"📂 Total File Records: {sum(len(v) for v in user_files.values())}\n"
        f"🟢 Total Active Bots: {running_bots_count}\n"
        f"🛡️ Host PID: {HOST_PID}"
    )
    safe_reply(message, stats_msg)

def _logic_broadcast_init(message):
    if message.from_user.id not in admin_ids:
        safe_reply(message, "⚠️ Admin permissions required."); return
    msg = safe_reply(message, "📢 Send message to broadcast to all active users.\n/cancel to abort.")
    if msg:
        bot.register_next_step_handler(msg, process_broadcast_message)

def _logic_toggle_lock_bot(message):
    if message.from_user.id not in admin_ids:
        safe_reply(message, "⚠️ Admin permissions required."); return
    global bot_locked
    bot_locked = not bot_locked
    safe_reply(message, f"🔒 Bot has been {'locked' if bot_locked else 'unlocked'}.")

def _logic_admin_panel(message):
    if message.from_user.id not in admin_ids:
        safe_reply(message, "⚠️ Admin permissions required."); return
    safe_reply(message, "👑 Admin Panel", reply_markup=create_admin_panel())

def _logic_user_management(message):
    if message.from_user.id not in admin_ids:
        safe_reply(message, "⚠️ Admin permissions required."); return
    safe_reply(message, "👥 User Management", reply_markup=create_user_management_menu())

def _logic_admin_settings(message):
    if message.from_user.id not in admin_ids:
        safe_reply(message, "⚠️ Admin permissions required."); return
    safe_reply(message, "⚙️ Admin Settings", reply_markup=create_admin_settings_menu())

def _logic_run_all_scripts(message_or_call):
    if isinstance(message_or_call, telebot.types.Message):
        admin_user_id = message_or_call.from_user.id
        reply_func = lambda text, **kw: safe_reply(message_or_call, text, **kw)
        msg_obj = message_or_call
    else:
        admin_user_id = message_or_call.from_user.id
        bot.answer_callback_query(message_or_call.id)
        reply_func = lambda text, **kw: safe_send(message_or_call.message.chat.id, text, **kw)
        msg_obj = message_or_call.message

    if admin_user_id not in admin_ids:
        reply_func("⚠️ Admin permissions required."); return

    reply_func("⏳ Starting all stopped user scripts...")
    started = 0
    for target_uid, files_list in dict(user_files).items():
        ufolder = get_user_folder(target_uid)
        for fname, ftype in files_list:
            if not is_bot_running(target_uid, fname):
                fpath = os.path.join(ufolder, fname)
                if os.path.exists(fpath):
                    target_fn = run_js_script if ftype == 'js' else (run_php_script if ftype == 'php' else run_script)
                    threading.Thread(target=target_fn, args=(fpath, target_uid, ufolder, fname, msg_obj)).start()
                    started += 1
                    time.sleep(0.5)
    reply_func(f"✅ Started `{started}` scripts.", parse_mode='Markdown')

def _logic_manage_mandatory_channels(message):
    if message.from_user.id not in admin_ids:
        safe_reply(message, "⚠️ Admin permissions required."); return
    safe_reply(message, "📢 Manage Mandatory Channels", reply_markup=create_mandatory_channels_menu())

def _logic_admin_install(message):
    if message.from_user.id not in admin_ids:
        safe_reply(message, "⚠️ Admin permissions required."); return
    msg = safe_reply(message, "🛠️ Admin Requirement Install\nFormat: `user_id req1 req2 ...` (e.g., `12345678 aiohttp telethon php:curl`)\n/cancel to abort", parse_mode='Markdown')
    if msg:
        bot.register_next_step_handler(msg, process_admin_install)

def process_admin_install(message):
    if message.from_user.id not in admin_ids:
        return
    if not message.text:
        safe_reply(message, "⚠️ Text format mein bhejein."); return
    if message.text.strip().lower() == '/cancel':
        safe_reply(message, "❌ Cancelled."); return
    parts = message.text.strip().split()
    if len(parts) < 2 or not parts[0].isdigit():
        safe_reply(message, "⚠️ Format: `user_id module1 module2`", parse_mode='Markdown'); return
    target_uid = int(parts[0])
    items = parts[1:]
    ufolder = get_user_folder(target_uid)
    lines = []
    for item in items:
        ok, info = install_single_requirement(item, target_uid, ufolder)
        lines.append(f"{'✅' if ok else '❌'} `{item}` — {info}")
    safe_reply(message, f"🛠️ **Admin Install for `{target_uid}`:**\n\n" + "\n".join(lines), parse_mode='Markdown')

# --- Handlers ---
@bot.message_handler(commands=['start', 'help'])
def command_send_welcome(message):
    if message.text == '/help':
        _logic_help(message)
    else:
        _logic_send_welcome(message)

@bot.message_handler(commands=['status', 'statistics'])
def command_show_status(message):
    _logic_statistics(message)

BUTTON_TEXT_TO_LOGIC = {
    "📢 Updates Channel": _logic_updates_channel,
    "📤 Upload File": _logic_upload_file,
    "📂 Check Files": _logic_check_files,
    "⚡ Bot Speed": _logic_bot_speed,
    "📞 Contact Owner": _logic_contact_owner,
    "📊 Statistics": _logic_statistics,
    "💳 Subscriptions": _logic_subscriptions_panel,
    "📢 Broadcast": _logic_broadcast_init,
    "🔒 Lock Bot": _logic_toggle_lock_bot,
    "🟢 Running All Code": _logic_run_all_scripts,
    "👑 Admin Panel": _logic_admin_panel,
    "📢 Channel Add": _logic_manage_mandatory_channels,
    "👥 User Management": _logic_user_management,
    "🛠️ Admin Install": _logic_admin_install,
    "⚙️ Settings": _logic_admin_settings,
    "📦 Requirement Install": _logic_manual_install,
    "📦 Manual Install": _logic_manual_install,
    "🆘 Help": _logic_help
}

@bot.message_handler(func=lambda message: message.text in BUTTON_TEXT_TO_LOGIC)
def handle_button_text(message):
    BUTTON_TEXT_TO_LOGIC[message.text](message)

@bot.message_handler(commands=['manualinstall', 'req'])
def command_manual_install(message):
    _logic_manual_install(message)

@bot.message_handler(content_types=['document'])
def handle_file_upload_doc(message):
    user_id = message.from_user.id
    chat_id = message.chat.id
    if is_user_banned(user_id):
        safe_reply(message, "❌ You are banned."); return
    is_subscribed, not_joined = check_mandatory_subscription(user_id)
    if not is_subscribed and user_id not in admin_ids:
        sub_msg, markup = create_subscription_check_message(not_joined)
        safe_reply(message, sub_msg, reply_markup=markup, parse_mode='Markdown'); return
    if bot_locked and user_id not in admin_ids:
        safe_reply(message, "⚠️ Bot locked by admin."); return

    file_limit = get_user_file_limit(user_id)
    if get_user_file_count(user_id) >= file_limit:
        safe_reply(message, "⚠️ File limit reached. Delete old files first."); return

    doc = message.document
    file_name = safe_filename(doc.file_name)
    if not file_name:
        safe_reply(message, "⚠️ Invalid file name."); return
    file_ext = os.path.splitext(file_name)[1].lower()
    if file_ext not in ['.py', '.js', '.php', '.zip']:
        safe_reply(message, "⚠️ Unsupported type! Only `.py`, `.js`, `.php`, `.zip` allowed.", parse_mode='Markdown'); return
    if doc.file_size > 20 * 1024 * 1024:
        safe_reply(message, "⚠️ File too large (Max 20 MB)."); return

    try:
        wait_msg = safe_reply(message, f"⏳ Downloading `{file_name}`...", parse_mode='Markdown')
        file_info = bot.get_file(doc.file_id)
        content = bot.download_file(file_info.file_path)
        if wait_msg:
            safe_edit(f"✅ Downloaded `{file_name}`. Analyzing & starting...", chat_id, wait_msg.message_id, parse_mode='Markdown')

        user_folder = get_user_folder(user_id)
        if file_ext == '.zip':
            handle_zip_file(content, file_name, message)
        else:
            file_path = os.path.join(user_folder, file_name)
            with open(file_path, 'wb') as f:
                f.write(content)

            if not guard_against_token_collision(file_path, user_id, file_name, message):
                os.remove(file_path)
                return

            is_safe, sec_msg = check_code_security(file_path, file_ext[1:])
            if not is_safe:
                markup = types.InlineKeyboardMarkup()
                markup.row(
                    StyledButton("✅ Approve", callback_data=make_file_cb('approve_file', user_id, file_name)),
                    StyledButton("❌ Reject", callback_data=make_file_cb('reject_file', user_id, file_name))
                )
                for aid in admin_ids:
                    safe_send(aid, f"🚨 Approval needed:\n👤 User: {user_id}\n📁 File: {file_name}\n⚠️ Reason: {sec_msg}", reply_markup=markup)
                safe_reply(message, "⏳ File under security review.")
                return

            if file_ext == '.py': handle_py_file(file_path, user_id, user_folder, file_name, message)
            elif file_ext == '.js': handle_js_file(file_path, user_id, user_folder, file_name, message)
            elif file_ext == '.php': handle_php_file(file_path, user_id, user_folder, file_name, message)
    except Exception as e:
        logger.error(f"Upload error: {e}", exc_info=True)
        safe_reply(message, f"❌ Error handling file: {str(e)}")

# --- Callback Query Router ---
@bot.callback_query_handler(func=lambda call: True)
def handle_callbacks(call):
    user_id = call.from_user.id
    data = call.data
    if is_user_banned(user_id) and data != 'back_to_main':
        bot.answer_callback_query(call.id, "❌ You are banned.", show_alert=True); return

    try:
        if data == 'upload':
            bot.answer_callback_query(call.id)
            safe_send(call.message.chat.id, "📤 Send your `.py`, `.js`, `.php`, or `.zip` file.", parse_mode='Markdown')
        elif data == 'check_files':
            bot.answer_callback_query(call.id)
            _logic_check_files(call.message)
        elif data == 'manual_install':
            bot.answer_callback_query(call.id)
            manual_install_module_init(call.message)
        elif data == 'speed':
            bot.answer_callback_query(call.id)
            _logic_bot_speed(call.message)
        elif data == 'stats':
            bot.answer_callback_query(call.id)
            _logic_statistics(call.message)
        elif data == 'back_to_main':
            bot.answer_callback_query(call.id)
            safe_edit("〽️ Main Menu", call.message.chat.id, call.message.message_id, reply_markup=create_main_menu_inline(user_id))
        elif data.startswith('file_'):
            owner_str, fname = split_file_cb(data)
            owner_id = int(owner_str)
            if user_id != owner_id and user_id not in admin_ids:
                bot.answer_callback_query(call.id, "⚠️ Permission denied.", show_alert=True); return
            bot.answer_callback_query(call.id)
            running = is_bot_running(owner_id, fname)
            safe_edit(
                f"⚙️ Controls for `{fname}`\nStatus: {'🟢 Running' if running else '🔴 Stopped'}",
                call.message.chat.id, call.message.message_id,
                reply_markup=create_control_buttons(owner_id, fname, running), parse_mode='Markdown'
            )
        elif data.startswith('start_'):
            owner_str, fname = split_file_cb(data)
            owner_id = int(owner_str)
            if user_id != owner_id and user_id not in admin_ids:
                bot.answer_callback_query(call.id, "⚠️ Permission denied.", show_alert=True); return
            finfo = next((f for f in user_files.get(owner_id, []) if f[0] == fname), None)
            if not finfo:
                bot.answer_callback_query(call.id, "⚠️ File not found.", show_alert=True); return
            ufolder = get_user_folder(owner_id)
            fpath = os.path.join(ufolder, fname)
            bot.answer_callback_query(call.id, f"⏳ Starting {fname}...")
            fn = run_js_script if finfo[1] == 'js' else (run_php_script if finfo[1] == 'php' else run_script)
            threading.Thread(target=fn, args=(fpath, owner_id, ufolder, fname, call.message)).start()
        elif data.startswith('stop_'):
            owner_str, fname = split_file_cb(data)
            owner_id = int(owner_str)
            if user_id != owner_id and user_id not in admin_ids:
                bot.answer_callback_query(call.id, "⚠️ Permission denied.", show_alert=True); return
            skey = f"{owner_id}_{fname}"
            if skey in bot_scripts:
                kill_process_tree(bot_scripts[skey])
                bot_scripts.pop(skey, None)
            bot.answer_callback_query(call.id, f"🔴 Stopped {fname}")
            safe_edit(f"⚙️ Controls for `{fname}`\nStatus: 🔴 Stopped", call.message.chat.id, call.message.message_id,
                      reply_markup=create_control_buttons(owner_id, fname, False), parse_mode='Markdown')
        elif data.startswith('restart_'):
            owner_str, fname = split_file_cb(data)
            owner_id = int(owner_str)
            if user_id != owner_id and user_id not in admin_ids:
                bot.answer_callback_query(call.id, "⚠️ Permission denied.", show_alert=True); return
            skey = f"{owner_id}_{fname}"
            if skey in bot_scripts:
                kill_process_tree(bot_scripts[skey])
                bot_scripts.pop(skey, None)
                time.sleep(1)
            finfo = next((f for f in user_files.get(owner_id, []) if f[0] == fname), None)
            if finfo:
                ufolder = get_user_folder(owner_id)
                fpath = os.path.join(ufolder, fname)
                bot.answer_callback_query(call.id, f"🔄 Restarting {fname}...")
                fn = run_js_script if finfo[1] == 'js' else (run_php_script if finfo[1] == 'php' else run_script)
                threading.Thread(target=fn, args=(fpath, owner_id, ufolder, fname, call.message)).start()
        elif data.startswith('delete_'):
            owner_str, fname = split_file_cb(data)
            owner_id = int(owner_str)
            if user_id != owner_id and user_id not in admin_ids:
                bot.answer_callback_query(call.id, "⚠️ Permission denied.", show_alert=True); return
            skey = f"{owner_id}_{fname}"
            if skey in bot_scripts:
                kill_process_tree(bot_scripts[skey])
                bot_scripts.pop(skey, None)
            ufolder = get_user_folder(owner_id)
            for p in [os.path.join(ufolder, fname), os.path.join(ufolder, f"{os.path.splitext(fname)[0]}.log")]:
                if os.path.exists(p):
                    os.remove(p)
            remove_user_file_db(owner_id, fname)
            bot.answer_callback_query(call.id, f"🗑️ Deleted {fname}")
            safe_edit(f"🗑️ Deleted `{fname}`.", call.message.chat.id, call.message.message_id, parse_mode='Markdown')
        elif data.startswith('logs_'):
            owner_str, fname = split_file_cb(data)
            owner_id = int(owner_str)
            if user_id != owner_id and user_id not in admin_ids:
                bot.answer_callback_query(call.id, "⚠️ Permission denied.", show_alert=True); return
            log_path = os.path.join(get_user_folder(owner_id), f"{os.path.splitext(fname)[0]}.log")
            if not os.path.exists(log_path):
                bot.answer_callback_query(call.id, "⚠️ No logs found.", show_alert=True); return
            bot.answer_callback_query(call.id)
            with open(log_path, 'r', encoding='utf-8', errors='ignore') as f:
                content = f.read()[-3500:] or "(Log empty)"
            diagnosis, _ = diagnose_crash_log(content)
            safe_send(call.message.chat.id, f"📜 **Logs for `{fname}`:**\n🔍 **Diagnostic:** {diagnosis}\n```\n{content}\n```", parse_mode='Markdown')
        elif data == 'run_all_scripts' and user_id in admin_ids:
            _logic_run_all_scripts(call)
        elif data == 'admin_install' and user_id in admin_ids:
            bot.answer_callback_query(call.id)
            _logic_admin_install(call.message)
        elif data.startswith('approve_file_') and user_id in admin_ids:
            uid, fname = parse_approval_cb(data)
            ufolder = get_user_folder(uid)
            fpath = os.path.join(ufolder, fname)
            ext = os.path.splitext(fname)[1].lower()
            if ext == '.py': handle_py_file(fpath, uid, ufolder, fname, call.message)
            elif ext == '.js': handle_js_file(fpath, uid, ufolder, fname, call.message)
            elif ext == '.php': handle_php_file(fpath, uid, ufolder, fname, call.message)
            bot.answer_callback_query(call.id, "✅ Approved")
            safe_edit(f"✅ Approved `{fname}` for `{uid}`", call.message.chat.id, call.message.message_id, parse_mode='Markdown')
        elif data.startswith('reject_file_') and user_id in admin_ids:
            uid, fname = parse_approval_cb(data)
            fpath = os.path.join(get_user_folder(uid), fname)
            if os.path.exists(fpath): os.remove(fpath)
            bot.answer_callback_query(call.id, "❌ Rejected")
            safe_edit(f"❌ Rejected `{fname}` for `{uid}`", call.message.chat.id, call.message.message_id, parse_mode='Markdown')
        else:
            bot.answer_callback_query(call.id, "Action processed.")
    except Exception as e:
        logger.error(f"Callback error ({data}): {e}", exc_info=True)
        try: bot.answer_callback_query(call.id, "Error processing request.", show_alert=True)
        except Exception: pass

def process_broadcast_message(message):
    if message.from_user.id not in admin_ids:
        return
    if message.text and message.text.strip().lower() == '/cancel':
        safe_reply(message, "Broadcast cancelled."); return
    sent = 0
    for uid in list(active_users):
        try:
            bot.copy_message(uid, message.chat.id, message.message_id)
            sent += 1
            time.sleep(0.05)
        except Exception:
            pass
    safe_reply(message, f"📢 Broadcast sent to `{sent}` users.", parse_mode='Markdown')

# --- Cleanup ---
def cleanup():
    for key in list(bot_scripts.keys()):
        if key in bot_scripts:
            kill_process_tree(bot_scripts[key])
atexit.register(cleanup)

if __name__ == '__main__':
    logger.info(f"🤖 SMART Hosting Bot Starting | Host PID: {HOST_PID} | Python: {sys.version.split()[0]}")
    keep_alive()
    threading.Thread(target=watchdog_loop, daemon=True).start()
    while True:
        try:
            bot.infinity_polling(logger_level=logging.INFO, timeout=60, long_polling_timeout=30)
        except Exception as e:
            logger.error(f"Polling error: {e}")
            time.sleep(5)
