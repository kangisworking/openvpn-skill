#!/usr/bin/env python3
"""vpn — FortiGate SSL VPN(SAML 로그인)을 맥에서 붙이고 끊김을 알리는 도구(openfortivpn 바깥 겹).
비밀번호 · OTP · 휴대폰 승인은 사람이 한다(도구는 대신 넣지 않음). 주소 · 쿠키 · 계정은 출력하지 않는다.
쓰는 법: vpn doctor | init | fingerprint | status | number | ensure | up --user-ready [--detach] | wait [초] | down | watch | drops
종료 코드: 0 성공(닿음) · 1 실패 · 2 로그인 기다리다 시간 초과 · 중단 · 3 도구 준비 안 됨(sudo 설치 필요)
          4 한도(24시간 6번 · 10분 간격)에 걸림 · 5 --user-ready 없음 · 6 이미 다른 시도가 진행 중
          7 (--detach 만) 번호가 떠서 승인 대기 중, 승인 기다림은 따로 이어 감 → vpn wait 로 끝을 본다
"""
import os, re, socket, subprocess, sys, time, json, datetime, shutil, threading
CODE = os.path.dirname(os.path.abspath(__file__))          # 이 파일이 있는 곳(스킬 폴더 안 lib/)
HERE = os.path.join(os.path.expanduser("~"), ".vpn-connect")  # 설정 · 기록 · 상태(개인 값). 700, 안의 파일은 600
os.makedirs(HERE, exist_ok=True); os.chmod(HERE, 0o700)
SKILL_ROOT = os.path.dirname(CODE)
LOG = "/var/log/vpn-tool.log"; PIDF = "/var/run/vpn-tool.pid"; URLF = "/var/run/vpn-tool.url"
ROOT = "/usr/local/libexec/vpn-root"
DROPS = os.path.join(HERE, "drops.log")
UPLOCK = os.path.join(HERE, ".up.lock")   # up 진행 중 표시(감시가 겹쳐 또 로그인 창을 열지 않게)
PUSHES = os.path.join(HERE, "pushes.log")   # 휴대폰 승인 요청을 보낸 시각(초). 600
MAX_PUSH_PER_DAY = 6; MIN_PUSH_GAP = 600
SETTLE = 15   # 로그인 화면이 끝난 뒤, 도구가 내리기 전에 터널이 붙는지 더 보는 최소 초
ASIDE_LIMIT = 100   # 승인 화면에서 기다리는 최대 초(Aside REPL 한 번 ≤120초). 번호가 뜬 뒤 남은 시간 안내의 기준
UPCHILD = os.path.join(HERE, ".up.child")   # --detach 로 띄운 자식의 pid(시작 직후 UPLOCK 이 생기기 전 틈을 메움)
UPOUT = os.path.join(HERE, ".up.out")   # --detach 로 띄운 up 의 출력(600)
PAUSE = os.path.join(HERE, "paused")   # vpn down 을 손으로 했으면 감시가 다시 붙이지 않음(FortiClient 로 돌아갈 때 등)

def conf():
    c = {}
    p = os.path.join(HERE, "conf.env")
    if not os.path.exists(p): return c
    for l in open(p):
        l = l.strip()
        if l and not l.startswith("#") and "=" in l: k, v = l.split("=", 1); c[k.strip()] = v.strip()
    return c

def need_conf():
    """필수 설정이 비었으면 알려 줄 글, 다 있으면 None."""
    c = conf(); miss = [k for k in ("SERVER", "PORT", "GIT_HOST", "GIT_PORT", "DIGEST") if not c.get(k)]
    if miss: return "설정이 비었습니다(%s). `vpn init` 으로 틀을 만들고 ~/.vpn-connect/conf.env 를 채우세요" % ", ".join(miss)
    return None

def reach(timeout=3):
    c = conf()
    try:
        s = socket.create_connection((c["GIT_HOST"], int(c["GIT_PORT"])), timeout); s.close(); return True
    except (OSError, KeyError, ValueError): return False

def reach_real(timeout=3):
    """실제로 닿는가. 이 도구의 openfortivpn 이 돌고 있는데 아직 ppp 연결이 안 됐으면(로그인 기다리는 중) 다른 길로 닿아도 「닿음」으로 치지 않는다."""
    if not reach(timeout): return False
    if pid_alive() and not ppp_up(): return False
    return True

def pid_alive():
    try:
        p = int(open(PIDF).read().strip())
        cmd = subprocess.run(["ps", "-p", str(p), "-o", "command="], capture_output=True, text=True).stdout.split()
        return bool(cmd) and cmd[0] == "/usr/local/libexec/vpn-tool/openfortivpn"
    except Exception: return False

def ppp_up():
    return bool(re.search(r"\bppp\d", subprocess.run(["ifconfig", "-l"], capture_output=True, text=True).stdout))

def ready():
    return os.path.exists(ROOT) and subprocess.run(["sudo", "-n", "-l", ROOT, "up"], capture_output=True).returncode == 0

def now(): return datetime.datetime.now().strftime("%m-%d %H:%M:%S")

def log_tail(n=40):
    try: return open(LOG, errors="replace").read().splitlines()[-n:]
    except Exception: return []

def login_url():
    try: return open(URLF).read().strip() or None
    except Exception: return None

def gateway_digest_ok():
    """지금 이 순간 게이트웨이 서버 인증서의 지문이 저장된 것과 같은가(그때마다 직접 받아서 대조)."""
    try:
        import ssl, hashlib
        c = conf(); ctx = ssl.create_default_context(); ctx.check_hostname = False; ctx.verify_mode = ssl.CERT_NONE
        with socket.create_connection((c["SERVER"], int(c["PORT"])), 5) as s0, ctx.wrap_socket(s0) as ss:
            return hashlib.sha256(ss.getpeercert(True)).hexdigest() == c.get("DIGEST")
    except Exception: return False

def hinted_url(u):
    """게이트웨이 시작 주소의 리디렉션 목적지(Entra)에 login_hint(계정 이름, 비밀 아님)를 덧붙인다. 실패하면 None → 시작 주소 그대로 연다."""
    c = conf(); hint = c.get("LOGIN_HINT")
    if not hint: return None
    try:
        import ssl, hashlib, urllib.request, urllib.parse
        ctx = ssl.create_default_context(); ctx.check_hostname = False; ctx.verify_mode = ssl.CERT_NONE
        host = urllib.parse.urlparse(u).hostname; port = urllib.parse.urlparse(u).port or 443
        # 서버 인증서 지문이 저장한 것과 같을 때만 따라간다
        with socket.create_connection((host, port), 5) as s0, ctx.wrap_socket(s0) as ss:
            if hashlib.sha256(ss.getpeercert(True)).hexdigest() != c.get("DIGEST"): return None
        body = urllib.request.urlopen(urllib.request.Request(u), context=ctx, timeout=10).read().decode(errors="replace")
        m = re.search(r"window\.location='(https://login\.microsoftonline\.com/[^']+)'", body)
        if not m: return None
        return m.group(1) + "&login_hint=" + urllib.parse.quote(hint)
    except Exception: return None

def open_login(u):
    target = hinted_url(u) or u
    b = conf().get("BROWSER")
    subprocess.run(["open"] + (["-a", b] if b else []) + [target])


JS_TMPL = os.path.join(CODE, "aside_step.js.tmpl")
def _js(v): return json.dumps(v if v is not None else "")
def aside_login(url, on_event, limit=100, dry=False):
    """Aside 에서 Microsoft 로그인을 한 번(REPL 한 번 ≤120초) 진행한다. 단계 이름만 on_event(kind, value)로 실시간 전달. 마지막 단계를 돌려줌."""
    import http.server, threading, secrets, urllib.parse
    c = conf(); token = secrets.token_hex(8); box = {"last": "aside-error"}
    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            parts = self.path.strip("/").split("/", 2)
            if len(parts) == 3 and parts[0] == token:
                k, v = parts[1], urllib.parse.unquote(parts[2])
                if k == "verify":
                    ok = gateway_digest_ok(); record_drop("게이트웨이 인증서 지문 대조: " + ("같음" if ok else "다름"))
                    self.send_response(200); self.end_headers(); self.wfile.write(b"ok" if ok else b"diff"); return
                if k == "STAGE": box["last"] = v
                try: on_event(k, v)
                except Exception: pass
            self.send_response(200); self.end_headers()
        def log_message(self, *a): pass
    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    js = open(JS_TMPL).read().replace("__URL__", _js(url)).replace("__HINT__", _js(c.get("LOGIN_HINT"))) \
        .replace("__LIMIT__", str(limit)).replace("__GATEWAY__", _js("%s:%s" % (c["SERVER"], c["PORT"]))).replace("__TRUSTCERT__", "true" if c.get("TRUST_GATEWAY_CERT") == "1" else "false").replace("__DRY__", "true" if dry else "false").replace("__PORT__", str(srv.server_address[1])).replace("__TOKEN__", _js(token))
    p = os.path.join(HERE, ".aside_step.js")
    with open(p, "w") as f: f.write(js)
    os.chmod(p, 0o600)
    try:
        subprocess.run(["aside", "repl", "--file", p], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=125)
    except Exception: pass
    finally:
        srv.shutdown()
        try: os.remove(p)
        except OSError: pass
    return box["last"]

STATE = os.path.join(HERE, ".login_state")   # 로그인 중 사용자가 볼 것(번호 등). 600, 연결 뒤 지움
def set_state(txt):
    if txt is None:
        try: os.remove(STATE)
        except OSError: pass
    else:
        with open(STATE, "w") as f: f.write(txt)
        os.chmod(STATE, 0o600)
def get_state():
    try: return open(STATE).read().strip() or None
    except OSError: return None

def number():
    """지금 승인 화면에 떠 있는 번호(비밀 아님). 없으면 None."""
    m = re.search(r"번호 (\d+)", get_state() or "")
    return m.group(1) if m else None

def stop_tool():
    """승인 시간 초과 · 인증서 불일치처럼 이 시도를 포기할 때 openfortivpn 을 내린다(PAUSE 는 만들지 않음: 감시가 끊김 알림은 계속 낸다)."""
    if os.path.exists(ROOT): subprocess.run(["sudo", "-n", ROOT, "down"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

def push_times():
    try: return [float(x) for x in open(PUSHES).read().split()]
    except OSError: return []
def hhmm(t): return time.strftime("%H:%M", time.localtime(t))
def push_allowed():
    ts = push_times(); n = time.time()
    day = [t for t in ts if n - t < 86400]
    if len(day) >= MAX_PUSH_PER_DAY: return False, "승인 요청 한도: %s 부터 다시 가능(최근 24시간에 %d번 나가 한도 %d번에 닿음). 급하면 사용자가 직접 지금 쓰는 VPN 프로그램으로 붙이세요" % (hhmm(min(day) + 86400), len(day), MAX_PUSH_PER_DAY)
    if ts and n - max(ts) < MIN_PUSH_GAP: return False, "승인 요청 한도: %s 부터 다시 가능(마지막 승인 요청 %s, 최소 간격 %d분)" % (hhmm(max(ts) + MIN_PUSH_GAP), hhmm(max(ts)), MIN_PUSH_GAP // 60)
    return True, ""
def push_record():
    with open(PUSHES, "a") as f: f.write("%d\n" % time.time())
    os.chmod(PUSHES, 0o600)

def notify(msg, title="VPN", sound="Glass"):
    subprocess.run(["osascript", "-e", f'display notification "{msg}" with title "{title}" sound name "{sound}"'], capture_output=True)
    subprocess.run(["afplay", f"/System/Library/Sounds/{sound}.aiff"], capture_output=True)

def record_drop(why):
    with open(DROPS, "a") as f: f.write(f"{now()} {why}\n")
    os.chmod(DROPS, 0o600)

def status():
    r = reach_real(); mine = pid_alive()
    if r and mine: kind = "도구가 붙인 VPN"
    elif r: kind = "다른 VPN 으로 닿음(FortiClient 등) — 도구는 건드리지 않음"
    elif mine: kind = "도구가 붙이는 중(로그인 기다림이거나 연결 중)"
    else: kind = "안 붙어 있음"
    return {"reachable": r, "tool_running": mine, "ppp_if": ppp_up(), "summary": kind, "tool_ready": ready(), "login_hint_for_user": get_state()}

def settle(secs):
    """내리기 전에 더 본다. 휴대폰 승인이 끝나 터널이 붙는 중이거나, 로그인 화면 스크립트만 먼저 끝났을 수 있다(붙은 터널을 도구가 스스로 내린 일이 있었다). 승인 요청은 보내지 않는다."""
    end = time.time() + secs
    while True:
        if reach_real(): return True
        if time.time() >= end or not pid_alive(): return False
        time.sleep(1)

def up(wait=120, open_browser=True, user_ready=False, announce=False):
    """announce=True(명령줄)면 번호가 뜨는 즉시 표준 출력 첫 줄에 「승인 번호 NN」을 찍는다. MCP 는 표준 출력이 통신선이라 False."""
    if os.path.exists(PAUSE): os.remove(PAUSE)
    try:
        lp = int(open(UPLOCK).read().strip()); os.kill(lp, 0)
        if lp != os.getpid(): return 6, "다른 연결 시도가 진행 중입니다(승인 요청을 겹쳐 보내지 않으려고 새로 시작하지 않음)"
    except (OSError, ValueError): pass
    if not ready(): return 3, "도구 준비 안 됨: 사용자가 한 번 `sudo bash %s` 를 직접 쳐야 합니다(AI 가 대신 치지 않음)" % os.path.join(SKILL_ROOT, "root", "install-root.sh")
    if reach_real(): return 0, "이미 닿음(그대로 둠)"
    if not user_ready: return 5, "시작하지 않았습니다(승인 요청 안 나감, 번호도 안 뜸). 사용자가 휴대폰을 들고 준비됐다고 한 뒤 --user-ready 를 붙여 다시 부르세요"
    ok_, why = push_allowed()
    if not ok_ and not pid_alive(): return 4, why
    tcall = time.time(); astart = [None]
    def since(): return int(time.time() - tcall)
    record_drop("up 부름: 시작")
    if not pid_alive():
        # 파이프로 받지 않는다: 뒤에 남는 로그 거름 프로세스가 파이프를 쥐고 있어 끝나지 않는다
        r = subprocess.run(["sudo", "-n", ROOT, "up"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if r.returncode: return 1, "시작 실패(sudo 종료 코드 %d)" % r.returncode
    opened = False; t0 = time.time(); halted = False; seen = [None]
    use_aside = bool(shutil.which("aside")) and conf().get("USE_ASIDE", "1") != "0"
    done = threading.Event(); renot = [False]; tried = False
    def msg_for(v):
        left = max(0, int(ASIDE_LIMIT - (time.time() - astart[0]))) if astart[0] else ASIDE_LIMIT
        return "휴대폰 Authenticator 에 번호 %s 를 넣어 주세요(약 %d초 안에)" % (v, left)
    def renotify(v):
        # 번호가 뜬 동안 20초마다 맥 알림을 다시 띄운다(채팅을 안 보고 있어도 보이게, 남은 시간 포함). 휴대폰 승인 요청은 다시 보내지 않는다.
        while not done.wait(20):
            if number() != v: return
            t = msg_for(v); set_state(t)
            notify(t, title="VPN 번호 %s" % v, sound="Sosumi")
    open(UPLOCK, "w").write(str(os.getpid()))
    def ev(kind, v):
        if kind == "CERT": record_drop("게이트웨이 인증서 경고를 넘김(지문 일치 확인 뒤)"); return
        if kind == "IDS": record_drop("로그인 화면 요소 id: " + v[:300]); return
        if kind == "NUM":
            if number() == v: return
            t = msg_for(v); set_state(t)
            if announce: print("승인 번호 %s (약 %d초 안에 휴대폰에 넣기)" % (v, ASIDE_LIMIT - int(time.time() - astart[0] if astart[0] else 0)), flush=True)
            notify(t, title="VPN 번호 %s" % v, sound="Sosumi"); record_drop("로그인 단계: 번호 맞추기 알림 보냄(up 부름 +%d초)" % since())
            if not renot[0]: renot[0] = True; threading.Thread(target=renotify, args=(v,), daemon=True).start()
            return
        if v == seen[0]: return
        seen[0] = v; record_drop("로그인 단계: " + v)
        if v == "send-notification": push_record()
        if v == "waiting-phone": notify("휴대폰으로 승인 요청을 보냈습니다. 승인해 주세요")
        elif v == "password": notify("비밀번호를 넣어 주세요(Aside 로그인 탭)")
    try:
        while time.time() - t0 < wait:
            if reach_real(): record_drop("닿음(up 부름 +%d초)" % since()); return 0, "닿음"
            if not pid_alive():
                return 1, "openfortivpn 이 끝났습니다: " + " / ".join(re.sub(r"\d+\.\d+\.\d+\.\d+", "<주소>", l) for l in log_tail(3))
            u = login_url()
            if u and open_browser and not halted and not use_aside:
                if not opened:
                    open_login(u); push_record(); opened = True; seen[0] = "수동 로그인(기본 브라우저)"
                    record_drop("로그인 단계: 기본 브라우저로 로그인 창을 엶(사람이 직접 진행)")
                    notify("로그인 창을 브라우저로 열었습니다. 로그인 · 번호 입력 · 휴대폰 승인을 직접 해 주세요")
                time.sleep(3); continue
            if u and open_browser and not halted and not tried:
                if not opened:
                    notify("로그인 창이 떴습니다. Aside 에서 진행합니다. 휴대폰 승인만 해 주세요"); opened = True
                astart[0] = time.time(); tried = True   # 로그인 화면은 한 번만 연다(다시 열면 승인 요청이 또 나갈 수 있음)
                stage = aside_login(hinted_url(u) or u, ev, limit=ASIDE_LIMIT)
                if stage in ("send-notification", "waiting-phone", "number"):
                    if settle(max(SETTLE, astart[0] + ASIDE_LIMIT - time.time())):
                        record_drop("닿음(로그인 화면은 %s 에서 끝났지만 터널이 붙음, up 부름 +%d초)" % (stage, since())); return 0, "닿음"
                    record_drop("도구가 내림: 승인 확인 못 함(마지막 단계 %s, up 부름 +%d초)" % (stage, since()))
                    notify("휴대폰 승인이 시간 안에 끝나지 않았습니다. 다시 하려면 vpn up"); halted = True; seen[0] = "승인 시간 초과(" + stage + ")"
                    stop_tool()
                    return 2, "휴대폰 승인을 기다리다 시간 초과(승인 요청은 한 번만 보냄, 다시 하려면 vpn up)"
                if stage == "password": halted = True   # 사용자가 남은 탭에서 이어 넣는다(알림은 이미 보냄)
                if stage == "cert-mismatch":
                    record_drop("도구가 내림: 게이트웨이 인증서 불일치")
                    notify("게이트웨이 인증서가 저장된 것과 다릅니다. 연결을 중단했습니다(재요청 없음)"); stop_tool(); return 2, "인증서가 저장된 것과 다릅니다(연결 중단, 재요청 없음, 탭을 남겨 둠)"
                if stage in ("unknown", "error", "aside-error", "email-empty", "cert-warning"):
                    notify("로그인 화면이 예상과 달라 멈췄습니다(%s). Aside 에서 직접 이어 주세요" % stage); halted = True
                continue
            time.sleep(3)
        if not halted:
            if settle(SETTLE): record_drop("닿음(기다림 끝에 터널이 붙음, up 부름 +%d초)" % since()); return 0, "닿음"
            record_drop("도구가 내림: 시간 초과(마지막 단계 %s, up 부름 +%d초)" % (seen[0], since()))
            stop_tool()
        return 2, ("로그인 단계 %s 에서 시간 초과(사용자 확인 필요)" % seen[0] if opened else "시간 초과: 연결되지 않음")
    finally:
        done.set()
        set_state(None)
        try: os.remove(UPLOCK)
        except OSError: pass

def last_line(path):
    try: ls = [l.strip() for l in open(path, errors="replace") if l.strip()]
    except OSError: return ""
    return ls[-1] if ls else ""

def up_running():
    for f in (UPLOCK, UPCHILD):
        try:
            if f == UPCHILD and time.time() - os.path.getmtime(f) > 600: continue   # 오래된 pid 는 다른 프로세스가 물려받았을 수 있다
            os.kill(int(open(f).read().strip()), 0); return True
        except (OSError, ValueError): pass
    return False

def up_detached(wait=120, user_ready=False, lead=45):
    """승인 대기 끝까지 붙잡히지 않는다. 번호가 뜨면(7) 바로, 번호 전에 끝나는 것(0 · 1 · 3 · 4 · 5 · 6)은 그 코드로 돌려준다. 승인 기다림은 따로 떨어진 프로세스가 이어 가고, 끝은 wait_for 로 본다."""
    args = [sys.executable, os.path.join(CODE, "vpn.py"), "up", str(wait)] + (["--user-ready"] if user_ready else [])
    fd = os.open(UPOUT, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    p = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=fd, stderr=fd, start_new_session=True); os.close(fd)
    threading.Thread(target=p.wait, daemon=True).start()   # 끝난 자식이 좀비로 남아 「아직 도는 중」으로 보이지 않게 거둔다
    with open(UPCHILD, "w") as f: f.write(str(p.pid))
    os.chmod(UPCHILD, 0o600)
    t0 = time.time()
    while time.time() - t0 < lead:
        rc = p.poll()
        if rc is not None: return rc, last_line(UPOUT)
        n = number()
        if n: return 7, "승인 번호 %s. %s 끝은 vpn wait 로 봅니다" % (n, get_state() or "휴대폰에 넣어 주세요")
        time.sleep(1)
    return 7, "아직 번호가 안 떴습니다(시작 중). vpn number 로 확인하고 vpn wait 로 끝을 봅니다"

def wait_for(secs=120):
    """떨어져 도는 up 이 끝나기(또는 닿기)를 기다린다. 새 승인 요청은 보내지 않는다."""
    t0 = time.time()
    while time.time() - t0 < secs:
        if reach_real(): return 0, "닿음"
        if not up_running() and not pid_alive():
            recent = os.path.exists(UPOUT) and time.time() - os.path.getmtime(UPOUT) < 900
            txt = last_line(UPOUT) if recent else "진행 중인 연결 시도가 없습니다(시작하려면 vpn up --user-ready)"
            return (2 if "시간 초과" in txt else 1), txt
        time.sleep(2)
    return 2, "아직 닿지 않았습니다(승인 기다리는 중). 번호: %s" % (number() or "없음")

def down():
    if not os.path.exists(ROOT): return 3, "도구 준비 안 됨"
    open(PAUSE, "w").close()
    r = subprocess.run(["sudo", "-n", ROOT, "down"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return r.returncode, "내림" if r.returncode == 0 else "내리기 실패(종료 코드 %d)" % r.returncode

def ensure(wait=120):
    """세션용: 닿는지 확인만 한다. 안 닿으면 로그인(휴대폰 승인 요청)을 시작하지 않고 code 2 로 끝낸다."""
    if reach_real(): return 0, "닿음(아무것도 안 함)"
    return 2, "VPN 이 안 붙어 있습니다. 연결에는 사용자 휴대폰 승인이 필요하니 사용자에게 「VPN 끊김」 한 줄로 알리고, 사내망이 필요 없는 일을 계속하세요(AI 가 직접 로그인을 시작하지 않음)"

def watch(interval=60):
    """끊김 감시: 1분마다 git 호스트로 작은 연결(통신 없음 끊김 방지 신호 겸 확인). 끊기면 기록 · 다시 붙임 · 알림."""
    was = reach_real(); last_try = 0
    while True:
        time.sleep(interval)
        r = reach_real()
        if was and not r:
            tail = " / ".join(re.sub(r"\d+\.\d+\.\d+\.\d+", "<주소>", l) for l in log_tail(3))
            record_drop(f"끊김. 도구 프로세스={'있음' if pid_alive() else '없음'} 로그 끝: {tail}")
            notify("VPN 이 끊겼습니다. 다시 붙입니다")
        if not r and not os.path.exists(PAUSE) and not (os.path.exists(UPLOCK) and time.time() - os.path.getmtime(UPLOCK) < 900) and time.time() - last_try > 1800:
            # 다시 붙이려면 휴대폰 승인이 필요하다. 승인 요청을 되풀이 보내면 계정이 잠길 수 있어 자동으로 보내지 않고 알리기만 한다.
            last_try = time.time()
            notify("VPN 이 끊겨 있습니다. 다시 붙이려면 vpn up (휴대폰 승인 필요)")
            record_drop("끊김 상태 알림(자동 재연결 안 함: 승인 요청 방지)")
        was = r

def init():
    """설정 틀을 ~/.vpn-connect/conf.env 로 만든다(이미 있으면 그대로 둠)."""
    p = os.path.join(HERE, "conf.env")
    if os.path.exists(p): return 0, "이미 있음(그대로 둠): " + p
    shutil.copyfile(os.path.join(SKILL_ROOT, "conf.env.example"), p); os.chmod(p, 0o600)
    return 0, "설정 틀을 만들었습니다: %s (600). 칸을 채운 뒤 `vpn fingerprint` 로 지문을 받아 DIGEST 에 넣으세요" % p

def fingerprint():
    """게이트웨이가 지금 내미는 인증서의 sha256 지문. 이 값이 맞는지는 사람이 회사 안내 · FortiClient 의 인증서 정보와 대조한다."""
    c = conf()
    if not c.get("SERVER"): return 1, "먼저 conf.env 의 SERVER · PORT 를 채우세요"
    import ssl, hashlib
    try:
        ctx = ssl.create_default_context(); ctx.check_hostname = False; ctx.verify_mode = ssl.CERT_NONE
        with socket.create_connection((c["SERVER"], int(c.get("PORT", "443"))), 8) as s0, ctx.wrap_socket(s0) as ss:
            return 0, hashlib.sha256(ss.getpeercert(True)).hexdigest()
    except Exception as e: return 1, "게이트웨이에 닿지 못했습니다(%s). 회사 망 밖이어도 로그인 주소는 열려 있어야 합니다" % type(e).__name__

def doctor():
    """처음 쓰는 사람용 점검. 못 쓰는 조건은 「지원하지 않음」으로 밝힌다. 종료 코드 0 이면 up 해도 됨."""
    ok = True; out = []
    def line(good, what, hint=""):
        nonlocal ok
        out.append(("[ok] " if good else "[필요] ") + what + ("" if good else " → " + hint)); ok = ok and good
    import platform
    line(sys.platform == "darwin", "맥(macOS) 입니다" if sys.platform == "darwin" else "맥이 아닙니다: 지원하지 않음(Linux · Windows 는 이 도구가 쓰지 않는 방식)", "맥에서 쓰세요")
    line(os.path.exists("/usr/sbin/pppd"), "pppd 있음(macOS 기본)", "맥 기본 구성이 아닙니다: 지원하지 않음")
    c = conf(); n = need_conf()
    line(n is None, "설정(conf.env) 채움", n or "")
    line(bool(re.fullmatch(r"[0-9a-f]{64}", c.get("DIGEST", ""))), "게이트웨이 인증서 지문(DIGEST) 형식", "`vpn fingerprint` 로 받은 64자리 값을 넣으세요")
    line(os.path.exists(ROOT) and os.path.exists("/usr/local/libexec/vpn-tool/openfortivpn"), "root 쪽 설치됨", "build-openfortivpn.sh 로 사본을 만든 뒤 사용자가 `sudo bash %s` 를 직접 치세요" % os.path.join(SKILL_ROOT, "root", "install-root.sh"))
    line(ready(), "sudo 로 vpn-root up 을 비밀번호 없이 칠 수 있음", "위 설치를 하세요")
    a = bool(shutil.which("aside")) and c.get("USE_ASIDE", "1") != "0"
    out.append("[안내] 로그인 창: " + ("Aside 로 자동 진행(계정 선택 · 알림 보내기 · 번호 표시 · 인증서 경고)" if a else "기본 브라우저로 열어 사람이 직접 진행(Aside 없음). 번호는 로그인 화면에서 직접 보세요"))
    out.append("[안내] 이 도구가 하는 일은 FortiGate SSL VPN 의 SAML 로그인뿐입니다. 비밀번호 방식 · 다른 VPN(Cisco · GlobalProtect 등)은 지원하지 않음")
    out.append("[안내] 닿음 확인용 주소: " + ("설정됨" if c.get("GIT_HOST") else "없음") + ", 현재 " + ("닿음" if reach_real() else "안 닿음"))
    return (0 if ok else 3), "\n".join(out)

SNAP = os.path.join(HERE, "snapshots")
def snapshot(name):
    def sh(*a): return subprocess.run(a, capture_output=True, text=True).stdout
    dns = sh("scutil", "--dns")
    out = "## netstat -rn\n" + sh("netstat", "-rn") + "\n## dns(resolver 요약)\n" + "\n".join(
        l.strip() for l in dns.splitlines() if re.match(r"\s*(resolver #|nameserver|domain|search domain|if_index)", l)) \
        + "\n## ifconfig -l\n" + sh("ifconfig", "-l")
    p = os.path.join(SNAP, name + ".txt"); open(p, "w").write(out); os.chmod(p, 0o600); return p

def diff(a, b):
    r = subprocess.run(["diff", "-u", os.path.join(SNAP, a + ".txt"), os.path.join(SNAP, b + ".txt")], capture_output=True, text=True)
    return r.stdout or "차이 없음"

if __name__ == "__main__":
    a = sys.argv[1:] or ["status"]; cmd = a[0]
    if cmd == "status": st = status(); print(json.dumps(st, ensure_ascii=False)); sys.exit(0 if st["reachable"] else 1)
    if cmd in ("up", "ensure"):
        nums = [x for x in a[1:] if x.isdigit()]; w = int(nums[0]) if nums else 120
        if cmd == "up" and "--detach" in a: c, m = up_detached(w, user_ready="--user-ready" in a)
        else: c, m = up(w, user_ready="--user-ready" in a, announce=True) if cmd == "up" else ensure(w)
        print(m); sys.exit(c)
    if cmd == "wait":
        nums = [x for x in a[1:] if x.isdigit()]; c, m = wait_for(int(nums[0]) if nums else 120); print(m); sys.exit(c)
    if cmd == "number": n = number(); print(n if n else "아직 없음"); sys.exit(0 if n else 1)
    if cmd == "down": c, m = down(); print(m); sys.exit(c)
    if cmd == "init": c, m = init(); print(m); sys.exit(c)
    if cmd == "fingerprint": c, m = fingerprint(); print(m); sys.exit(c)
    if cmd == "doctor": c, m = doctor(); print(m); sys.exit(c)
    if cmd == "watch": watch()
    if cmd == "drops": print(open(DROPS).read() if os.path.exists(DROPS) else "끊김 기록 없음")
    if cmd == "snapshot": print(snapshot(a[1]))
    if cmd == "diff": print(diff(a[1], a[2]))
