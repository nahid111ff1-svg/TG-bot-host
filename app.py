"""
Nahid Hosting — Multi-bot hosting and management platform.
Owner contact: @nahidpro19
"""
import os, json, time, uuid, shutil, subprocess, threading, signal, secrets, re, zipfile, stat, shlex, sys
from collections import deque
from pathlib import Path
from functools import wraps
from flask import (
    Flask, request, redirect, url_for, session,
    render_template, jsonify, Response, send_from_directory, abort
)
from werkzeug.utils import secure_filename
from werkzeug.security import generate_password_hash, check_password_hash

APP_DIR = Path(__file__).parent
DATA_DIR = APP_DIR / "data"
USERS_FILE = DATA_DIR / "users.json"
PRICING_FILE = DATA_DIR / "pricing.json"
ADMIN_FILE = DATA_DIR / "admin.json"
ACCESS_FILE = DATA_DIR / "access.json"
FILES_ROOT = APP_DIR / "user_files"
DATA_DIR.mkdir(exist_ok=True)
FILES_ROOT.mkdir(exist_ok=True)

DEFAULT_OWNER_USER = os.environ.get("OWNER_USERNAME", "nahidmod")
DEFAULT_OWNER_PASS = os.environ.get("OWNER_PASSWORD", "devnahid99")

def load_admin():
    if ADMIN_FILE.exists():
        try: return json.loads(ADMIN_FILE.read_text())
        except Exception: pass
    data = {"username": DEFAULT_OWNER_USER, "password_hash": generate_password_hash(DEFAULT_OWNER_PASS)}
    save_admin(data)
    return data

def save_admin(data):
    tmp = ADMIN_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2))
    os.replace(tmp, ADMIN_FILE)



def load_access_settings():
    defaults = {"enabled": False, "limit": 10, "duration": "24h"}
    try:
        if ACCESS_FILE.exists():
            saved = json.loads(ACCESS_FILE.read_text(encoding="utf-8"))
            if isinstance(saved, dict):
                defaults.update(saved)
    except Exception:
        pass
    defaults["enabled"] = bool(defaults.get("enabled", False))
    try:
        defaults["limit"] = max(0, min(100000, int(defaults.get("limit", 10))))
    except (TypeError, ValueError):
        defaults["limit"] = 10
    if defaults.get("duration") not in ("24h", "15d", "1m"):
        defaults["duration"] = "24h"
    return defaults

def save_access_settings(settings):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    temp = ACCESS_FILE.with_suffix(".tmp")
    temp.write_text(json.dumps(settings, indent=2), encoding="utf-8")
    os.replace(temp, ACCESS_FILE)

def temporary_account_expiry(duration):
    seconds = {"24h": 86400, "15d": 15 * 86400, "1m": 30 * 86400}
    return time.time() + seconds[duration]

def admin_matches(username, password):
    data = load_admin()
    return username == data.get("username") and check_password_hash(data.get("password_hash", ""), password)

def add_duration(base, amount, unit):
    amount = int(amount)
    seconds = {"hours":3600, "days":86400, "months":30*86400, "years":365*86400}
    if unit not in seconds or amount < 1 or amount > 100000: raise ValueError("Invalid expiry duration")
    return float(base) + amount * seconds[unit]

DEFAULT_PRICING = {
    "currency": "৳",
    "contact": "Telegram: @nahidpro19",
    "plans": [
        {"name":"24 Hours Plan","duration":"24 Hours","duration_value":24,"duration_unit":"hours","price":"0","features":"🎁 ফ্রি প্ল্যান · বেসিক বট হোস্টিং"},
        {"name":"7 Days Plan","duration":"7 Days","duration_value":7,"duration_unit":"days","price":"50","features":"⚡ ৭ দিনের বট হোস্টিং ও লাইভ লগ"},
        {"name":"15 Days Plan","duration":"15 Days","duration_value":15,"duration_unit":"days","price":"99","features":"🚀 ১৫ দিনের বট হোস্টিং ও প্যাকেজ ইনস্টল"},
        {"name":"30 Days Plan","duration":"30 Days","duration_value":30,"duration_unit":"days","price":"199","features":"🔥 ৩০ দিনের হোস্টিং ও বট কন্ট্রোল"},
        {"name":"Lifetime Plan","duration":"Lifetime","duration_value":100,"duration_unit":"years","price":"599","features":"👑 লাইফটাইম অ্যাক্সেস · সকল মূল ফিচার"},
    ],
}

app = Flask(__name__)
# Keep sessions stable across restarts when the host has not supplied SECRET_KEY.
SECRET_KEY_FILE = DATA_DIR / "secret_key"
if os.environ.get("SECRET_KEY"):
    app.secret_key = os.environ["SECRET_KEY"]
else:
    if not SECRET_KEY_FILE.exists():
        SECRET_KEY_FILE.write_text(secrets.token_urlsafe(48), encoding="utf-8")
        try: SECRET_KEY_FILE.chmod(0o600)
        except OSError: pass
    app.secret_key = SECRET_KEY_FILE.read_text(encoding="utf-8").strip()
app.config["MAX_CONTENT_LENGTH"] = 200 * 1024 * 1024  # 200MB upload

# ---------- storage ----------
_lock = threading.Lock()

def load_users():
    if not USERS_FILE.exists():
        return {}
    try:
        return json.loads(USERS_FILE.read_text())
    except Exception:
        return {}

def save_users(u):
    with _lock:
        USERS_FILE.write_text(json.dumps(u, indent=2))

def load_pricing():
    if not PRICING_FILE.exists():
        save_pricing(DEFAULT_PRICING)
        return DEFAULT_PRICING
    try:
        data = json.loads(PRICING_FILE.read_text())
        for plan in data.get("plans", []):
            if "duration_value" not in plan or "duration_unit" not in plan:
                label = str(plan.get("duration", "1 Days")).strip().lower()
                match = __import__("re").search(r"(\d+)\s*(hour|day|month|year)", label)
                if match:
                    plan["duration_value"] = int(match.group(1))
                    plan["duration_unit"] = match.group(2) + ("s" if int(match.group(1)) != 1 else "s")
                elif "lifetime" in label:
                    plan["duration_value"], plan["duration_unit"] = 100, "years"
                else:
                    plan["duration_value"], plan["duration_unit"] = 1, "days"
        return data
    except Exception:
        return DEFAULT_PRICING

def save_pricing(p):
    with _lock:
        PRICING_FILE.write_text(json.dumps(p, indent=2))

def user_dir(username):
    d = FILES_ROOT / username
    d.mkdir(parents=True, exist_ok=True)
    return d

# ---------- process manager ----------
PROCS = {}

def _reader(username, proc):
    buf = PROCS[username]["logs"]
    try:
        for line in iter(proc.stdout.readline, b""):
            try:
                txt = line.decode("utf-8", errors="replace").rstrip()
            except Exception:
                txt = str(line)
            buf.append(f"[{time.strftime('%H:%M:%S')}] {txt}")
    except Exception as e:
        buf.append(f"[reader-error] {e}")
    finally:
        buf.append(f"[exit] process ended with code {proc.poll()}")

def start_process(username, filename):
    stop_process(username)
    udir = user_dir(username)
    fpath = udir / filename
    if not fpath.exists():
        return False, "File not found"
    ext = fpath.suffix.lower()
    if ext == ".py":
        cmd = ["python", "-u", str(fpath)]
    elif ext in (".js", ".mjs", ".cjs"):
        cmd = ["node", str(fpath)]
    elif ext == ".sh":
        cmd = ["bash", str(fpath)]
    else:
        return False, f"Unsupported file type: {ext}"
    try:
        proc = subprocess.Popen(
            cmd, cwd=str(udir),
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            bufsize=1,
        )
    except FileNotFoundError as e:
        return False, f"Runtime not installed: {e}"
    logs = deque(maxlen=2000)
    logs.append(f"[start] {' '.join(cmd)}")
    PROCS[username] = {"proc": proc, "logs": logs, "file": filename}
    t = threading.Thread(target=_reader, args=(username, proc), daemon=True)
    t.start()
    PROCS[username]["thread"] = t
    return True, "started"

def stop_process(username):
    info = PROCS.get(username)
    if not info:
        return False
    p = info["proc"]
    if p.poll() is None:
        try:
            p.terminate()
            try:
                p.wait(timeout=3)
            except subprocess.TimeoutExpired:
                p.kill()
        except Exception:
            pass
        info["logs"].append("[stop] process terminated")
    return True

def is_running(username):
    info = PROCS.get(username)
    return bool(info and info["proc"].poll() is None)

def get_logs(username):
    info = PROCS.get(username)
    if not info:
        return []
    return list(info["logs"])

# ---------- install module ----------
INSTALL_LOGS = {}

def run_install(username, command):
    parts = command.strip().split()
    if not parts:
        return False, "empty command"
    if parts[0] not in ("pip", "pip3", "npm"):
        return False, "Only 'pip install <pkg>' or 'npm install <pkg>' allowed"
    if len(parts) < 3 or parts[1] != "install":
        return False, "Format: pip install <module>  OR  npm install <module>"
    if any(c in command for c in [";", "&", "|", "`", "$(", ">"]):
        return False, "Invalid characters"
    logs = INSTALL_LOGS.setdefault(username, deque(maxlen=1000))
    logs.append(f"[install] $ {command}")
    cwd = str(user_dir(username))
    def worker():
        try:
            p = subprocess.Popen(parts, cwd=cwd,
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            for line in iter(p.stdout.readline, b""):
                logs.append(line.decode("utf-8", errors="replace").rstrip())
            p.wait()
            logs.append(f"[install] finished with code {p.returncode}")
        except Exception as e:
            logs.append(f"[install-error] {e}")
    threading.Thread(target=worker, daemon=True).start()
    return True, "installing"

# ---------- auth ----------
def is_owner():
    return session.get("role") == "owner"

def current_user():
    return session.get("username")

def user_valid(username):
    users = load_users()
    u = users.get(username)
    if not u:
        return False, "User not found"
    if u.get("expires_at") and time.time() > u["expires_at"]:
        stop_process(username)
        for bot in load_bots(username):
            stop_bot_process(username, bot.get("id", ""))
        return False, "Account expired"
    return True, u

def require_owner(f):
    @wraps(f)
    def w(*a, **kw):
        if not is_owner():
            return redirect(url_for("login"))
        return f(*a, **kw)
    return w

def require_user(f):
    @wraps(f)
    def w(*a, **kw):
        u = current_user()
        if not u or session.get("role") != "user":
            return redirect(url_for("login"))
        ok, _ = user_valid(u)
        if not ok:
            session.clear()
            return redirect(url_for("login"))
        return f(*a, **kw)
    return w

# ---------- routes ----------
@app.route("/")
def home():
    if is_owner():
        return redirect(url_for("owner_dashboard"))
    if current_user():
        return redirect(url_for("user_dashboard"))
    return redirect(url_for("landing"))

@app.route("/home")
def landing():
    return render_template("landing.html", pricing=load_pricing())

@app.route("/pricing")
def pricing_page():
    return render_template("pricing.html", pricing=load_pricing())

@app.route("/login", methods=["GET", "POST"])
def login():
    error = None
    if request.method == "POST":
        u = request.form.get("username", "").strip()
        p = request.form.get("password", "")
        admin = load_admin()
        if admin_matches(u, p):
            session.clear()
            session["role"] = "owner"
            session["username"] = admin["username"]
            return redirect(url_for("owner_dashboard"))
        users = load_users()
        info = users.get(u)
        if info is None:
            access_settings = load_access_settings()
            random_user_count = sum(1 for record in users.values() if record.get("random_access"))
            valid_username = bool(re.fullmatch(r"[A-Za-z0-9_.-]{3,32}", u))
            if (access_settings["enabled"] and random_user_count < access_settings["limit"]
                    and valid_username and len(p) >= 6):
                info = {
                    "password": generate_password_hash(p),
                    "created_at": time.time(),
                    "expires_at": temporary_account_expiry(access_settings["duration"]),
                    "token": secrets.token_urlsafe(24),
                    "plan": "Random Access",
                    "random_access": True,
                }
                users[u] = info
                save_users(users)
                user_dir(u)
        password_ok = False
        if info:
            stored = info.get("password", "")
            if str(stored).startswith(("scrypt:", "pbkdf2:")):
                password_ok = check_password_hash(stored, p)
            else:
                password_ok = secrets.compare_digest(str(stored), p)
                if password_ok:
                    info["password"] = generate_password_hash(p)
                    users[u] = info
                    save_users(users)
        if info and password_ok:
            ok, _ = user_valid(u)
            if not ok:
                error = "Account expired"
            else:
                session.clear()
                session["role"] = "user"
                session["username"] = u
                return redirect(url_for("user_dashboard"))
        else:
            error = "Invalid credentials"
    return render_template("login.html", error=error)

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("landing"))

@app.route("/auto/<token>")
def auto_login(token):
    users = load_users()
    for uname, info in users.items():
        if info.get("token") == token:
            ok, _ = user_valid(uname)
            if not ok:
                return "Account expired", 403
            session.clear()
            session["role"] = "user"
            session["username"] = uname
            return redirect(url_for("user_dashboard"))
    return "Invalid link", 404

# ---------- owner ----------
@app.route("/owner")
@require_owner
def owner_dashboard():
    users = load_users()
    access_settings = load_access_settings()
    random_user_count = sum(1 for record in users.values() if record.get("random_access"))
    return render_template("owner.html", users=users, now=time.time(),
                           base_url=request.host_url.rstrip("/"), pricing=load_pricing(),
                           admin=load_admin(), access=access_settings,
                           random_count=random_user_count)

@app.route("/owner/create", methods=["POST"])
@require_owner
def owner_create():
    u=request.form.get("username","").strip()
    p=request.form.get("password","")
    if not re.fullmatch(r"[A-Za-z0-9_.-]{3,32}",u) or len(p)<6: return redirect(url_for("owner_dashboard")+"#users")
    users=load_users()
    if u in users: return redirect(url_for("owner_dashboard")+"#users")
    try:
        expiry = 0 if request.form.get("no_expiry") == "1" else add_duration(time.time(),request.form.get("duration_value","24"),request.form.get("duration_unit","hours"))
    except Exception: return redirect(url_for("owner_dashboard")+"#users")
    users[u]={"password":generate_password_hash(p),"created_at":time.time(),"expires_at":expiry,
              "token":secrets.token_urlsafe(24),"plan":request.form.get("plan","Custom")}
    save_users(users); user_dir(u)
    return redirect(url_for("owner_dashboard")+"#users")

@app.route("/owner/user/<username>/update", methods=["POST"])
@require_owner
def owner_user_update(username):
    users=load_users()
    if username not in users: abort(404)
    new_name=request.form.get("username",username).strip()
    new_password=request.form.get("password","")
    if not re.fullmatch(r"[A-Za-z0-9_.-]{3,32}",new_name) or (new_name!=username and new_name in users):
        return redirect(url_for("owner_dashboard")+"#users")
    info=users.pop(username)
    if new_password:
        if len(new_password)<6:
            users[username]=info; save_users(users); return redirect(url_for("owner_dashboard")+"#users")
        info["password"]=generate_password_hash(new_password)
    try:
        value=request.form.get("duration_value","").strip()
        if request.form.get("no_expiry") == "1":
            info["expires_at"] = 0
        elif value:
            info["expires_at"]=add_duration(time.time(),value,request.form.get("duration_unit","hours"))
    except Exception:
        users[username]=info; save_users(users); return redirect(url_for("owner_dashboard")+"#users")
    info["updated_at"]=time.time(); users[new_name]=info; save_users(users)
    if new_name!=username:
        old,new=FILES_ROOT/username,FILES_ROOT/new_name
        if old.exists() and not new.exists(): old.rename(new)
        stop_process(username)
    return redirect(url_for("owner_dashboard")+"#users")

@app.route("/owner/user/<username>/renew", methods=["POST"])
@require_owner
def owner_user_renew(username):
    users=load_users()
    if username in users:
        try:
            base=max(float(users[username].get("expires_at") or time.time()),time.time())
            users[username]["expires_at"]=add_duration(base,request.form.get("duration_value","1"),request.form.get("duration_unit","days"))
            save_users(users)
        except Exception: pass
    return redirect(url_for("owner_dashboard")+"#users")

@app.route("/owner/delete/<username>", methods=["POST"])
@require_owner
def owner_delete(username):
    users=load_users()
    if username in users:
        stop_process(username); PROCS.pop(username,None)
        for bot in load_bots(username): stop_bot_process(username, bot.get("id", ""))
        all_bots = load_all_bots(); all_bots.pop(username, None); save_all_bots(all_bots)
        del users[username]; save_users(users)
        shutil.rmtree(FILES_ROOT/username,ignore_errors=True)
    return redirect(url_for("owner_dashboard")+"#users")

@app.route("/owner/pricing", methods=["POST"])
@require_owner
def owner_pricing():
    pricing=load_pricing()
    pricing["currency"]=request.form.get("currency","৳").strip() or "৳"
    pricing["contact"]=request.form.get("contact","").strip()
    plans=[]
    names=request.form.getlist("p_name"); vals=request.form.getlist("p_duration_value")
    units=request.form.getlist("p_duration_unit"); prices=request.form.getlist("p_price")
    feats=request.form.getlist("p_features")
    for i,name in enumerate(names):
        if not name.strip(): continue
        try:
            value=int(vals[i]); unit=units[i]; add_duration(time.time(),value,unit)
        except Exception: continue
        label={"hours":"Hours","days":"Days","months":"Months","years":"Years"}[unit]
        plans.append({"name":name.strip()[:50],"duration_value":value,"duration_unit":unit,
                      "duration":f"{value} {label}","price":prices[i].strip() if i<len(prices) else "0",
                      "features":feats[i].strip() if i<len(feats) else ""})
    pricing["plans"]=plans; save_pricing(pricing)
    return redirect(url_for("owner_dashboard")+"#plans")



@app.route("/owner/access-settings", methods=["POST"])
@require_owner
def owner_access_settings():
    enabled = request.form.get("enabled") == "on"
    try:
        limit = int(request.form.get("limit", "10"))
        if limit < 0 or limit > 100000:
            raise ValueError
    except (TypeError, ValueError):
        return redirect(url_for("owner_dashboard") + "#random-access")
    duration = request.form.get("duration", "24h")
    if duration not in ("24h", "15d", "1m"):
        return redirect(url_for("owner_dashboard") + "#random-access")
    save_access_settings({"enabled": enabled, "limit": limit, "duration": duration})
    return redirect(url_for("owner_dashboard") + "#random-access")

@app.route("/owner/settings", methods=["POST"])
@require_owner
def owner_settings():
    admin=load_admin()
    username=request.form.get("admin_username","").strip()
    old=request.form.get("current_password","")
    new=request.form.get("new_password","")
    if not re.fullmatch(r"[A-Za-z0-9_.-]{3,32}",username): return redirect(url_for("owner_dashboard")+"#settings")
    if not check_password_hash(admin["password_hash"],old): return redirect(url_for("owner_dashboard")+"#settings")
    if new and len(new)<8: return redirect(url_for("owner_dashboard")+"#settings")
    admin["username"]=username
    if new: admin["password_hash"]=generate_password_hash(new)
    save_admin(admin); session["username"]=username
    return redirect(url_for("owner_dashboard")+"#settings")

# ---------- isolated multi-bot workspaces ----------
BOTS_FILE = DATA_DIR / "bots.json"
BOT_PROCS = {}
BOT_INSTALL_LOGS = {}
BOT_LOCK = threading.RLock()


def load_all_bots():
    try:
        data = json.loads(BOTS_FILE.read_text(encoding="utf-8")) if BOTS_FILE.exists() else {}
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_all_bots(data):
    tmp = BOTS_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.replace(tmp, BOTS_FILE)


def load_bots(username):
    return load_all_bots().get(username, [])


def save_bots(username, bots):
    with BOT_LOCK:
        data = load_all_bots()
        data[username] = bots
        save_all_bots(data)


def get_bot(username, bot_id):
    return next((b for b in load_bots(username) if b.get("id") == bot_id), None)


def bot_dir(username, bot_id):
    # bot_id is generated server-side; resolve and verify containment regardless.
    root = (user_dir(username) / "bots" / bot_id).resolve()
    base = (user_dir(username) / "bots").resolve()
    if root == base or base not in root.parents:
        abort(400, "Invalid bot workspace")
    root.mkdir(parents=True, exist_ok=True)
    return root


def bot_path(username, bot_id, relative):
    root = bot_dir(username, bot_id).resolve()
    target = (root / relative).resolve()
    if target != root and root not in target.parents:
        raise ValueError("Path must stay inside this bot workspace")
    return target


def bot_process_key(username, bot_id):
    return f"{username}:{bot_id}"


def bot_is_running(username, bot_id):
    info = BOT_PROCS.get(bot_process_key(username, bot_id))
    return bool(info and info["proc"].poll() is None)


def stop_bot_process(username, bot_id):
    key = bot_process_key(username, bot_id)
    info = BOT_PROCS.get(key)
    if not info:
        return False
    proc = info["proc"]
    if proc.poll() is None:
        try:
            proc.terminate()
            try: proc.wait(timeout=4)
            except subprocess.TimeoutExpired: proc.kill()
        except Exception: pass
        info["logs"].append("[stop] Process stopped")
    return True


def start_bot_process(username, bot_id, filename=None):
    bot = get_bot(username, bot_id)
    if not bot:
        return False, "Bot not found"
    key = bot_process_key(username, bot_id)
    stop_bot_process(username, bot_id)
    chosen = (filename or bot.get("entry_file") or "").strip()
    try:
        path = bot_path(username, bot_id, chosen)
    except ValueError as exc:
        return False, str(exc)
    if not path.is_file():
        return False, "Entry file not found. Upload your project or select a valid entry file."
    ext = path.suffix.lower()
    if ext == ".py":
        venv_python = bot_dir(username, bot_id) / ".venv" / "bin" / "python"
        cmd = [str(venv_python), "-u", str(path)] if venv_python.is_file() else [sys.executable, "-u", str(path)]
    elif ext in (".js", ".mjs", ".cjs"): cmd = ["node", str(path)]
    elif ext == ".sh": cmd = ["bash", str(path)]
    else: return False, "Supported entry files: .py, .js, .mjs, .cjs, .sh"
    logs = deque(maxlen=2000)
    # Automatically install dependencies from the uploaded project before starting it.
    install_logs = BOT_INSTALL_LOGS.setdefault(key, deque(maxlen=500))
    workspace = bot_dir(username, bot_id)
    try:
        if ext == ".py":
            requirements = workspace / "requirements.txt"
            if requirements.is_file():
                venv_python = workspace / ".venv" / "bin" / "python"
                if not venv_python.is_file():
                    logs.append("[setup] Creating isolated Python virtual environment...")
                    created = subprocess.run([sys.executable, "-m", "venv", str(workspace / ".venv")], cwd=str(workspace), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=180)
                    if created.returncode != 0:
                        return False, "Python venv তৈরি করা যায়নি: " + created.stdout.decode("utf-8", errors="replace")[-1200:]
                logs.append("[setup] requirements.txt পাওয়া গেছে — প্যাকেজ ইনস্টল হচ্ছে...")
                install_logs.append("[auto-install] Installing requirements.txt...")
                result = subprocess.run([str(venv_python), "-m", "pip", "install", "-r", str(requirements)], cwd=str(workspace), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=600)
                output = result.stdout.decode("utf-8", errors="replace")
                install_logs.extend(output.splitlines()[-200:])
                if result.returncode != 0:
                    logs.append("[setup-error] requirements.txt installation failed")
                    return False, "requirements.txt ইনস্টল ব্যর্থ হয়েছে। Install Logs দেখুন।"
                cmd = [str(venv_python), "-u", str(path)]
            else:
                logs.append("[setup] requirements.txt নেই — অতিরিক্ত Python dependency auto-install করা হয়নি।")
        elif ext in (".js", ".mjs", ".cjs") and (workspace / "package.json").is_file():
            logs.append("[setup] package.json পাওয়া গেছে — npm install চলছে...")
            result = subprocess.run(["npm", "install", "--no-audit", "--no-fund"], cwd=str(workspace), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=600)
            install_logs.extend(result.stdout.decode("utf-8", errors="replace").splitlines()[-200:])
            if result.returncode != 0:
                return False, "npm install ব্যর্থ হয়েছে। Install Logs দেখুন।"
        proc = subprocess.Popen(cmd, cwd=str(workspace),
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, bufsize=1)
    except FileNotFoundError as exc:
        return False, f"Runtime not installed: {exc}"
    except Exception as exc:
        return False, f"Could not start process: {exc}"
    logs.append(f"[start] {chosen}")
    BOT_PROCS[key] = {"proc": proc, "logs": logs, "file": chosen, "started_at": time.time()}
    def reader():
        try:
            for line in iter(proc.stdout.readline, b""):
                logs.append(f"[{time.strftime('%H:%M:%S')}] {line.decode('utf-8', errors='replace').rstrip()}")
        except Exception as exc: logs.append(f"[reader-error] {exc}")
        finally: logs.append(f"[exit] process ended with code {proc.poll()}")
    threading.Thread(target=reader, daemon=True).start()
    return True, "Bot started"


def safe_extract_bot_zip(archive, destination):
    with zipfile.ZipFile(archive) as zf:
        members = [m for m in zf.infolist() if not m.is_dir()]
        if len(members) > 500: raise ValueError("ZIP-এ সর্বোচ্চ ৫০০টি ফাইল রাখা যাবে")
        total = sum(m.file_size for m in members)
        if total > 200 * 1024 * 1024: raise ValueError("ZIP extract size ২০০MB-এর বেশি")
        for member in members:
            name = member.filename.replace("\\", "/")
            parts = Path(name).parts
            mode = member.external_attr >> 16
            if name.startswith("/") or ".." in parts or stat.S_ISLNK(mode):
                raise ValueError("ZIP-এ নিরাপত্তাহীন path বা symlink পাওয়া গেছে")
            if not parts or any(part in ("", ".") for part in parts): continue
            # Strip one common top-level folder so entry files are easy to find.
            clean = Path(*parts[1:]) if len(parts) > 1 and all(Path(m.filename).parts[0] == parts[0] for m in members) else Path(*parts)
            if not str(clean) or str(clean) == ".": continue
            target = (destination / clean).resolve()
            if target != destination.resolve() and destination.resolve() not in target.parents:
                raise ValueError("ZIP path escapes workspace")
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(member) as src, target.open("wb") as dst: shutil.copyfileobj(src, dst)


def detect_entry_file(root, language):
    preferred = {"python": ["main.py", "bot.py", "app.py", "run.py"],
                 "javascript": ["index.js", "main.js", "bot.js", "app.js", "index.mjs"],
                 "bash": ["start.sh", "main.sh"]}.get(language, [])
    files = [p for p in root.rglob("*") if p.is_file() and len(p.relative_to(root).parts) <= 4]
    for name in preferred:
        for f in files:
            if f.name.lower() == name: return f.relative_to(root).as_posix()
    allowed = {"python": {".py"}, "javascript": {".js", ".mjs", ".cjs"}, "bash": {".sh"}}.get(language, set())
    candidates = sorted((f for f in files if f.suffix.lower() in allowed), key=lambda f: (len(f.relative_to(root).parts), f.name.lower()))
    return candidates[0].relative_to(root).as_posix() if candidates else ""

def migrate_legacy_workspace(username):
    """Move pre-multi-bot root files into one named workspace without deleting data."""
    bots = load_bots(username)
    if bots:
        return
    root = user_dir(username)
    legacy_items = [p for p in root.iterdir() if p.name != "bots"]
    if not legacy_items:
        return
    bot_id = uuid.uuid4().hex[:12]
    workspace = bot_dir(username, bot_id)
    for item in legacy_items:
        target = workspace / item.name
        if target.exists():
            continue
        shutil.move(str(item), str(target))
    language = "python"
    if not any(p.suffix.lower() == ".py" for p in workspace.rglob("*")):
        if any(p.suffix.lower() in (".js", ".mjs", ".cjs") for p in workspace.rglob("*")): language = "javascript"
        elif any(p.suffix.lower() == ".sh" for p in workspace.rglob("*")): language = "bash"
    entry = detect_entry_file(workspace, language)
    save_bots(username, [{"id": bot_id, "name": "Legacy Project", "language": language,
                         "entry_file": entry, "created_at": time.time()}])


@app.route("/bots/<bot_id>")
@require_user
def bot_panel(bot_id):
    username = current_user()
    bot = get_bot(username, bot_id)
    if not bot: abort(404)
    root = bot_dir(username, bot_id)
    files = sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file() and not any(x.startswith(".") for x in p.relative_to(root).parts))
    key = bot_process_key(username, bot_id)
    proc = BOT_PROCS.get(key)
    running = bot_is_running(username, bot_id)
    uptime = int(time.time() - proc.get("started_at", time.time())) if running and proc else 0
    return render_template("bot.html", bot=bot, files=files, running=running,
        running_file=proc.get("file") if proc else None, uptime=uptime)


@app.route("/bots/<bot_id>/upload", methods=["POST"])
@require_user
def bot_upload(bot_id):
    username = current_user()
    if not get_bot(username, bot_id): abort(404)
    root = bot_dir(username, bot_id)
    uploads = request.files.getlist("files")
    if not uploads or not any(f and f.filename for f in uploads):
        return jsonify(ok=False, msg="ফাইল নির্বাচন করুন"), 400
    try:
        for f in uploads:
            if not f or not f.filename: continue
            original = f.filename.replace("\\", "/")
            if not original.lower().endswith(".zip"):
                return jsonify(ok=False, msg="এখানে শুধু ZIP project upload করুন। আলাদা ফাইল সিলেক্ট করার প্রয়োজন নেই।"), 400
            safe_extract_bot_zip(f.stream, root)
        bots = load_bots(username)
        bot = next((b for b in bots if b.get("id") == bot_id), None)
        detected = detect_entry_file(root, bot.get("language", "python")) if bot else ""
        if detected: bot["entry_file"] = detected; save_bots(username, bots)
        return jsonify(ok=True, msg="ফাইল সফলভাবে আপলোড হয়েছে", entry_file=detected)
    except (zipfile.BadZipFile, ValueError, OSError) as exc:
        return jsonify(ok=False, msg=str(exc)), 400


@app.route("/bots/<bot_id>/entry", methods=["POST"])
@require_user
def bot_set_entry(bot_id):
    username = current_user(); bots = load_bots(username); bot = next((b for b in bots if b.get("id") == bot_id), None)
    if not bot: abort(404)
    filename = request.form.get("entry_file", "").strip()
    try: path = bot_path(username, bot_id, filename)
    except ValueError as exc: return jsonify(ok=False, msg=str(exc)), 400
    if not path.is_file() or path.suffix.lower() not in (".py", ".js", ".mjs", ".cjs", ".sh"):
        return jsonify(ok=False, msg="একটি বৈধ Python/Node/JS/Shell entry file নির্বাচন করুন"), 400
    bot["entry_file"] = filename; save_bots(username, bots)
    return jsonify(ok=True, msg="Entry file updated")


@app.route("/bots/<bot_id>/start", methods=["POST"])
@require_user
def bot_start(bot_id):
    data = request.get_json(silent=True) or {}
    ok, msg = start_bot_process(current_user(), bot_id, data.get("file"))
    return jsonify(ok=ok, msg=msg), (200 if ok else 400)


@app.route("/bots/<bot_id>/stop", methods=["POST"])
@require_user
def bot_stop(bot_id):
    if not get_bot(current_user(), bot_id): abort(404)
    stop_bot_process(current_user(), bot_id)
    return jsonify(ok=True, msg="Bot stopped")


@app.route("/bots/<bot_id>/restart", methods=["POST"])
@require_user
def bot_restart(bot_id):
    username = current_user(); key = bot_process_key(username, bot_id)
    old = BOT_PROCS.get(key); filename = old.get("file") if old else None
    ok, msg = start_bot_process(username, bot_id, filename)
    return jsonify(ok=ok, msg=msg), (200 if ok else 400)


@app.route("/bots/<bot_id>/logs")
@require_user
def bot_logs(bot_id):
    username = current_user()
    if not get_bot(username, bot_id): abort(404)
    key = bot_process_key(username, bot_id); info = BOT_PROCS.get(key)
    return jsonify(running=bot_is_running(username, bot_id),
        logs=list(info.get("logs", [])) if info else [],
        uptime=int(time.time()-info.get("started_at", time.time())) if info and bot_is_running(username, bot_id) else 0,
        file=info.get("file") if info else None,
        install=list(BOT_INSTALL_LOGS.get(key, [])))


@app.route("/bots/<bot_id>/install", methods=["POST"])
@require_user
def bot_install(bot_id):
    username = current_user(); bot = get_bot(username, bot_id)
    if not bot: abort(404)
    command = request.form.get("command", "").strip()
    try: parts = shlex.split(command)
    except ValueError: return jsonify(ok=False, msg="Command syntax ভুল"), 400
    if any(c in command for c in [";", "&", "|", "`", "$", ">", "<"]):
        return jsonify(ok=False, msg="নিরাপত্তার জন্য এই command অনুমোদিত নয়"), 400
    lang = bot.get("language")
    valid = (lang == "python" and len(parts) >= 3 and parts[0] in ("pip", "pip3", "python", "python3") and parts[1] == "install") or (lang == "javascript" and len(parts) >= 2 and parts[0] == "npm" and parts[1] in ("install", "i"))
    if not valid: return jsonify(ok=False, msg="Python: pip install package | Node.js: npm install package"), 400
    key = bot_process_key(username, bot_id); logs = BOT_INSTALL_LOGS.setdefault(key, deque(maxlen=500))
    def worker():
        try:
            install_parts = parts
            if lang == "python":
                root = bot_dir(username, bot_id)
                venv_python = root / ".venv" / "bin" / "python"
                if not venv_python.is_file():
                    logs.append("[install] Creating this bot's private Python virtual environment...")
                    created = subprocess.run([sys.executable, "-m", "venv", str(root / ".venv")],
                        cwd=str(root), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=180)
                    if created.returncode != 0:
                        logs.append(created.stdout.decode("utf-8", errors="replace"))
                        logs.append("[install-error] Could not create venv. Check that Python venv support is installed.")
                        return
                install_parts = [str(venv_python), "-m", "pip", "install", *parts[2:]]
            proc = subprocess.Popen(install_parts, cwd=str(bot_dir(username, bot_id)), stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            for line in iter(proc.stdout.readline, b""): logs.append(line.decode("utf-8", errors="replace").rstrip())
            proc.wait(); logs.append(f"[install] finished with code {proc.returncode}")
        except Exception as exc: logs.append(f"[install-error] {exc}")
    threading.Thread(target=worker, daemon=True).start()
    return jsonify(ok=True, msg="Package installation started")


@app.route("/bots/<bot_id>/terminal", methods=["POST"])
@require_user
def bot_terminal(bot_id):
    username = current_user()
    if not get_bot(username, bot_id): abort(404)
    payload = request.get_json(silent=True) or {}; raw = str(payload.get("command", "")).strip()
    try: args = shlex.split(raw)
    except ValueError as exc: return jsonify(ok=False, output=str(exc)), 400
    if not args: return jsonify(ok=False, output="Command লিখুন"), 400
    root = bot_dir(username, bot_id).resolve()
    def resolve(value):
        target = (root / value).resolve()
        if target != root and root not in target.parents: raise ValueError("এই বটের Workspace-এর বাইরে যাওয়া যাবে না")
        return target
    try:
        cmd = args[0].lower()
        if cmd == "help" and len(args) == 1: out = "Commands: pwd, ls [path], cat <file>, mkdir <dir>, touch <file>, rm <path>, help"
        elif cmd == "pwd" and len(args) == 1: out = f"/workspace/{get_bot(username, bot_id)['name']}"
        elif cmd == "ls" and len(args) <= 2:
            target = resolve(args[1] if len(args) == 2 else ".")
            if not target.exists(): raise ValueError("Path পাওয়া যায়নি")
            out = "\n".join(("DIR  " if x.is_dir() else "FILE ") + x.name for x in sorted(target.iterdir(), key=lambda x:(not x.is_dir(), x.name.lower()))) if target.is_dir() else target.name
        elif cmd == "cat" and len(args) == 2:
            target = resolve(args[1])
            if not target.is_file() or target.stat().st_size > 262144: raise ValueError("ফাইল নেই অথবা ২৫৬KB-এর বেশি")
            out = target.read_text(encoding="utf-8", errors="replace")
        elif cmd == "mkdir" and len(args) == 2: resolve(args[1]).mkdir(parents=True, exist_ok=True); out = "Directory created"
        elif cmd == "touch" and len(args) == 2: target=resolve(args[1]); target.parent.mkdir(parents=True, exist_ok=True); target.touch(exist_ok=True); out="File created"
        elif cmd == "rm" and len(args) == 2:
            target=resolve(args[1])
            if target == root: raise ValueError("Workspace মুছে ফেলা যাবে না")
            if target.is_file(): target.unlink(); out="File removed"
            elif target.is_dir(): shutil.rmtree(target); out="Directory removed"
            else: raise ValueError("Target পাওয়া যায়নি")
        else: return jsonify(ok=False, output="এই নিরাপদ terminal-এ command অনুমোদিত নয়। help লিখুন।"), 400
        return jsonify(ok=True, output=out or "(empty)")
    except (OSError, ValueError) as exc: return jsonify(ok=False, output=str(exc)), 400


@app.route("/bots/<bot_id>/edit/<path:name>")
@require_user
def bot_edit(bot_id, name):
    username=current_user()
    if not get_bot(username, bot_id): abort(404)
    try: path=bot_path(username, bot_id, name)
    except ValueError: abort(400)
    if not path.is_file() or path.stat().st_size > 1024*1024: abort(404)
    try: content=path.read_text(encoding="utf-8")
    except UnicodeDecodeError: abort(415)
    return render_template("editor.html", filename=name, content=content,
        save_url=url_for("bot_edit_save", bot_id=bot_id), back_url=url_for("bot_panel", bot_id=bot_id))


@app.route("/bots/<bot_id>/edit-save", methods=["POST"])
@require_user
def bot_edit_save(bot_id):
    username=current_user()
    if not get_bot(username, bot_id): abort(404)
    name=request.form.get("filename", ""); content=request.form.get("content", "")
    if len(content.encode("utf-8")) > 1024*1024: return jsonify(ok=False,msg="সর্বোচ্চ ১MB"),413
    try: path=bot_path(username,bot_id,name)
    except ValueError as exc: return jsonify(ok=False,msg=str(exc)),400
    if not path.is_file(): return jsonify(ok=False,msg="File not found"),404
    path.write_text(content,encoding="utf-8"); return jsonify(ok=True,msg="Saved successfully")


@app.route("/bots/<bot_id>/delete", methods=["POST"])
@require_user
def bot_delete(bot_id):
    username=current_user(); bot=get_bot(username,bot_id)
    if not bot: abort(404)
    stop_bot_process(username,bot_id)
    root=bot_dir(username,bot_id); shutil.rmtree(root,ignore_errors=True)
    save_bots(username,[b for b in load_bots(username) if b.get("id") != bot_id])
    BOT_PROCS.pop(bot_process_key(username,bot_id),None)
    return redirect(url_for("user_dashboard"))

# ---------- safe user file helpers ----------
def user_file_path(username, relative_name):
    """Resolve a user file without allowing traversal outside that user's folder."""
    root = user_dir(username).resolve()
    candidate = (root / relative_name).resolve()
    if candidate != root and root not in candidate.parents:
        abort(400, "Invalid file path")
    return candidate

# ---------- user dashboard ----------
@app.route("/dashboard")
@require_user
def user_dashboard():
    username = current_user()
    info = load_users().get(username, {})
    migrate_legacy_workspace(username)
    bots = load_bots(username)
    storage_root = user_dir(username)
    storage_bytes = sum(f.stat().st_size for f in storage_root.rglob("*") if f.is_file())
    running_count = sum(bot_is_running(username, b["id"]) for b in bots)
    return render_template("user.html", username=username, info=info, bots=bots,
        storage_bytes=storage_bytes, running_count=running_count,
        expires_at=info.get("expires_at", 0), now=time.time())

@app.route("/bot/create", methods=["POST"])
@require_user
def bot_create():
    username = current_user()
    bot_name = request.form.get("bot_name", "").strip()
    language = request.form.get("language", "python").lower()
    extensions = {"python": (".py", "# " + bot_name + "\n\n"),
                  "javascript": (".js", "// " + bot_name + "\n\n"),
                  "bash": (".sh", "#!/bin/bash\n")}
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", bot_name):
        return redirect(url_for("user_dashboard") + "?error=invalid-name")
    if language not in extensions:
        return redirect(url_for("user_dashboard") + "?error=language")
    bots = load_bots(username)
    if any(b.get("name", "").casefold() == bot_name.casefold() for b in bots):
        return redirect(url_for("user_dashboard") + "?error=duplicate")
    bot_id = uuid.uuid4().hex[:12]
    ext, starter = extensions[language]
    root = bot_dir(username, bot_id)
    root.mkdir(parents=True, exist_ok=True)
    (root / ("main" + ext)).write_text(starter, encoding="utf-8")
    bots.append({"id": bot_id, "name": bot_name, "language": language,
                 "entry_file": "main" + ext, "created_at": time.time()})
    save_bots(username, bots)
    return redirect(url_for("bot_panel", bot_id=bot_id))

@app.route("/editor/<path:name>", methods=["GET"])
@require_user
def editor(name):
    path = user_file_path(current_user(), name)
    if not path.is_file() or path.stat().st_size > 1024 * 1024:
        abort(404)
    try:
        content = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        abort(415, "This file is not a UTF-8 text file")
    return render_template("editor.html", filename=name, content=content)

@app.route("/editor/save", methods=["POST"])
@require_user
def editor_save():
    name = request.form.get("filename", "")
    content = request.form.get("content", "")
    if len(content.encode("utf-8")) > 1024 * 1024:
        return jsonify(ok=False, msg="Maximum editor size is 1MB"), 413
    path = user_file_path(current_user(), name)
    if not path.is_file():
        return jsonify(ok=False, msg="File not found"), 404
    path.write_text(content, encoding="utf-8")
    return jsonify(ok=True, msg="Saved successfully")

@app.route("/file/delete/<path:name>", methods=["POST"])
@require_user
def file_delete(name):
    u = current_user()
    p = user_file_path(u, name)
    if p.exists() and p.is_file():
        p.unlink()
    return redirect(url_for("user_dashboard"))

@app.route("/file/download/<path:name>")
@require_user
def file_download(name):
    """Download one file from the authenticated user's own project folder."""
    path = user_file_path(current_user(), name)
    if not path.is_file():
        abort(404)
    return send_from_directory(path.parent, path.name, as_attachment=True)

@app.route("/file/view/<path:name>")
@require_user
def file_view(name):
    u = current_user()
    path = user_file_path(u, name)
    if not path.is_file(): abort(404)
    return send_from_directory(path.parent, path.name, as_attachment=False)

@app.route("/server/start", methods=["POST"])
@require_user
def server_start():
    u = current_user()
    fname = request.form.get("file", "").strip()
    if not fname or Path(fname).name != fname: return jsonify({"ok": False, "msg": "Choose a file from the project root"})
    ok, msg = start_process(u, fname)
    return jsonify({"ok": ok, "msg": msg})

@app.route("/server/stop", methods=["POST"])
@require_user
def server_stop():
    u = current_user()
    stop_process(u)
    return jsonify({"ok": True})

@app.route("/server/restart", methods=["POST"])
@require_user
def server_restart():
    u = current_user()
    info = PROCS.get(u)
    fname = info["file"] if info else secure_filename(request.form.get("file", ""))
    if not fname:
        return jsonify({"ok": False, "msg": "no file"})
    stop_process(u)
    time.sleep(0.3)
    ok, msg = start_process(u, fname)
    return jsonify({"ok": ok, "msg": msg})

@app.route("/server/delete", methods=["POST"])
@require_user
def server_delete():
    u = current_user()
    stop_process(u)
    PROCS.pop(u, None)
    return jsonify({"ok": True})

@app.route("/logs")
@require_user
def logs_api():
    u = current_user()
    return jsonify({
        "running": is_running(u),
        "file": PROCS.get(u, {}).get("file"),
        "logs": get_logs(u),
        "install": list(INSTALL_LOGS.get(u, [])),
    })

@app.route("/install", methods=["POST"])
@require_user
def install():
    u = current_user()
    cmd = request.form.get("command", "").strip()
    ok, msg = run_install(u, cmd)
    return jsonify({"ok": ok, "msg": msg})



@app.route("/terminal", methods=["POST"])
@require_user
def project_terminal():
    username = current_user()
    payload = request.get_json(silent=True) or {}
    raw_command = str(payload.get("command", "")).strip()
    try:
        args = shlex.split(raw_command)
    except ValueError as exc:
        return jsonify(ok=False, output=f"Invalid command syntax: {exc}"), 400
    if not args:
        return jsonify(ok=False, output="Enter a command")
    root = user_dir(username).resolve()

    def resolve_project_path(value):
        target = (root / value).resolve()
        if target != root and root not in target.parents:
            raise ValueError("Access denied: path must stay inside your project folder")
        return target

    try:
        command = args[0].lower()
        if command == "help" and len(args) == 1:
            output = "Commands: pwd, whoami, ls [path], cat <file>, mkdir <dir>, touch <file>, rm <path>, help"
        elif command == "pwd" and len(args) == 1:
            output = f"/home/{username}"
        elif command == "whoami" and len(args) == 1:
            output = username
        elif command == "ls" and len(args) <= 2:
            target = resolve_project_path(args[1] if len(args) == 2 else ".")
            if not target.exists():
                raise ValueError("Path not found")
            if target.is_dir():
                entries = sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
                output = "\n".join(("DIR  " if item.is_dir() else "FILE ") + item.name for item in entries)
            else:
                output = target.name
        elif command == "cat" and len(args) == 2:
            target = resolve_project_path(args[1])
            if not target.is_file() or target.stat().st_size > 262144:
                raise ValueError("File not found or larger than 256 KB")
            output = target.read_text(encoding="utf-8", errors="replace")
        elif command == "mkdir" and len(args) == 2:
            resolve_project_path(args[1]).mkdir(parents=True, exist_ok=True)
            output = "Directory created"
        elif command == "touch" and len(args) == 2:
            target = resolve_project_path(args[1])
            target.parent.mkdir(parents=True, exist_ok=True)
            target.touch(exist_ok=True)
            output = "File created"
        elif command == "rm" and len(args) == 2:
            target = resolve_project_path(args[1])
            if target == root:
                raise ValueError("Cannot remove project root")
            if target.is_file():
                target.unlink()
                output = "File removed"
            elif target.is_dir():
                shutil.rmtree(target)
                output = "Directory removed"
            else:
                raise ValueError("Target not found")
        else:
            return jsonify(ok=False, output="Command not allowed. Type help to see supported commands.")
        return jsonify(ok=True, output=output or "(empty)")
    except (OSError, ValueError) as exc:
        return jsonify(ok=False, output=str(exc)), 400

@app.route("/healthz")
def health():
    return "ok"

if __name__ == "__main__":
    port = int(os.environ.get("SERVER_PORT", os.environ.get("PORT", 5000)))
    app.run(host="0.0.0.0", port=port, debug=False)
