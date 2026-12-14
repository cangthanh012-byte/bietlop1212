import os
import json
import time
import uuid
import secrets
import threading
from datetime import datetime
from flask import Flask, request, jsonify, render_template_string, session, redirect, url_for

app = Flask(__name__)
app.secret_key = secrets.token_hex(32)

DB_FILE = "keys_db.json"
DB_LOCK = threading.Lock()

ADMIN_USER = "cang2008"
ADMIN_PASS = "Tcang2008@"

DURATION_MAP = {
    "24h": 24 * 3600,
    "7d": 7 * 86400,
    "30d": 30 * 86400,
    "perm": None,
}

DEFAULT_REMOTE_CFG = {
    "master_enable": True,
    "aim_key_custom_vk": 6,
    "aim_key_custom_name": "Chuột Phụ 2",
    "aim_key_mode": "Tùy chỉnh",
    "aim_position": "Đầu",
    "pov_radius": 85.0,
    "pov_detect_mult": 1.65,
    "pov_detect_y_scale": 1.25,
    "sticky_out_pov_px": 160.0,
    "eye_crop_ratio": 0.65,
    "yolo_conf": 0.05,
    "yolo_iou": 0.35,
    "aim_speed": 5.0,
    "smooth": 0.06,
    "deadzone": 0.35,
    "lock_zone": 1.5,
    "velocity_predict": 1.05,
    "y_gain_scale": 1.05,
    "y_smooth_factor": 0.55,
    "aim_only_when_firing": True,
    "fast_aim_when_firing": True,
    "y_axis_lock_enable": True,
    "stable_y_enable": True,
    "anti_jitter_enable": True,
    "hard_sticky_enable": True,
    "osks_enable": True,
    "noricoi_enable": False,
}

def load_db():
    with DB_LOCK:
        if not os.path.exists(DB_FILE):
            return {"keys": {}, "remotes": {}}
        try:
            with open(DB_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if "keys" not in data:
                    data["keys"] = {}
                if "remotes" not in data:
                    data["remotes"] = {}
                return data
        except Exception:
            return {"keys": {}, "remotes": {}}

def save_db(data):
    with DB_LOCK:
        with open(DB_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=4, ensure_ascii=False)

def generate_key_code(prefix="QUASAR"):
    raw = secrets.token_hex(4).upper()
    return f"{prefix}-{raw[:4]}-{raw[4:]}"

LOGIN_HTML = """<!DOCTYPE html>
<html lang="vi">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Admin Login - QUASAR Key System</title>
<style>
body{background:#0e1116;color:#e6edf3;font-family:Consolas,monospace;display:flex;align-items:center;justify-content:center;height:100vh;margin:0}
.box{background:#161b22;border:1px solid #30363d;padding:28px;border-radius:8px;width:320px}
h2{margin:0 0 18px;color:#00ffcc;font-size:18px;text-align:center}
input{width:100%;box-sizing:border-box;padding:10px;margin:8px 0;background:#0d1117;border:1px solid #30363d;color:#fff;border-radius:4px;font-family:inherit}
button{width:100%;padding:10px;margin-top:12px;background:#00aa66;border:none;color:#fff;font-weight:bold;border-radius:4px;cursor:pointer;font-family:inherit}
button:hover{background:#00cc7a}
.err{color:#ff6b6b;font-size:12px;margin-top:8px;text-align:center}
</style>
</head>
<body>
<div class="box">
  <h2>QUASAR ADMIN</h2>
  <form method="POST">
    <input type="text" name="username" placeholder="Tài khoản" required autofocus>
    <input type="password" name="password" placeholder="Mật khẩu" required>
    <button type="submit">Đăng nhập</button>
  </form>
  {% if error %}<div class="err">{{ error }}</div>{% endif %}
</div>
</body>
</html>
"""

ADMIN_HTML = """<!DOCTYPE html>
<html lang="vi">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>QUASAR Key Admin Panel</title>
<style>
body{background:#0e1116;color:#e6edf3;font-family:Consolas,monospace;margin:0;padding:20px}
.wrap{max-width:1200px;margin:auto}
.top{display:flex;justify-content:space-between;align-items:center;border-bottom:1px solid #30363d;padding-bottom:12px;margin-bottom:20px}
h1{margin:0;color:#00ffcc;font-size:20px}
.card{background:#161b22;border:1px solid #30363d;border-radius:8px;padding:16px;margin-bottom:20px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:10px}
select,input,button{padding:8px 10px;background:#0d1117;color:#e6edf3;border:1px solid #30363d;border-radius:4px;font-family:inherit;font-size:12px}
button{cursor:pointer;font-weight:bold}
.btn-green{background:#00995c;border-color:#00995c;color:#fff}
.btn-blue{background:#2563eb;border-color:#2563eb;color:#fff}
.btn-red{background:#c53030;border-color:#c53030;color:#fff}
.btn-warn{background:#b7791f;border-color:#b7791f;color:#fff}
table{width:100%;border-collapse:collapse;font-size:12px}
th,td{border-bottom:1px solid #21262d;padding:8px 6px;text-align:left}
th{color:#00ffcc}
.badge{padding:2px 6px;border-radius:4px;font-size:11px;font-weight:bold}
.b-ok{background:#123524;color:#3fb950}
.b-lock{background:#3d1619;color:#f85149}
.b-exp{background:#3a2b0d;color:#d29922}
.acts{display:flex;gap:4px;flex-wrap:wrap}
.acts button,.acts select{padding:4px 6px;font-size:11px}
</style>
</head>
<body>
<div class="wrap">
  <div class="top">
    <h1>QUASAR KEY MANAGER</h1>
    <div>
      <span>Admin: <b>{{ admin_user }}</b></span>
      <a href="{{ url_for('logout') }}" style="margin-left:12px;color:#ff6b6b;text-decoration:none">[Đăng xuất]</a>
    </div>
  </div>

  <div class="card">
    <h3 style="margin-top:0;color:#00ffcc">Tạo Key Mới</h3>
    <div class="grid">
      <select id="dur">
        <option value="24h">24 Giờ</option>
        <option value="7d">7 Ngày</option>
        <option value="30d">1 Tháng</option>
        <option value="perm">Vĩnh viễn</option>
      </select>
      <select id="mode">
        <option value="single_hwid">Khóa cứng 1 HWID (1 thiết bị)</option>
        <option value="multi_single_online">Đa thiết bị (1 online - kick máy cũ)</option>
      </select>
      <input id="note" type="text" placeholder="Ghi chú (tên khách / mã đơn)...">
      <input id="count" type="number" min="1" max="50" value="1">
      <button class="btn-green" onclick="createKeys()">+ Tạo Key</button>
    </div>
  </div>

  <div class="card">
    <h3 style="margin-top:0;color:#00ffcc">Danh Sách Key</h3>
    <div style="overflow-x:auto">
      <table>
        <thead>
          <tr>
            <th>Key</th>
            <th>Gói</th>
            <th>Chế độ</th>
            <th>Trạng thái</th>
            <th>Hết hạn</th>
            <th>HWID / Session</th>
            <th>Ghi chú</th>
            <th>Thao tác</th>
          </tr>
        </thead>
        <tbody id="tbody"></tbody>
      </table>
    </div>
  </div>
</div>

<script>
const DUR_TEXT = {"24h":"24 Giờ","7d":"7 Ngày","30d":"1 Tháng","perm":"Vĩnh viễn"};
const MODE_TEXT = {"single_hwid":"1 HWID","multi_single_online":"Đa máy (1 online)"};

function fmtDate(ts){
  if(!ts)return "Vĩnh viễn";
  const d=new Date(ts*1000);
  return d.toLocaleString("vi-VN");
}

async function loadKeys(){
  const r = await fetch("/api/admin/keys");
  if(!r.ok)return;
  const data = await r.json();
  const now = Date.now()/1000;
  const tb = document.getElementById("tbody");
  tb.innerHTML = "";
  Object.values(data.keys || {}).sort((a,b)=>b.created_at - a.created_at).forEach(k=>{
    const expired = (k.expires_at !== null && now >= k.expires_at);
    let stBadge = '<span class="badge b-ok">Hoạt động</span>';
    if(k.locked) stBadge = '<span class="badge b-lock">Đã khóa</span>';
    else if(expired) stBadge = '<span class="badge b-exp">Hết hạn</span>';

    const tr = document.createElement("tr");
    tr.innerHTML = `
      <td><b>${k.key}</b></td>
      <td>${DUR_TEXT[k.duration_type] || k.duration_type}</td>
      <td>${MODE_TEXT[k.mode] || k.mode}</td>
      <td>${stBadge}</td>
      <td>${fmtDate(k.expires_at)}</td>
      <td style="font-size:11px;color:#9da7b3">
        HWID: ${k.bound_hwid || "Chưa gắn"}<br>
        Active HWID: ${k.active_hwid || "-"}<br>
        Session: ${k.active_session ? k.active_session.slice(0,8)+"..." : "-"}
      </td>
      <td>${k.note || ""}</td>
      <td>
        <div class="acts">
          <select id="ext_${k.key}">
            <option value="24h">+24H</option>
            <option value="7d">+7D</option>
            <option value="30d">+1M</option>
            <option value="perm">Vĩnh viễn</option>
          </select>
          <button class="btn-blue" onclick="extendKey('${k.key}')">Gia hạn</button>
          <button class="btn-warn" onclick="toggleLock('${k.key}')">${k.locked ? "Mở khóa" : "Khóa"}</button>
          <button class="btn-red" onclick="resetBind('${k.key}')">Reset HWID</button>
          <button class="btn-red" onclick="delKey('${k.key}')">Xóa</button>
        </div>
      </td>
    `;
    tb.appendChild(tr);
  });
}

async function createKeys(){
  const payload = {
    duration: document.getElementById("dur").value,
    mode: document.getElementById("mode").value,
    note: document.getElementById("note").value.trim(),
    count: parseInt(document.getElementById("count").value || "1", 10)
  };
  await fetch("/api/admin/create", {
    method:"POST", headers:{"Content-Type":"application/json"},
    body: JSON.stringify(payload)
  });
  loadKeys();
}

async function extendKey(key){
  const duration = document.getElementById("ext_"+key).value;
  await fetch("/api/admin/extend", {
    method:"POST", headers:{"Content-Type":"application/json"},
    body: JSON.stringify({key, duration})
  });
  loadKeys();
}

async function toggleLock(key){
  await fetch("/api/admin/toggle_lock", {
    method:"POST", headers:{"Content-Type":"application/json"},
    body: JSON.stringify({key})
  });
  loadKeys();
}

async function resetBind(key){
  await fetch("/api/admin/reset_bind", {
    method:"POST", headers:{"Content-Type":"application/json"},
    body: JSON.stringify({key})
  });
  loadKeys();
}

async function delKey(key){
  if(!confirm("Xóa key " + key + "?"))return;
  await fetch("/api/admin/delete", {
    method:"POST", headers:{"Content-Type":"application/json"},
    body: JSON.stringify({key})
  });
  loadKeys();
}

loadKeys();
setInterval(loadKeys, 5000);
</script>
</body>
</html>
"""

REMOTE_HTML = """<!DOCTYPE html><html><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
<title>QUASAR REMOTE - {{ sid }}</title>
<style>
*{box-sizing:border-box;margin:0;padding:0}
body{background:#111;color:#0fc;font-family:monospace;padding:10px}
h1{color:#0ff;font-size:18px;text-align:center;margin-bottom:4px}
.sub{color:#888;font-size:10px;text-align:center;margin-bottom:10px}
h2{color:#0fc;font-size:13px;margin:12px 0 6px;border-bottom:1px solid #0fc;padding-bottom:2px}
.row{display:flex;align-items:center;justify-content:space-between;background:#1a1a1a;padding:6px;margin:3px 0;border-radius:4px}
.lbl{font-size:11px;flex:1;color:#ccc}
.badge{background:#083;color:#0ff;padding:2px 6px;border-radius:3px;font-size:11px;font-weight:bold;margin-right:6px}
input[type=number]{width:70px;background:#222;color:#0ff;border:1px solid #333;padding:4px;font-size:11px;text-align:center;border-radius:3px}
select{width:140px;background:#222;color:#0ff;border:1px solid #0fc;padding:5px;font-size:11px;border-radius:3px}
button{background:#333;color:#0fc;border:1px solid #0fc;padding:4px 10px;font-size:11px;border-radius:3px;font-family:monospace;cursor:pointer}
button.on{background:#0a4;color:#fff;border-color:#0a4}
button.off{background:#a22;color:#fff;border-color:#a22}
.key-grid{display:grid;grid-template-columns:repeat(3,1fr);gap:4px;margin-top:6px}
.key-btn{background:#1c1c1c;color:#ccc;border:1px solid #333;padding:6px 4px;font-size:10px;border-radius:3px;text-align:center}
.key-btn.active{background:#009977;color:#fff;border-color:#0ff;font-weight:bold}
</style></head><body>
<h1>QUASAR REMOTE</h1>
<div class="sub">Session: {{ sid }}</div>
<div id="c"></div>
<script>
const SID={{ sid | tojson }};
const TOK={{ tok | tojson }};
const qBase='sid='+encodeURIComponent(SID)+'&tok='+encodeURIComponent(TOK);
const sections=[
{t:'CHỨC NĂNG TỔNG',items:[{k:'master_enable',l:'Công tắc tổng',ty:'bool'}]},
{t:'MAP PHÍM AIM (CHUỘT + BÀN PHÍM)',ty:'aim_key'},
{t:'VỊ TRÍ AIM',k:'aim_position',ty:'sel',o:['Đầu','Cổ','Ngực','Bụng','Đùi']},
{t:'VÙNG NHẬN DIỆN',items:[
{k:'pov_radius',l:'Bán kính POV',ty:'num',min:20,max:400,st:1},
{k:'pov_detect_mult',l:'Hệ số ND',ty:'num',min:1,max:4,st:0.05},
{k:'pov_detect_y_scale',l:'Co giãn Y',ty:'num',min:0.5,max:3,st:0.05},
{k:'sticky_out_pov_px',l:'Đệm ngoài POV',ty:'num',min:0,max:400,st:5},
{k:'eye_crop_ratio',l:'Crop màn hình',ty:'num',min:0.2,max:1,st:0.01},
{k:'yolo_conf',l:'Conf YOLO',ty:'num',min:0.01,max:0.9,st:0.01},
{k:'yolo_iou',l:'IoU YOLO',ty:'num',min:0.1,max:0.9,st:0.05}
]},
{t:'THÔNG SỐ AIM',items:[
{k:'aim_speed',l:'Tốc độ aim',ty:'num',min:0.05,max:100,st:0.5},
{k:'smooth',l:'Làm mượt',ty:'num',min:0.01,max:2,st:0.01},
{k:'deadzone',l:'Deadzone',ty:'num',min:0,max:5,st:0.05},
{k:'lock_zone',l:'Lock zone',ty:'num',min:0.1,max:10,st:0.1},
{k:'velocity_predict',l:'Dự đoán VT',ty:'num',min:0,max:3,st:0.05},
{k:'y_gain_scale',l:'Hệ số Y',ty:'num',min:0.1,max:5,st:0.05},
{k:'y_smooth_factor',l:'Y smooth',ty:'num',min:0.05,max:1,st:0.05}
]},
{t:'BẬT / TẮT',items:[
{k:'aim_only_when_firing',l:'Aim',ty:'bool'},
{k:'fast_aim_when_firing',l:'Fast aim',ty:'bool'},
{k:'y_axis_lock_enable',l:'Khóa Y',ty:'bool'},
{k:'stable_y_enable',l:'Ổn định Y',ty:'bool'},
{k:'anti_jitter_enable',l:'Chống giật',ty:'bool'},
{k:'hard_sticky_enable',l:'Bám chặt',ty:'bool'},
{k:'osks_enable',l:'OSKS',ty:'bool'},
{k:'noricoi_enable',l:'Noricoi',ty:'bool'}
]}
];
const c=document.getElementById('c');
let cfg={}, aimSelectEl=null, aimBadgeEl=null, aimGridBtns={};
function applyAimKeyUI(vk,name){
  cfg.aim_key_custom_vk=vk; cfg.aim_key_custom_name=name; cfg.aim_key_mode='Tùy chỉnh';
  if(aimSelectEl)aimSelectEl.value=String(vk);
  if(aimBadgeEl)aimBadgeEl.textContent=name+' ('+vk+')';
  Object.keys(aimGridBtns).forEach(k=>{
    if(parseInt(k,10)===parseInt(vk,10))aimGridBtns[k].classList.add('active');
    else aimGridBtns[k].classList.remove('active');
  });
}
function setAimKey(vk){
  fetch('/api/remote/set?'+qBase+'&key=aim_key_custom_vk&val='+encodeURIComponent(parseInt(vk,10)))
    .then(r=>r.ok?r.json():null).then(d=>{if(d&&d.ok&&d.config)applyAimKeyUI(d.config.aim_key_custom_vk,d.config.aim_key_custom_name);});
}
function setVal(k,v){
  fetch('/api/remote/set?'+qBase+'&key='+encodeURIComponent(k)+'&val='+encodeURIComponent(v))
    .then(r=>{if(r.ok)cfg[k]=v;});
}
function build(){
  c.innerHTML=''; aimGridBtns={};
  sections.forEach(sec=>{
    const h=document.createElement('h2'); h.textContent=sec.t; c.appendChild(h);
    if(sec.ty==='aim_key'){
      const row=document.createElement('div');row.className='row';
      const l=document.createElement('span');l.className='lbl';l.textContent='Phím aim hiện tại';
      const badge=document.createElement('span');badge.className='badge';
      const curVk=parseInt(cfg.aim_key_custom_vk||6,10);
      const curName=cfg.aim_key_custom_name||'Chuột Phụ 2';
      badge.textContent=curName+' ('+curVk+')'; aimBadgeEl=badge;
      const sel=document.createElement('select');
      (cfg.aim_keys_all||[]).forEach(item=>{
        const opt=document.createElement('option'); opt.value=String(item.vk);
        opt.textContent=item.name+' ['+item.hex+']';
        if(parseInt(item.vk,10)===curVk)opt.selected=true;
        sel.appendChild(opt);
      });
      sel.onchange=()=>setAimKey(sel.value); aimSelectEl=sel;
      row.appendChild(l);row.appendChild(badge);row.appendChild(sel); c.appendChild(row);
      const grid=document.createElement('div');grid.className='key-grid';
      (cfg.aim_keys_all||[]).forEach(item=>{
        const kb=document.createElement('button');
        kb.className='key-btn'+(parseInt(item.vk,10)===curVk?' active':'');
        kb.textContent=item.name; kb.onclick=()=>setAimKey(item.vk);
        grid.appendChild(kb); aimGridBtns[item.vk]=kb;
      });
      c.appendChild(grid); return;
    }
    if(sec.ty==='sel'){
      const row=document.createElement('div');row.className='row';
      const l=document.createElement('span');l.className='lbl';l.textContent='Vị trí';
      const s=document.createElement('select');
      sec.o.forEach(opt=>{
        const o=document.createElement('option');o.value=opt;o.textContent=opt;
        if(cfg[sec.k]===opt)o.selected=true; s.appendChild(o);
      });
      s.onchange=()=>setVal(sec.k,s.value); row.appendChild(l);row.appendChild(s);c.appendChild(row); return;
    }
    sec.items.forEach(it=>{
      const row=document.createElement('div');row.className='row';
      const l=document.createElement('span');l.className='lbl';l.textContent=it.l; row.appendChild(l);
      if(it.ty==='num'){
        const inp=document.createElement('input'); inp.type='number'; inp.min=it.min; inp.max=it.max; inp.step=it.st; inp.value=cfg[it.k];
        inp.onchange=()=>{
          let v=parseFloat(inp.value); v=Math.max(it.min,Math.min(it.max,v)); inp.value=v; setVal(it.k,v);
        };
        row.appendChild(inp);
      } else if(it.ty==='bool'){
        const b=document.createElement('button'); const isOn=!!cfg[it.k];
        b.textContent=isOn?'BẬT':'TẮT'; b.className=isOn?'on':'off';
        b.onclick=()=>{const nv=!cfg[it.k]; setVal(it.k,nv); b.textContent=nv?'BẬT':'TẮT'; b.className=nv?'on':'off';};
        row.appendChild(b);
      }
      c.appendChild(row);
    });
  });
}
function pollSync(){
  fetch('/api/remote/get?'+qBase).then(r=>r.ok?r.json():null).then(d=>{
    if(!d||!d.ok||!d.config)return;
    const oldVk=parseInt(cfg.aim_key_custom_vk||0,10);
    const newVk=parseInt(d.config.aim_key_custom_vk||0,10);
    cfg=d.config;
    if(oldVk!==newVk)applyAimKeyUI(newVk,d.config.aim_key_custom_name||'Chuột Phụ 2');
  }).catch(()=>{});
}
fetch('/api/remote/get?'+qBase).then(r=>{if(!r.ok)throw new Error('403');return r.json();})
  .then(d=>{if(!d.ok||!d.config)throw new Error('403');cfg=d.config;build();setInterval(pollSync,700);})
  .catch(()=>{c.innerHTML='<div class="row"><span class="lbl">QR không hợp lệ.</span></div>';});
</script>
</body></html>"""

def is_admin():
    return session.get("admin_logged_in") is True

@app.route("/login", methods=["GET", "POST"])
def login():
    error = None
    if request.method == "POST":
        u = request.form.get("username", "").strip()
        p = request.form.get("password", "")
        if u == ADMIN_USER and p == ADMIN_PASS:
            session["admin_logged_in"] = True
            return redirect(url_for("admin_panel"))
        error = "Sai tài khoản hoặc mật khẩu."
    return render_template_string(LOGIN_HTML, error=error)

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))

@app.route("/")
@app.route("/admin")
def admin_panel():
    if not is_admin():
        return redirect(url_for("login"))
    return render_template_string(ADMIN_HTML, admin_user=ADMIN_USER)

@app.route("/api/admin/keys")
def api_admin_keys():
    if not is_admin():
        return jsonify({"ok": False}), 401
    return jsonify(load_db())

@app.route("/api/admin/create", methods=["POST"])
def api_admin_create():
    if not is_admin():
        return jsonify({"ok": False}), 401
    body = request.get_json(force=True, silent=True) or {}
    dur = body.get("duration", "24h")
    if dur not in DURATION_MAP:
        dur = "24h"
    mode = body.get("mode", "single_hwid")
    if mode not in ("single_hwid", "multi_single_online"):
        mode = "single_hwid"
    note = str(body.get("note", ""))[:120]
    count = max(1, min(50, int(body.get("count", 1))))

    now = time.time()
    sec = DURATION_MAP[dur]
    exp = None if sec is None else (now + sec)

    db = load_db()
    created = []
    for _ in range(count):
        code = generate_key_code()
        while code in db["keys"]:
            code = generate_key_code()
        db["keys"][code] = {
            "key": code,
            "duration_type": dur,
            "mode": mode,
            "locked": False,
            "created_at": now,
            "expires_at": exp,
            "bound_hwid": None,
            "active_hwid": None,
            "active_session": None,
            "last_seen": None,
            "note": note,
        }
        created.append(code)
    save_db(db)
    return jsonify({"ok": True, "created": created})

@app.route("/api/admin/extend", methods=["POST"])
def api_admin_extend():
    if not is_admin():
        return jsonify({"ok": False}), 401
    body = request.get_json(force=True, silent=True) or {}
    key = str(body.get("key", "")).strip()
    dur = body.get("duration", "24h")
    if dur not in DURATION_MAP:
        return jsonify({"ok": False, "msg": "Gói không hợp lệ"}), 400

    db = load_db()
    item = db["keys"].get(key)
    if not item:
        return jsonify({"ok": False, "msg": "Không tìm thấy key"}), 404

    now = time.time()
    sec = DURATION_MAP[dur]
    if sec is None:
        item["duration_type"] = "perm"
        item["expires_at"] = None
    else:
        base = item["expires_at"] if (item["expires_at"] and item["expires_at"] > now) else now
        item["expires_at"] = base + sec
        item["duration_type"] = dur

    save_db(db)
    return jsonify({"ok": True})

@app.route("/api/admin/toggle_lock", methods=["POST"])
def api_admin_toggle_lock():
    if not is_admin():
        return jsonify({"ok": False}), 401
    body = request.get_json(force=True, silent=True) or {}
    key = str(body.get("key", "")).strip()
    db = load_db()
    item = db["keys"].get(key)
    if not item:
        return jsonify({"ok": False}), 404
    item["locked"] = not bool(item.get("locked", False))
    save_db(db)
    return jsonify({"ok": True, "locked": item["locked"]})

@app.route("/api/admin/reset_bind", methods=["POST"])
def api_admin_reset_bind():
    if not is_admin():
        return jsonify({"ok": False}), 401
    body = request.get_json(force=True, silent=True) or {}
    key = str(body.get("key", "")).strip()
    db = load_db()
    item = db["keys"].get(key)
    if not item:
        return jsonify({"ok": False}), 404
    item["bound_hwid"] = None
    item["active_hwid"] = None
    item["active_session"] = None
    save_db(db)
    return jsonify({"ok": True})

@app.route("/api/admin/delete", methods=["POST"])
def api_admin_delete():
    if not is_admin():
        return jsonify({"ok": False}), 401
    body = request.get_json(force=True, silent=True) or {}
    key = str(body.get("key", "")).strip()
    db = load_db()
    if key in db["keys"]:
        del db["keys"][key]
        save_db(db)
    return jsonify({"ok": True})

def _check_key_validity(item, now):
    if not item:
        return False, "Key không tồn tại."
    if item.get("locked"):
        return False, "Key đã bị khóa."
    exp = item.get("expires_at")
    if exp is not None and now >= float(exp):
        return False, "Key đã hết hạn."
    return True, "OK"

def _coerce_val(cur, val_str):
    if isinstance(cur, bool):
        return str(val_str).lower() in ("true", "1", "yes", "on")
    if isinstance(cur, int) and not isinstance(cur, bool):
        return int(float(val_str))
    if isinstance(cur, float):
        return float(val_str)
    return str(val_str)

@app.route("/api/verify", methods=["POST"])
def api_verify():
    body = request.get_json(force=True, silent=True) or {}
    key = str(body.get("key", "")).strip().upper()
    hwid = str(body.get("hwid", "")).strip()
    if not key or not hwid:
        return jsonify({"ok": False, "msg": "Thiếu key hoặc HWID."})

    now = time.time()
    db = load_db()
    item = db["keys"].get(key)
    ok, msg = _check_key_validity(item, now)
    if not ok:
        return jsonify({"ok": False, "msg": msg})

    mode = item.get("mode", "single_hwid")
    if mode == "single_hwid":
        bound = item.get("bound_hwid")
        if bound and bound != hwid:
            return jsonify({"ok": False, "msg": "Key đã khóa cứng cho thiết bị khác."})
        item["bound_hwid"] = hwid
        item["active_hwid"] = hwid
    else:
        item["active_hwid"] = hwid

    new_session = str(uuid.uuid4())
    item["active_session"] = new_session
    item["last_seen"] = now

    sid = str(body.get("remote_sid", "")).strip() or uuid.uuid4().hex[:10]
    tok = str(body.get("remote_tok", "")).strip() or secrets.token_urlsafe(12)
    incoming_cfg = body.get("config") if isinstance(body.get("config"), dict) else {}

    rem_entry = db["remotes"].get(sid)
    if not rem_entry:
        cfg_merged = DEFAULT_REMOTE_CFG.copy()
        for k, v in incoming_cfg.items():
            if k in cfg_merged:
                cfg_merged[k] = v
        db["remotes"][sid] = {
            "sid": sid,
            "tok": tok,
            "key": key,
            "hwid": hwid,
            "updated_at": now,
            "config": cfg_merged,
        }
    else:
        rem_entry["tok"] = tok
        rem_entry["key"] = key
        rem_entry["hwid"] = hwid
        rem_entry["updated_at"] = now
        if incoming_cfg:
            for k, v in incoming_cfg.items():
                if k in rem_entry["config"]:
                    rem_entry["config"][k] = v

    save_db(db)

    exp = item.get("expires_at")
    rem = None if exp is None else max(0.0, float(exp) - now)
    return jsonify({
        "ok": True,
        "msg": "Xác thực thành công.",
        "session_token": new_session,
        "expires_at": exp,
        "remaining_seconds": rem,
        "mode": mode,
        "remote_sid": sid,
        "remote_tok": tok,
        "config": db["remotes"][sid]["config"],
    })

@app.route("/api/heartbeat", methods=["POST"])
def api_heartbeat():
    body = request.get_json(force=True, silent=True) or {}
    key = str(body.get("key", "")).strip().upper()
    hwid = str(body.get("hwid", "")).strip()
    sess = str(body.get("session_token", "")).strip()

    now = time.time()
    db = load_db()
    item = db["keys"].get(key)
    ok, msg = _check_key_validity(item, now)
    if not ok:
        return jsonify({"ok": False, "msg": msg})

    mode = item.get("mode", "single_hwid")
    if mode == "single_hwid":
        if item.get("bound_hwid") and item.get("bound_hwid") != hwid:
            return jsonify({"ok": False, "msg": "Sai thiết bị HWID."})
    else:
        if item.get("active_session") and item.get("active_session") != sess:
            return jsonify({"ok": False, "kicked": True, "msg": "Tài khoản đã đăng nhập trên thiết bị khác."})

    item["last_seen"] = now

    sid = str(body.get("remote_sid", "")).strip()
    incoming_cfg = body.get("config") if isinstance(body.get("config"), dict) else {}
    remote_cfg_out = None
    if sid and sid in db["remotes"]:
        rem_entry = db["remotes"][sid]
        if incoming_cfg:
            for k, v in incoming_cfg.items():
                if k in rem_entry["config"]:
                    rem_entry["config"][k] = v
            rem_entry["updated_at"] = now
        remote_cfg_out = rem_entry["config"]

    save_db(db)

    exp = item.get("expires_at")
    rem = None if exp is None else max(0.0, float(exp) - now)
    return jsonify({
        "ok": True,
        "expires_at": exp,
        "remaining_seconds": rem,
        "config": remote_cfg_out,
    })

@app.route("/remote")
def remote_page():
    sid = request.args.get("sid", "").strip()
    tok = request.args.get("tok", "").strip()
    db = load_db()
    rem = db["remotes"].get(sid)
    if not rem or rem.get("tok") != tok:
        return "<h3>QR không hợp lệ.</h3>", 403
    key_item = db["keys"].get(rem.get("key", ""))
    ok, _ = _check_key_validity(key_item, time.time())
    if not ok:
        return "<h3>Key đã hết hạn hoặc bị khóa.</h3>", 403
    return render_template_string(REMOTE_HTML, sid=sid, tok=tok)

@app.route("/api/remote/get")
def api_remote_get():
    sid = request.args.get("sid", "").strip()
    tok = request.args.get("tok", "").strip()
    db = load_db()
    rem = db["remotes"].get(sid)
    if not rem or rem.get("tok") != tok:
        return jsonify({"ok": False}), 403
    key_item = db["keys"].get(rem.get("key", ""))
    ok, _ = _check_key_validity(key_item, time.time())
    if not ok:
        return jsonify({"ok": False}), 403
    return jsonify({"ok": True, "config": rem.get("config", DEFAULT_REMOTE_CFG)})

@app.route("/api/remote/set")
def api_remote_set():
    sid = request.args.get("sid", "").strip()
    tok = request.args.get("tok", "").strip()
    key_param = request.args.get("key", "").strip()
    val_str = request.args.get("val", "")
    db = load_db()
    rem = db["remotes"].get(sid)
    if not rem or rem.get("tok") != tok:
        return jsonify({"ok": False}), 403
    key_item = db["keys"].get(rem.get("key", ""))
    ok, _ = _check_key_validity(key_item, time.time())
    if not ok:
        return jsonify({"ok": False}), 403

    cfg = rem.setdefault("config", DEFAULT_REMOTE_CFG.copy())
    if key_param in cfg:
        cfg[key_param] = _coerce_val(cfg[key_param], val_str)
        rem["updated_at"] = time.time()
        save_db(db)
    return jsonify({"ok": True, "config": cfg})

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False)
