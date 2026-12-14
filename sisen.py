""" valo.py - PETA_esp32_exact.py - QUASAR v11.1 (KEY + COUNTDOWN + SAVE/RESET + EMBEDDED PT) """
import sys
import cv2
import numpy as np
import time
import math
import threading
import gc
import ctypes
from ctypes import wintypes
import json
import os
import io
import tempfile
import hashlib
import subprocess
import tkinter as tk
from tkinter import ttk, messagebox
from collections import deque
import urllib.parse
import urllib.request
import uuid
import secrets

try:
    from PIL import Image, ImageTk, ImageGrab
    PIL_OK = True
except ImportError:
    PIL_OK = False
    ImageGrab = None
    print("[CẢNH BÁO] Chưa cài Pillow → pip install Pillow")

try:
    import qrcode
    QRCODE_OK = True
except ImportError:
    QRCODE_OK = False
    print("[CẢNH BÁO] Chưa cài qrcode → pip install qrcode[pil]")

# ==================== TÀI NGUYÊN & NẠP MODEL ẨN ====================
def get_resource_bytes(filename):
    search_dirs = []
    if hasattr(sys, "_MEIPASS"):
        search_dirs.append(sys._MEIPASS)
    if getattr(sys, "frozen", False):
        search_dirs.append(os.path.dirname(os.path.abspath(sys.executable)))
    search_dirs.append(os.path.dirname(os.path.abspath(__file__)))
    search_dirs.append(os.getcwd())
    for d in search_dirs:
        p = os.path.join(d, filename)
        if os.path.exists(p):
            with open(p, "rb") as f:
                return f.read()
    return None

def has_embedded_model():
    return get_resource_bytes("AISISEN.pt") is not None or get_resource_bytes("AISISEN.engine") is not None

# ==================== HỆ THỐNG KEY & HWID ====================
KEY_SERVER_URL = os.environ.get("QUASAR_KEY_SERVER", "http://127.0.0.1:5000").rstrip("/")
KEY_SESSION_FILE = "key_session.json"

def get_hwid():
    parts = []
    try:
        out = subprocess.check_output(
            ["wmic", "csproduct", "get", "uuid"],
            stderr=subprocess.DEVNULL, text=True
        )
        lines = [ln.strip() for ln in out.splitlines() if ln.strip() and "UUID" not in ln]
        if lines:
            parts.append(lines[0])
    except Exception:
        pass
    try:
        out = subprocess.check_output(
            ["wmic", "bios", "get", "serialnumber"],
            stderr=subprocess.DEVNULL, text=True
        )
        lines = [ln.strip() for ln in out.splitlines() if ln.strip() and "SerialNumber" not in ln]
        if lines:
            parts.append(lines[0])
    except Exception:
        pass
    if not parts:
        parts.append(f"{os.environ.get('COMPUTERNAME', '')}-{os.environ.get('USERNAME', '')}")
    raw = "|".join(parts).encode("utf-8", errors="ignore")
    return hashlib.sha256(raw).hexdigest()[:24].upper()

HWID = get_hwid()

KEY_STATE = {
    "authenticated": False,
    "key": "",
    "session_token": "",
    "expires_at": None,
    "remaining_seconds": None,
    "status_msg": "Chưa nhập key",
    "kicked": False,
}
KEY_LOCK = threading.Lock()

def _http_post_json(url, payload, timeout=4.0):
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url, data=data,
        headers={"Content-Type": "application/json"},
        method="POST"
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))

def _http_get_json(url, timeout=4.0):
    req = urllib.request.Request(url, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))

def save_key_session():
    try:
        with KEY_LOCK:
            k = KEY_STATE["key"]
            sess = KEY_STATE["session_token"]
            exp = KEY_STATE["expires_at"]
        saved_key = k
        saved_sess = sess
        saved_exp = exp
        if os.path.exists(KEY_SESSION_FILE):
            try:
                with open(KEY_SESSION_FILE, "r", encoding="utf-8") as f:
                    old = json.load(f)
                if not saved_key:
                    saved_key = old.get("key", "")
            except Exception:
                pass
        payload = {
            "key": saved_key,
            "session_token": saved_sess,
            "expires_at": saved_exp,
        }
        with open(KEY_SESSION_FILE, "w", encoding="utf-8") as f:
            json.dump(payload, f)
    except Exception:
        pass

def load_saved_key():
    if not os.path.exists(KEY_SESSION_FILE):
        return
    try:
        with open(KEY_SESSION_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        k = (data.get("key") or "").strip().upper()
        sess = data.get("session_token") or ""
        exp = data.get("expires_at")
        if k:
            with KEY_LOCK:
                KEY_STATE["key"] = k
                if sess:
                    KEY_STATE["session_token"] = sess
                if exp is not None:
                    KEY_STATE["expires_at"] = exp
                if sess and (exp is None or time.time() < float(exp)):
                    KEY_STATE["authenticated"] = True
                    KEY_STATE["status_msg"] = "Key hợp lệ"
    except Exception:
        pass

def revoke_key_auth(reason="Key không hợp lệ hoặc hết hạn"):
    with KEY_LOCK:
        KEY_STATE["authenticated"] = False
        KEY_STATE["session_token"] = ""
        KEY_STATE["expires_at"] = None
        KEY_STATE["remaining_seconds"] = None
        KEY_STATE["status_msg"] = reason
        cur_k = KEY_STATE["key"]
    try:
        if cur_k:
            with open(KEY_SESSION_FILE, "w", encoding="utf-8") as f:
                json.dump({"key": cur_k, "session_token": "", "expires_at": None}, f)
        elif os.path.exists(KEY_SESSION_FILE):
            os.remove(KEY_SESSION_FILE)
    except Exception:
        pass

# ==================== CẤU HÌNH & LƯU TRỮ ====================
CONFIG_FILE = "config.json"
IS_ENGINE_MODEL = False

DEFAULT_CFG = {
    'master_enable': True,

    'port': 'PC-DIRECT',
    'baud': 2000000,
    'auto_detect_port': False,

    'monitor_index': 0,
    'monitor_count': 1,
    'eye_crop_ratio': 0.65,

    'yolo_model': 'AISISEN.pt',
    'yolo_conf': 0.05,
    'yolo_iou': 0.35,
    'yolo_imgsz': 480,
    'use_half': True,

    'enable_player': True,
    'use_tracking': False,
    'tracker_cfg': 'bytetrack.yaml',
    'track_lost_tolerance': 12,

    'aim_position': 'Đầu',
    'aim_x_shift': 0.0,
    'aim_y_shift': 0.0,
    'smooth': 0.06,
    'aim_speed': 5.0,
    'max_step_ratio': 2.5,
    'deadzone': 0.35,
    'lock_zone': 1.5,

    'pov_radius': 85.0,
    'pov_overlay_enable': True,
    'pov_overlay_color': '#00ff00',
    'pov_line_width': 2,
    'show_detect_ring': False,

    'pov_detect_mult': 1.65,
    'pov_detect_y_scale': 1.25,
    'pov_far_boost_enable': False,
    'pov_far_dist_threshold': 1.5,
    'pov_far_detect_mult': 2.0,

    'pov_scope_enable': True,
    'pov_scope_radius': 160,
    'pov_scope_y_scale': 1.35,
    'pov_scope_color': '#00ffff',
    'pov_scope_radius_detect': 1.75,
    'pov_scope_expand_detect': True,

    'velocity_predict': 1.05,
    'velocity_smooth': 0.92,
    'turbo_vel_boost': 115.0,
    'turbo_snap_px': 3500,
    'turbo_max_step_far': 35000,
    'turbo_aimlock_px': 950,

    'min_area': 25,
    'max_area': 90000,
    'min_aspect': 1.0,
    'max_aspect': 4.0,

    'move_speed': 300000, 'max_speed': 300000, 'min_speed': 5, 'step': 5000,
    'in_game': True, 'debug_mode': True,

    'auto_fire_enable': False,
    'auto_fire_burst': 3,
    'auto_fire_lock_frames': 1,
    'auto_fire_cooldown_ms': 180,
    'auto_fire_gap_ms': 35,
    'auto_fire_predictive': True,

    'aim_only_when_firing': True,
    'fast_aim_when_firing': True,
    'fast_aim_packets': 2500,
    'fast_aim_max_total': 300000,

    'pov_ellipse_y_scale': 1.0,
    'sticky_out_pov_px': 160,

    'adaptive_smooth_enable': True,
    'adaptive_smooth_near': 2.10,
    'adaptive_smooth_far': 1.25,

    'micro_lock_px': 0.8,
    'head_offset_dynamic': True,
    'head_ratio_near': 0.14,
    'head_ratio_far': 0.06,
    'score_velocity_weight': 0.55,
    'double_target_guard': True,

    'partial_body_enable': False,
    'partial_body_bonus': -0.35,
    'partial_body_head_ratio_fallback': 0.10,
    'partial_body_min_box_h': 8.0,
    'partial_body_face_offset': 0.02,
    'partial_body_top_min_h': 30.0,

    'osks_enable': True,
    'osks_packets': 3500,
    'osks_max_total': 400000,
    'osks_prefire_predict_ms': 4,
    'osks_lock_repeat': True,
    'osks_fire_poll_us': 2,

    'noricoi_enable': False,
    'noricoi_mode': 'Tự động',
    'noricoi_strength': 1.0,
    'noricoi_vertical': 4.0,
    'noricoi_horizontal': 0.0,
    'noricoi_tick_ms': 10,
    'noricoi_ramp_up': 0.5,
    'noricoi_max_ticks': 100,
    'noricoi_auto_trigger': True,
    'noricoi_only_aiming': True,
    'noricoi_reset_on_release': True,

    'anti_jitter_enable': True,
    'target_switch_guard_ms': 120,
    'target_switch_dist_px': 80,
    'switch_vel_reset': True,
    'deadband_px': 0.02,
    'min_move_px': 0.02,
    'velocity_clamp': 450.0,
    'prefire_clamp_px': 45.0,
    'snap_zone_min_dist': 1.0,

    'movement_lock_enable': True,
    'movement_lock_boost': 4.5,
    'movement_lock_radius': 110.0,
    'movement_lock_max_px': 65.0,

    'stable_y_enable': True,
    'y_axis_lock_enable': True,
    'y_smooth_factor': 0.55,
    'y_gain_scale': 1.05,
    'y_deadband_enter': 1.0,
    'y_deadband_exit': 3.5,
    'y_deadband_px': 0.5,
    'y_head_ema_alpha': 0.65,
    'y_vel_clamp': 85.0,
    'y_prefire_clamp_px': 8.0,
    'box_h_ema_alpha': 0.65,
    'y_anchor_ema_alpha': 0.85,
    'y_lock_frames': 1,
    'y_lock_max_drift': 2.0,
    'y_unlock_threshold': 5.0,
    'y_no_predict_when_lock': True,

    'y_overshoot_guard': True,
    'y_ema_bypass_threshold_px': 8.0,
    'y_ema_bypass_hold_frames': 3,
    'y_no_velocity_predict': True,
    'y_anchor_direct_when_fast': True,
    'y_follow_boost_dist': 18.0,
    'y_follow_boost_mult': 4.5,

    'adaptive_x_lerp_enable': True,
    'x_lerp_near_mult': 2.10,
    'x_lerp_far_mult': 3.60,
    'x_lerp_far_dist_px': 180.0,

    'center_lia_boost_enable': True,
    'center_lia_boost_dist': 75.0,
    'center_lia_boost_mult': 1.85,

    'high_lia_smooth_enable': True,
    'high_lia_dy_threshold': 60.0,
    'high_lia_y_smooth_mult': 1.05,
    'high_lia_x_smooth_mult': 1.02,

    'crosshair_zone_enable': True,
    'czone_inner_ratio': 0.10,
    'czone_mid_ratio': 0.30,
    'czone_inner_mult': 0.25,
    'czone_mid_mult': 1.15,
    'czone_outer_mult': 5.50,

    'dynamic_aim_enable': False,
    'dynamic_aim_vel_threshold': 8.0,
    'dynamic_aim_fast_pos': 'Ngực',
    'dynamic_aim_slow_pos': 'Đầu',

    'linreg_vel_enable': True,
    'linreg_window': 3,
    'linreg_min_frames': 2,
    'linreg_blend': 0.85,

    'fov_edge_enable': True,
    'fov_edge_threshold': 0.85,
    'fov_edge_sticky_mult': 2.2,
    'fov_edge_turbo_mult': 1.65,

    'fov_trigger_lock_enable': False,
    'fov_trigger_radius_px': 85.0,
    'fov_trigger_y_scale': 1.4,
    'fov_trigger_edge_boost': 1.3,
    'fov_trigger_dist_scale_enable': True,
    'fov_trigger_dist_scale_pow': 0.6,

    'aim_key_filter_enable': True,
    'aim_key_mode': 'Tùy chỉnh',
    'aim_key_custom_vk': 0x06,
    'aim_key_custom_name': 'Chuột Phụ 2',
    'aim_key_poll_us': 2,
    'aim_key_require_target': True,

    'kill_confirm_enable': True,
    'kill_confirm_frames': 2,
    'kill_confirm_lost_px': 100,
    'kill_confirm_hold_ms': 100,
    'kill_confirm_require_fire': True,

    'target_priority_mode': 'Gần tâm nhất',
    'target_closest_use_aim_point': True,

    'max_packets_per_frame': 65,
    'max_px_per_frame': 18000,
    'far_snap_px_threshold': 800.0,
    'far_snap_packet_mult': 2,
    'far_snap_max_packets': 75,

    'stream_proof': False,
    'pov_stream_proof': False,
    'camera_fps': 1000,
    'loop_sleep': 0.0,
    'min_gap_us': 50,

    'hard_sticky_enable': True,
    'hard_sticky_radius_px': 240.0,
    'hard_sticky_max_lost_frames': 120,
    'hard_sticky_switch_confirm_frames': 6,
    'hard_sticky_switch_center_dist_px': 45.0,
    'hard_sticky_lock_center_ema': 0.92,

    'hotkey_aim_enable': 0x49,      # I
    'hotkey_osks_enable': 0x4F,     # O
    'hotkey_anti_jitter': 0x50,     # P
    'hotkey_noricoi': 0x4E,         # N
    'hotkey_fast_aim': 0x46,        # F
    'hotkey_stable_y': 0x48,        # H
    'hotkey_y_lock': 0x4A,          # J
    'hotkey_hard_sticky': 0x4B,     # K
    'hotkey_spin': 0x4C,            # L
    'hotkey_menu': 0x38,            # 8
    'hotkey_hide': 0x7B,            # F12
    'hotkey_connect': 0x37,         # 7
    'hotkey_kill_all': 0x2E,        # Delete
}

CFG_LOCK = threading.Lock()
CFG = DEFAULT_CFG.copy()

PANEL_REF = None
REMOTE_SYNC_REF = None

def is_key_authenticated():
    with KEY_LOCK:
        if not KEY_STATE["authenticated"]:
            return False
        exp = KEY_STATE["expires_at"]
        if exp is not None and time.time() >= float(exp):
            return False
        return True

def is_master_enabled():
    if not is_key_authenticated():
        return False
    with CFG_LOCK:
        return bool(CFG.get('master_enable', True))

def _enable_dpi_awareness():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass

_enable_dpi_awareness()

def load_config():
    global CFG, KEY_SERVER_URL
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
                data = json.load(f)
                with CFG_LOCK:
                    for k, v in data.items():
                        if k in CFG:
                            CFG[k] = v
                srv = (data.get("key_server_url") or "").strip().rstrip("/")
                if srv:
                    KEY_SERVER_URL = srv
            print("[OK] Đã tải cấu hình từ config.json")
        except Exception as e:
            print(f"[LỖI] Không thể đọc config.json: {e}")

def save_config():
    try:
        with CFG_LOCK:
            snapshot = {k: v for k, v in CFG.items() if not k.startswith('_')}
        snapshot["key_server_url"] = KEY_SERVER_URL
        with open(CONFIG_FILE, 'w', encoding='utf-8') as f:
            json.dump(snapshot, f, indent=4, ensure_ascii=False)
        return True
    except Exception:
        return False

def reset_config_to_default():
    global CFG
    with CFG_LOCK:
        CFG = DEFAULT_CFG.copy()
    return save_config()

load_config()

def kill_all_everything():
    """Tắt hoàn toàn mọi luồng, camera và thoát tiến trình ngay lập tức."""
    STATE['running'] = False
    STATE['spin_active'] = False
    STATE['side_button_active'] = False
    STATE['is_firing'] = False
    STATE['aim_key_gate'] = False
    STATE['aim_key_active'] = False
    STATE['noricoi_active'] = False
    STATE['aimlock_active'] = False

    if PANEL_REF is not None:
        try:
            if PANEL_REF.cam_mgr is not None:
                PANEL_REF.cam_mgr.stop()
        except Exception:
            pass
        try:
            PANEL_REF._destroy_menu()
        except Exception:
            pass
        try:
            if PANEL_REF.key_dialog is not None:
                PANEL_REF.key_dialog.destroy()
        except Exception:
            pass
        try:
            if PANEL_REF.cd_win is not None:
                PANEL_REF.cd_win.destroy()
        except Exception:
            pass
        try:
            PANEL_REF.root.destroy()
        except Exception:
            pass

    try:
        ctypes.WinDLL('winmm').timeEndPeriod(1)
    except Exception:
        pass

    os._exit(0)

# ==================== NHẬN DIỆN MÀN HÌNH ====================
def list_monitors():
    monitors = []
    try:
        user32 = ctypes.windll.user32

        class RECT(ctypes.Structure):
            _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                        ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

        MonitorEnumProc = ctypes.WINFUNCTYPE(
            ctypes.c_int, ctypes.c_ulong, ctypes.c_ulong,
            ctypes.POINTER(RECT), ctypes.c_double
        )
        rects = []

        def _cb(hMonitor, hdcMonitor, lprcMonitor, dwData):
            r = lprcMonitor.contents
            rects.append((r.left, r.top, r.right - r.left, r.bottom - r.top))
            return 1

        user32.EnumDisplayMonitors(0, 0, MonitorEnumProc(_cb), 0)

        primary_w = user32.GetSystemMetrics(0)
        primary_h = user32.GetSystemMetrics(1)

        for i, (l, t, w, h) in enumerate(rects):
            is_primary = (l == 0 and t == 0 and w == primary_w and h == primary_h)
            monitors.append({
                'index': i, 'left': l, 'top': t,
                'width': w, 'height': h,
                'is_primary': is_primary,
            })

        monitors.sort(key=lambda m: (not m['is_primary'], m['index']))
        for i, m in enumerate(monitors):
            m['display_index'] = i
    except Exception as e:
        print(f"[CẢNH BÁO] Không liệt kê được màn hình: {e}")
        try:
            root_tmp = tk.Tk()
            root_tmp.withdraw()
            w = root_tmp.winfo_screenwidth()
            h = root_tmp.winfo_screenheight()
            root_tmp.destroy()
            monitors = [{'index': 0, 'left': 0, 'top': 0, 'width': w, 'height': h,
                         'is_primary': True, 'display_index': 0}]
        except Exception:
            monitors = [{'index': 0, 'left': 0, 'top': 0, 'width': 1920, 'height': 1080,
                         'is_primary': True, 'display_index': 0}]
    return monitors

MONITORS = list_monitors()
CFG['monitor_count'] = len(MONITORS)

# ==================== THƯ VIỆN TÙY CHỌN ====================
try:
    import dxcam
    DXCAM_OK = True
except ImportError:
    DXCAM_OK = False
    print("[CẢNH BÁO] Chưa cài dxcam → pip install dxcam")

try:
    import torch
    from ultralytics import YOLO
    YOLO_OK = True
except ImportError:
    YOLO_OK = False
    print("[CẢNH BÁO] Chưa cài ultralytics/torch → pip install ultralytics")

try:
    import keyboard
    KEYBOARD_OK = True
except ImportError:
    KEYBOARD_OK = False
    print("[CẢNH BÁO] Chưa cài keyboard → pip install keyboard")

if YOLO_OK:
    try:
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
            torch.backends.cudnn.benchmark = True
    except Exception:
        pass

def _yolo_precision_kwargs(use_half, is_engine=False):
    if not use_half or is_engine:
        return {}
    return {'half': True}

# ==================== XUYÊN CHUỘT WINDOWS ====================
GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000

def set_click_through(hwnd, enable=True):
    try:
        user32 = ctypes.windll.user32
        ex_style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        if enable:
            ex_style |= WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
        else:
            ex_style &= ~(WS_EX_TRANSPARENT | WS_EX_NOACTIVATE)
            ex_style |= WS_EX_LAYERED
        user32.SetWindowLongW(hwnd, GWL_EXSTYLE, ex_style)
        return True
    except Exception:
        return False

CLASS_PLAYER = 0
AIM_RATIOS = {'Đầu': 0.11, 'Cổ': 0.15, 'Ngực': 0.32, 'Bụng': 0.35, 'Đùi': 0.40}

REF_BOX_HEIGHT = 200.0

STATE = {
    'ser_ok': True, 'yolo_ok': False, 'camera_ok': False,
    'device': 'cpu', 'use_half': False,
    'fps': 0.0,
    'track_id': None, 'est_distance': 0.0, 'box_height': 0, 'score': 0.0,
    'spin_active': False, 'auto_fire_pending': False,
    'target_class': '-', 'running': True,
    'auto_fire_enable': False,
    'panel_visible': True,
    'pov_visible': True,
    'stream_proof': False,
    'pov_stream_proof': False,
    'aimlock_active': False,
    'enemy_count': 0,
    'partial_count': 0,
    'aim_zone_count': 0,
    'target_velocity': (0.0, 0.0),
    'is_firing': False,
    'fire_detect_ok': False,
    'smooth_used': 1.0,
    'pre_aim_x': None,
    'pre_aim_y': None,
    'snap_count': 0,
    'shot_count': 0,
    'noricoi_active': False,
    'noricoi_tick': 0,
    'switch_count': 0,
    'jitter_skip_count': 0,
    'screen_w': 1920,
    'screen_h': 1080,
    'screen_left': 0,
    'screen_top': 0,
    'side_button_active': False,
    'rmb_active': False,
    'shift_active': False,
    'aim_key_active': False,
    'aim_key_mapping': False,
    'aim_key_custom_vk': int(CFG.get('aim_key_custom_vk', 0x06)),
    'pov_radius_current': 85,
    'model_names': {},
    'model_nc': 0,
    'current_locked_target': None,
    'last_target_change_ts': 0.0,
    'turbo_boost_used': 1.0,
    'snap_packets_used': 0,
    'cmd_rate': 0.0,
    'vis_mode': 'full',
    'movement_lock_active': False,
    'movement_lock_boost_used': 1.0,
    'locked_frames': 0,
    'y_smooth_active': False,
    'y_axis_locked': False,
    'kill_state': 'TỰ DO',
    'kill_pending_frames': 0,
    'kill_pending_ts': 0.0,
    'kill_confirm_count': 0,
    'target_reason': '-',
    'y_ema_bypass_count': 0,
    'y_follow_boost_count': 0,
    'x_lerp_mult_used': 1.0,
    'center_boost_used': 1.0,
    'high_lia_active': False,
    'czone_used': 'giữa',
    'dynamic_aim_used': 'Đầu',
    'linreg_vx': 0.0,
    'linreg_vy': 0.0,
    'linreg_active': False,
    'fov_edge_active': False,
    'fov_edge_sticky_used': 1.0,
    'fov_edge_turbo_used': 1.0,
    'fov_trigger_active': False,
    'aim_key_gate': False,
    'aim_block_reason': 'không có',
    'fov_trigger_radius_eff': 0.0,
    'far_detect_active': False,
    'hard_sticky_hold_frames': 0,
    'hard_sticky_switch_pending_frames': 0,
    'hard_sticky_center': None,
    'hard_sticky_active': False,
    'monitor_index': int(CFG.get('monitor_index', 0)),
    'monitor_count': len(MONITORS),
    'camera_restart_requested': False,

    'aim_move_detected': False,
    'last_aim_move_ts': 0.0,
    'last_aim_delta': (0, 0),
    'aim_move_count': 0,

    'hold_start_ts': 0.0,
    'hold_active': False,
    'menu_connected': False,
    'menu_flash_until': 0.0,
    'menu_flash_color': '#00ff00',
    'f8_menu_open': False,
    'f12_fully_off': False,
    'hotkey_flash': {},
    'hotkey_flash_until': {},
    'awaiting_hotkey': None,
}

# ==================== ĐIỀU KHIỂN CHUỘT PC TRỰC TIẾP (SENDINPUT) ====================
INPUT_MOUSE = 0
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
ULONG_PTR = ctypes.c_size_t

class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]

class _INPUT_UNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT)]

class INPUT(ctypes.Structure):
    _fields_ = [
        ("type", wintypes.DWORD),
        ("union", _INPUT_UNION),
    ]

_SendInput = ctypes.windll.user32.SendInput
_SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
_SendInput.restype = wintypes.UINT

_cmd_sent_count = 0
_cmd_rate_t0 = time.perf_counter()
_move_lock = threading.Lock()

def _mark_aim_move(mx, my):
    if mx != 0 or my != 0:
        STATE['aim_move_detected'] = True
        STATE['last_aim_move_ts'] = time.perf_counter()
        STATE['last_aim_delta'] = (int(mx), int(my))
        STATE['aim_move_count'] = STATE.get('aim_move_count', 0) + 1

def _pc_send_mouse_move(dx, dy):
    global _cmd_sent_count, _cmd_rate_t0
    if not is_master_enabled():
        return 0, 0
    mx = int(round(dx))
    my = int(round(dy))
    if mx == 0 and my == 0:
        return 0, 0
    inp = INPUT(
        type=INPUT_MOUSE,
        union=_INPUT_UNION(
            mi=MOUSEINPUT(
                dx=mx,
                dy=my,
                mouseData=0,
                dwFlags=MOUSEEVENTF_MOVE,
                time=0,
                dwExtraInfo=0,
            )
        ),
    )
    with _move_lock:
        sent = _SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
    if sent > 0:
        _mark_aim_move(mx, my)
        _cmd_sent_count += 1
        now = time.perf_counter()
        if now - _cmd_rate_t0 >= 1.0:
            STATE['cmd_rate'] = _cmd_sent_count / (now - _cmd_rate_t0)
            _cmd_sent_count = 0
            _cmd_rate_t0 = now
    return mx, my

def _pc_mouse_left(down=True):
    if not is_master_enabled():
        return
    flag = MOUSEEVENTF_LEFTDOWN if down else MOUSEEVENTF_LEFTUP
    inp = INPUT(
        type=INPUT_MOUSE,
        union=_INPUT_UNION(
            mi=MOUSEINPUT(dx=0, dy=0, mouseData=0, dwFlags=flag, time=0, dwExtraInfo=0)
        ),
    )
    with _move_lock:
        _SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))

def try_connect_serial():
    STATE['ser_ok'] = True
    return True

def _start_serial_writer():
    pass

def send_cmd(cmd, priority=False):
    if not is_master_enabled():
        return
    if isinstance(cmd, bytes):
        cmd = cmd.decode(errors="ignore")
    cmd = (cmd or "").strip()
    if not cmd or cmd == "S":
        return
    if cmd == "444,444":
        _pc_mouse_left(True)
        time.sleep(0.005)
        _pc_mouse_left(False)

def send_move(dx, dy, priority=False):
    if not is_master_enabled():
        return 0, 0
    mx = int(round(dx))
    my = int(round(dy))
    if mx == 0 and my == 0:
        return 0, 0
    if abs(mx) <= 127 and abs(my) <= 127:
        return _pc_send_mouse_move(mx, my)
    steps = max(1, int(math.ceil(max(abs(mx), abs(my)) / 127.0)))
    sx = dx / steps
    sy = dy / steps
    sum_x = 0
    sum_y = 0
    for _ in range(steps):
        smx, smy = _pc_send_mouse_move(sx, sy)
        sum_x += smx
        sum_y += smy
    return sum_x, sum_y

def send_snap(dx, dy, max_packets=2000, max_total=500000):
    if not is_master_enabled():
        return 0, 0
    total = math.hypot(dx, dy)
    if total < 0.05:
        return 0, 0
    if total > max_total:
        k = max_total / total
        dx *= k
        dy *= k
        total = max_total

    n = int(math.ceil(total / 127.0))
    n = max(1, min(n, max_packets))
    step_x = dx / n
    step_y = dy / n

    sum_mx = 0
    sum_my = 0
    any_sent = False
    for _ in range(n):
        mx = int(round(step_x))
        my = int(round(step_y))
        if mx == 0 and my == 0:
            if abs(step_x) >= 0.25 or abs(step_y) >= 0.25:
                mx = (1 if step_x > 0 else (-1 if step_x < 0 else 0))
                my = (1 if step_y > 0 else (-1 if step_y < 0 else 0))
            else:
                break
        smx, smy = send_move(mx, my)
        if smx or smy:
            any_sent = True
            sum_mx += smx
            sum_my += smy
    if any_sent:
        STATE['aim_move_detected'] = True
        STATE['last_aim_move_ts'] = time.perf_counter()
        STATE['last_aim_delta'] = (sum_mx, sum_my)
    return sum_mx, sum_my

# ==================== LUỒNG PHÍM & CHUỘT ====================
VK_XBUTTON2 = 0x06
VK_LBUTTON = 0x01
VK_RBUTTON = 0x02
VK_SHIFT = 0x10

VK_NAMES = {
    0x01: 'Chuột Trái', 0x02: 'Chuột Phải', 0x04: 'Chuột Giữa',
    0x05: 'Chuột Phụ 1', 0x06: 'Chuột Phụ 2',
    0x08: 'Backspace', 0x09: 'Tab', 0x0D: 'Enter', 0x1B: 'Esc', 0x20: 'Space',
    0x10: 'Shift', 0x11: 'Ctrl', 0x12: 'Alt',
    0x25: 'Mũi tên Trái', 0x26: 'Mũi tên Lên', 0x27: 'Mũi tên Phải', 0x28: 'Mũi tên Xuống',
    0x2D: 'Insert', 0x2E: 'Delete', 0x24: 'Home', 0x23: 'End',
    0x21: 'PageUp', 0x22: 'PageDown',
    0x30: '0', 0x31: '1', 0x32: '2', 0x33: '3', 0x34: '4',
    0x35: '5', 0x36: '6', 0x37: '7', 0x38: '8', 0x39: '9',
    0x41: 'A', 0x42: 'B', 0x43: 'C', 0x44: 'D', 0x45: 'E', 0x46: 'F',
    0x47: 'G', 0x48: 'H', 0x49: 'I', 0x4A: 'J', 0x4B: 'K', 0x4C: 'L',
    0x4D: 'M', 0x4E: 'N', 0x4F: 'O', 0x50: 'P', 0x51: 'Q', 0x52: 'R',
    0x53: 'S', 0x54: 'T', 0x55: 'U', 0x56: 'V', 0x57: 'W', 0x58: 'X',
    0x59: 'Y', 0x5A: 'Z',
    0x70: 'F1', 0x71: 'F2', 0x72: 'F3', 0x73: 'F4', 0x74: 'F5', 0x75: 'F6',
    0x76: 'F7', 0x77: 'F8', 0x78: 'F9', 0x79: 'F10', 0x7A: 'F11', 0x7B: 'F12',
}

ALL_AIM_KEYS = [(vk, name) for vk, name in VK_NAMES.items()]

def vk_to_name(vk):
    try:
        vk_int = int(vk)
    except Exception:
        return '—'
    return VK_NAMES.get(vk_int, f'Phím_{vk_int:02X}')

def set_custom_aim_key(vk, sync_remote=True):
    try:
        vk_int = int(vk)
    except Exception:
        return False
    if vk_int not in VK_NAMES:
        return False
    name = vk_to_name(vk_int)
    with CFG_LOCK:
        CFG['aim_key_custom_vk'] = vk_int
        CFG['aim_key_custom_name'] = name
        CFG['aim_key_mode'] = 'Tùy chỉnh'
    STATE['aim_key_custom_vk'] = vk_int
    STATE['aim_key_mapping'] = False
    if sync_remote and REMOTE_SYNC_REF is not None:
        REMOTE_SYNC_REF.push_key('aim_key_custom_vk', vk_int)
        REMOTE_SYNC_REF.push_key('aim_key_custom_name', name)
        REMOTE_SYNC_REF.push_key('aim_key_mode', 'Tùy chỉnh')
    if PANEL_REF is not None:
        try:
            PANEL_REF.root.after(0, PANEL_REF._refresh_aim_key_display)
        except Exception:
            pass
    return True

def get_active_aim_key_info():
    with CFG_LOCK:
        vk = int(CFG.get('aim_key_custom_vk', 0x06))
        name = CFG.get('aim_key_custom_name') or vk_to_name(vk)
        mode = CFG.get('aim_key_mode', 'Tùy chỉnh')
    return vk, name, mode

_side_btn_thread_running = False
_fire_thread_running = False
_aim_key_thread_running = False

def _side_button_detect_loop():
    global _side_btn_thread_running
    user32 = ctypes.windll.user32
    GetAsyncKeyState = user32.GetAsyncKeyState
    _side_btn_thread_running = True
    prev = False
    last_change_ts = 0.0

    with CFG_LOCK:
        poll_s = max(0.00001, CFG.get('osks_fire_poll_us', 2) / 1_000_000.0)

    while _side_btn_thread_running and STATE['running']:
        if not is_master_enabled():
            STATE['side_button_active'] = False
            prev = False
            time.sleep(0.02)
            continue
        with CFG_LOCK:
            aim_vk = int(CFG.get('aim_key_custom_vk', VK_XBUTTON2))
        a = GetAsyncKeyState(aim_vk if aim_vk else VK_XBUTTON2)
        pressed = bool((a & 0x8000) != 0)
        if pressed != prev:
            now = time.perf_counter()
            if (now - last_change_ts) >= 0.0001:
                STATE['side_button_active'] = pressed
                prev = pressed
                last_change_ts = now
        time.sleep(poll_s)

def _fire_detect_loop():
    global _fire_thread_running
    user32 = ctypes.windll.user32
    GetAsyncKeyState = user32.GetAsyncKeyState
    _fire_thread_running = True
    prev = False
    last_change_ts = 0.0

    with CFG_LOCK:
        poll_s = max(0.00001, CFG.get('osks_fire_poll_us', 2) / 1_000_000.0)

    while _fire_thread_running and STATE['running']:
        if not is_master_enabled():
            STATE['is_firing'] = False
            prev = False
            time.sleep(0.02)
            continue
        a = GetAsyncKeyState(VK_LBUTTON)
        pressed = bool((a & 0x8000) != 0)
        if pressed != prev:
            now = time.perf_counter()
            if (now - last_change_ts) >= 0.0001:
                STATE['is_firing'] = pressed
                prev = pressed
                last_change_ts = now
        time.sleep(poll_s)

def _aim_key_detect_loop():
    global _aim_key_thread_running
    user32 = ctypes.windll.user32
    GetAsyncKeyState = user32.GetAsyncKeyState
    _aim_key_thread_running = True
    prev_rmb = False
    prev_shift = False

    map_scan_vks = [vk for vk, _ in ALL_AIM_KEYS]
    need_release = False

    while _aim_key_thread_running and STATE['running']:
        if not is_master_enabled():
            STATE['aim_key_gate'] = False
            STATE['aim_key_active'] = False
            STATE['aim_block_reason'] = 'khóa_hoặc_tắt'
            time.sleep(0.02)
            continue

        with CFG_LOCK:
            poll_s = max(0.00001, CFG.get('aim_key_poll_us', 2) / 1_000_000.0)
            enable = bool(CFG.get('aim_key_filter_enable', True))
            mode = CFG.get('aim_key_mode', 'Tùy chỉnh')
            custom_vk = int(CFG.get('aim_key_custom_vk', VK_XBUTTON2))
            mapping = bool(STATE.get('aim_key_mapping', False))

        if mapping:
            if not need_release:
                any_held = False
                for vk in map_scan_vks:
                    if GetAsyncKeyState(vk) & 0x8000:
                        any_held = True
                        break
                if not any_held:
                    need_release = True
                time.sleep(0.01)
                continue

            found_vk = 0
            for vk in map_scan_vks:
                if GetAsyncKeyState(vk) & 0x8000:
                    found_vk = vk
                    break

            if found_vk:
                set_custom_aim_key(found_vk)
                STATE['aim_key_gate'] = bool(GetAsyncKeyState(found_vk) & 0x8000)
                STATE['aim_key_active'] = STATE['aim_key_gate']
                need_release = False
            time.sleep(0.01)
            continue

        need_release = False

        rmb = bool((GetAsyncKeyState(VK_RBUTTON) & 0x8000) != 0)
        shift = bool((GetAsyncKeyState(VK_SHIFT) & 0x8000) != 0)
        side2 = STATE.get('side_button_active', False)
        lmb = STATE.get('is_firing', False)

        if rmb != prev_rmb:
            STATE['rmb_active'] = rmb
            prev_rmb = rmb
        if shift != prev_shift:
            STATE['shift_active'] = shift
            prev_shift = shift

        if not enable:
            STATE['aim_key_gate'] = True
        else:
            if mode in ('None', 'Không giới hạn'):
                gate = True
            elif mode in ('Side2', 'Chuột Phụ 2'):
                gate = side2
            elif mode in ('RMB', 'Chuột Phải'):
                gate = rmb
            elif mode == 'Shift':
                gate = shift
            elif mode in ('LMB', 'Chuột Trái'):
                gate = lmb
            elif mode in ('Side2_or_RMB', 'Chuột Phụ 2 hoặc Chuột Phải'):
                gate = side2 or rmb
            elif mode in ('Side2_or_Shift', 'Chuột Phụ 2 hoặc Shift'):
                gate = side2 or shift
            elif mode in ('Custom', 'Tùy chỉnh'):
                gate = bool(GetAsyncKeyState(custom_vk) & 0x8000) if custom_vk else (side2 or rmb)
            else:
                gate = bool(GetAsyncKeyState(custom_vk) & 0x8000) if custom_vk else side2

            STATE['aim_key_gate'] = gate
            STATE['aim_key_active'] = gate

        time.sleep(poll_s)

def start_side_button_hooks():
    try:
        threading.Thread(target=_side_button_detect_loop, daemon=True).start()
        return True
    except Exception:
        return False

def start_fire_hooks():
    try:
        threading.Thread(target=_fire_detect_loop, daemon=True).start()
        STATE['fire_detect_ok'] = True
        return True
    except Exception:
        return False

def start_aim_key_hooks():
    try:
        threading.Thread(target=_aim_key_detect_loop, daemon=True).start()
        return True
    except Exception:
        return False

# ==================== CHỐNG GIẬT TÂM ====================
_noricoi_running = False

def _noricoi_loop():
    global _noricoi_running
    _noricoi_running = True

    while _noricoi_running and STATE['running']:
        try:
            if not is_master_enabled():
                STATE['noricoi_active'] = False
                STATE['noricoi_tick'] = 0
                time.sleep(0.02)
                continue

            with CFG_LOCK:
                enabled = bool(CFG.get('noricoi_enable', False))
                mode = CFG.get('noricoi_mode', 'Tự động')
                strength = float(CFG.get('noricoi_strength', 1.0))
                base_v = float(CFG.get('noricoi_vertical', 4.0))
                base_h = float(CFG.get('noricoi_horizontal', 0.0))
                tick_ms = int(CFG.get('noricoi_tick_ms', 10))
                ramp = float(CFG.get('noricoi_ramp_up', 0.5))
                max_ticks = int(CFG.get('noricoi_max_ticks', 100))
                auto_trig = bool(CFG.get('noricoi_auto_trigger', True))
                only_aim = bool(CFG.get('noricoi_only_aiming', True))
                reset_rel = bool(CFG.get('noricoi_reset_on_release', True))

            if not enabled:
                STATE['noricoi_active'] = False
                STATE['noricoi_tick'] = 0
                time.sleep(0.05)
                continue

            is_firing = STATE.get('is_firing', False)
            has_target = STATE.get('track_id') is not None

            if mode in ('Manual', 'Thủ công'):
                trigger = True
            else:
                if auto_trig:
                    trigger = is_firing and (not only_aim or has_target)
                else:
                    trigger = is_firing

            if not trigger:
                if reset_rel:
                    STATE['noricoi_active'] = False
                    STATE['noricoi_tick'] = 0
                time.sleep(0.005)
                continue

            if not STATE['noricoi_active']:
                STATE['noricoi_active'] = True
                STATE['noricoi_tick'] = 0

            tick = STATE['noricoi_tick']
            if tick < max_ticks:
                ramp_factor = 1.0 + (tick / max(1, max_ticks)) * ramp
                v = base_v * strength * ramp_factor
                h = base_h * strength * ramp_factor
                mv_y = max(-127, min(127, int(round(v))))
                mv_x = max(-127, min(127, int(round(h))))
                if mv_y != 0 or mv_x != 0:
                    send_move(mv_x, mv_y, priority=True)
                STATE['noricoi_tick'] = tick + 1

            time.sleep(max(0.001, tick_ms / 1000.0))
        except Exception:
            time.sleep(0.05)

def start_noricoi():
    try:
        threading.Thread(target=_noricoi_loop, daemon=True).start()
        return True
    except Exception:
        return False

# ==================== MÔ HÌNH YOLO (NẠP TỪ DỮ LIỆU NHÚNG & XÓA FILE TẠM NGAY) ====================
model = None
_active_is_engine = False

def _try_load_model_from_bytes(data_bytes, suffix, imgsz, use_half):
    if not data_bytes:
        return None, False, 'cpu', False
    is_eng = (suffix == '.engine')
    dev = 'cuda' if torch.cuda.is_available() else 'cpu'
    half_ok = bool(use_half and dev == 'cuda' and not is_eng)
    tmp_path = None
    try:
        fd, tmp_path = tempfile.mkstemp(suffix=suffix)
        os.close(fd)
        with open(tmp_path, "wb") as tf:
            tf.write(data_bytes)
        m = YOLO(tmp_path)
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except Exception:
                pass
    warm = np.zeros((imgsz, imgsz, 3), dtype=np.uint8)
    prec_kwargs = _yolo_precision_kwargs(half_ok, is_eng)
    for _ in range(3):
        m.predict(warm, imgsz=imgsz, device=dev, verbose=False, **prec_kwargs)
    return m, is_eng, dev, half_ok

def load_yolo():
    global model, _active_is_engine, IS_ENGINE_MODEL
    if not YOLO_OK:
        STATE['yolo_ok'] = False
        return False
    try:
        with CFG_LOCK:
            imgsz = int(CFG['yolo_imgsz'])
            use_half = bool(CFG.get('use_half', True))
        imgsz = max(32, ((imgsz + 31) // 32) * 32)

        loaded_m = None
        eng_bytes = get_resource_bytes("AISISEN.engine")
        pt_bytes = get_resource_bytes("AISISEN.pt")

        if eng_bytes is not None:
            try:
                loaded_m, is_eng, dev, half_ok = _try_load_model_from_bytes(eng_bytes, ".engine", imgsz, use_half)
                if loaded_m is not None:
                    _active_is_engine = is_eng
                    IS_ENGINE_MODEL = True
                    STATE['device'] = dev
                    STATE['use_half'] = half_ok
            except Exception as e_eng:
                print(f"[CẢNH BÁO] Không nạp được AISISEN.engine: {e_eng}")

        if loaded_m is None and pt_bytes is not None:
            loaded_m, is_eng, dev, half_ok = _try_load_model_from_bytes(pt_bytes, ".pt", imgsz, use_half)
            if loaded_m is not None:
                _active_is_engine = is_eng
                IS_ENGINE_MODEL = False
                STATE['device'] = dev
                STATE['use_half'] = half_ok

        if loaded_m is None:
            STATE['yolo_ok'] = False
            print("[LỖI] Không tìm thấy dữ liệu model AISISEN.pt")
            return False

        model = loaded_m
        try:
            names = model.names
            nc = getattr(model.model, 'nc', 0) if hasattr(model, 'model') else 0
            STATE['model_names'] = dict(names) if names else {}
            STATE['model_nc'] = int(nc)
        except Exception:
            pass

        STATE['yolo_ok'] = True
        print(f"[THÀNH CÔNG] Đã nạp YOLO | Kích thước ảnh={imgsz} | Thiết bị={STATE['device']}")
        return True
    except Exception as e:
        STATE['yolo_ok'] = False
        print(f"[LỖI] YOLO: {e}")
        return False

def build_classes():
    with CFG_LOCK:
        if not CFG.get('enable_player', True):
            return [CLASS_PLAYER]
        names = STATE.get('model_names', {})
        if names and len(names) > 1:
            cand = [i for i, n in names.items()
                    if any(k in str(n).lower() for k in ['person', 'player', 'ct', 't', 'enemy', 'terrorist', 'counter'])]
            if cand and CLASS_PLAYER in cand and len(cand) <= 4:
                return sorted(set(cand))
        return [CLASS_PLAYER]

def compute_head_ratio(cfg, box_height, box_height_ref=200.0):
    base_pos = cfg.get('aim_position', 'Đầu')
    if base_pos != 'Đầu' or not cfg.get('head_offset_dynamic', True):
        return AIM_RATIOS.get(base_pos, 0.11)
    r_near = float(cfg.get('head_ratio_near', 0.14))
    r_far = float(cfg.get('head_ratio_far', 0.06))
    if box_height_ref <= 0:
        return r_near
    t = min(box_height / box_height_ref, 2.0)
    if t >= 1.0:
        return r_near
    return r_near + (r_far - r_near) * (1.0 - t)

def compute_aim_point(bot, cfg, box_h_smooth=None, override_pos=None):
    x, y, bw, bh = bot['rect']
    bh_use = box_h_smooth if box_h_smooth is not None else float(bh)
    if bot.get('partial') and bot.get('head_anchor'):
        return float(bot['head_anchor'][0]), float(bot['head_anchor'][1])
    ratio = AIM_RATIOS.get(override_pos, compute_head_ratio(cfg, bh_use)) if override_pos is not None else compute_head_ratio(cfg, bh_use)
    return float(x + bw * 0.5), float(y + bh_use * ratio)

def find_all_bots(img, cfg, aim_holding=False):
    if model is None or not STATE.get('yolo_ok', False):
        return [], None
    h, w, _ = img.shape
    cx, cy = w // 2, h // 2
    classes = build_classes()
    prec_kwargs = _yolo_precision_kwargs(STATE.get('use_half', False), _active_is_engine)

    with torch.no_grad():
        results = model.predict(
            source=img, imgsz=cfg['yolo_imgsz'],
            conf=cfg['yolo_conf'], iou=cfg['yolo_iou'],
            classes=classes, device=STATE['device'],
            verbose=False, max_det=30,
            rect=True, augment=False, cache=False,
            **prec_kwargs)

    r = results[0]
    bots = []
    if r.boxes is None or len(r.boxes) == 0:
        return bots, results

    xyxy = r.boxes.xyxy.cpu().numpy()
    confs = r.boxes.conf.cpu().numpy()

    bw = xyxy[:, 2] - xyxy[:, 0]
    bh = xyxy[:, 3] - xyxy[:, 1]
    valid = (bw > 1) & (bh > 1)
    if not valid.any():
        return bots, results

    xyxy = xyxy[valid]; confs = confs[valid]
    bw = bw[valid]; bh = bh[valid]

    px = (xyxy[:, 0] + bw * 0.5)
    py = (xyxy[:, 1] + bh * 0.5)

    pov_r = float(cfg['pov_radius'])
    detect_mult = float(cfg.get('pov_detect_mult', 1.65))
    detect_ys = float(cfg.get('pov_detect_y_scale', 1.25))
    sticky_pad = float(cfg.get('sticky_out_pov_px', 160)) if aim_holding else 0.0

    det_r = pov_r * detect_mult + sticky_pad
    zone_r = pov_r + sticky_pad

    head_ratio_near = float(cfg.get('head_ratio_near', 0.14))
    head_ratio_far = float(cfg.get('head_ratio_far', 0.06))

    for i in range(len(px)):
        b = bh[i]
        if b < 10.0:
            continue

        t = min(b / 200.0, 2.0)
        hr = head_ratio_near if t >= 1.0 else (head_ratio_near + (head_ratio_far - head_ratio_near) * (1.0 - t))

        head_x = px[i]
        head_y = xyxy[i, 1] + b * hr
        cen_x, cen_y = px[i], py[i]

        est_dist = REF_BOX_HEIGHT / max(b, 1.0)
        dist_head = math.hypot(head_x - cx, (head_y - cy) / detect_ys)
        dist_center = math.hypot(cen_x - cx, (cen_y - cy) / detect_ys)

        if dist_head > det_r and dist_center > det_r:
            continue

        if dist_center <= det_r:
            vis_mode = 'full'
            partial = False
            partial_bonus = 0.0
        elif dist_head <= det_r:
            vis_mode = 'head_only'
            partial = True
            partial_bonus = -0.2
        else:
            continue

        pov_dist = min(dist_head, dist_center)
        in_aim_zone = pov_dist <= zone_r

        bots.append({
            'center': (int(px[i]), int(py[i])),
            'rect': (int(xyxy[i, 0]), int(xyxy[i, 1]), int(bw[i]), int(b)),
            'box_top_y': float(xyxy[i, 1]),
            'conf': float(confs[i]),
            'track_id': i,
            'est_distance': est_dist,
            'box_height': b,
            'cls_id': 0,
            'head_anchor': (int(head_x), int(head_y)),
            'face_anchor': (int(head_x), int(head_y)),
            'top_anchor': (int(cen_x), int(xyxy[i, 1])),
            'vis_mode': vis_mode,
            'partial': partial,
            'partial_bonus': partial_bonus,
            'pov_dist': pov_dist,
            'in_aim_zone': in_aim_zone,
        })

    STATE['partial_count'] = sum(1 for b in bots if b['partial'])
    STATE['far_detect_active'] = False
    return bots, results

def compute_gain_turbo(dist, lock_zone, vx, vy, turbo_vel_boost, est_dist=1.0):
    near, far = 340.0, 155.0
    snap = 420
    if dist <= lock_zone:
        base = near
    elif dist >= snap:
        base = far
    else:
        t = (dist - lock_zone) / (snap - lock_zone)
        t = 1.0 - (1.0 - t) ** 3
        base = near + (far - near) * t

    if est_dist > 1.8:
        far_boost = min(1.0 + (est_dist - 1.8) * 0.18, 1.9)
        base *= far_boost

    vel_mag = math.hypot(vx, vy)
    if vel_mag > 1.5:
        vel_bonus = min((vel_mag - 1.5) * 1.95 * turbo_vel_boost, 120.0)
        base += vel_bonus
    return max(130.0, base)

def compute_adaptive_smooth(dist, cfg, pov_r):
    if not cfg.get('adaptive_smooth_enable', True):
        return max(0.35, float(cfg.get('smooth', 0.06)))
    s_near = float(cfg.get('adaptive_smooth_near', 2.10))
    s_far = float(cfg.get('adaptive_smooth_far', 1.25))
    if pov_r <= 1:
        return s_far
    t = min(dist / pov_r, 1.0)
    t = t * t
    return s_near + (s_far - s_near) * t

def dynamic_aim_pos(cfg, target_vel_mag):
    if not cfg.get('dynamic_aim_enable', False):
        return cfg.get('aim_position', 'Đầu'), 'tĩnh'
    vel_thr = float(cfg.get('dynamic_aim_vel_threshold', 8.0))
    fast_pos = cfg.get('dynamic_aim_fast_pos', 'Ngực')
    slow_pos = cfg.get('dynamic_aim_slow_pos', 'Đầu')
    return (fast_pos, 'nhanh') if target_vel_mag > vel_thr else (slow_pos, 'chậm')

class LinRegVelocity:
    def __init__(self, window=3):
        self.hist = deque(maxlen=max(2, int(window)))
        self.last_t = None

    def update(self, x, y, t):
        if self.last_t is not None and abs(t - self.last_t) < 1e-6:
            return
        self.hist.append((x, y, t))
        self.last_t = t

    def get_velocity(self, min_frames=2):
        n = len(self.hist)
        if n < min_frames:
            return None, None
        sum_t = sum(h[2] for h in self.hist)
        sum_x = sum(h[0] for h in self.hist)
        sum_y = sum(h[1] for h in self.hist)
        sum_tt = sum(h[2] ** 2 for h in self.hist)
        sum_tx = sum(h[2] * h[0] for h in self.hist)
        sum_ty = sum(h[2] * h[1] for h in self.hist)
        denom = n * sum_tt - sum_t ** 2
        if abs(denom) < 1e-6:
            return None, None
        vx = (n * sum_tx - sum_t * sum_x) / denom
        vy = (n * sum_ty - sum_t * sum_y) / denom
        return vx, vy

    def clear(self):
        self.hist.clear()
        self.last_t = None

def fov_trigger_check(bot, cfg, cx, cy):
    if not cfg.get('fov_trigger_lock_enable', False):
        return True
    trig_r = float(cfg.get('fov_trigger_radius_px', 85.0))
    trig_ys = float(cfg.get('fov_trigger_y_scale', 1.4))
    if trig_r <= 0:
        return True
    trig_r_eff = trig_r
    if cfg.get('fov_trigger_dist_scale_enable', True):
        box_h = float(bot.get('box_height', 200.0))
        est_dist = REF_BOX_HEIGHT / max(box_h, 1.0)
        dist_scale = max(1.0, min(est_dist, 4.0)) ** float(cfg.get('fov_trigger_dist_scale_pow', 0.6))
        trig_r_eff = trig_r * dist_scale
        STATE['fov_trigger_radius_eff'] = trig_r_eff
    ax, ay = compute_aim_point(bot, cfg)
    dx = cx - ax
    dy = (cy - ay) / max(0.01, trig_ys)
    return (dx * dx + dy * dy) <= (trig_r_eff * trig_r_eff)

def _is_same_target(bot, locked_pos, lost_px):
    if locked_pos is None:
        return False
    bcx, bcy = bot['center']
    return math.hypot(bcx - locked_pos[0], bcy - locked_pos[1]) <= lost_px

def _pick_closest_to_crosshair_v9(bots, cx, cy, pov_r, cfg, box_h_smooth=None, aim_holding=False):
    if not bots:
        return None, float('inf')
    use_aim_point = bool(cfg.get('target_closest_use_aim_point', True))
    max_r = pov_r * (1.55 if aim_holding else 1.05)
    best = None
    best_score = float('inf')
    for b in bots:
        ax, ay = compute_aim_point(b, cfg, box_h_smooth) if use_aim_point else b['center']
        d = math.hypot(ax - cx, ay - cy)
        if d > max_r:
            continue
        score = d * (1.0 + (d / max(pov_r, 1.0)) ** 2)
        if score < best_score:
            best_score = score
            best = b
    return best, best_score

def _pick_by_score(bots, cx, cy, pov_r, locked_pos):
    best, best_s = None, float('inf')
    for b in bots:
        bpx, bpy = b['center']
        d = math.hypot(bpx - cx, bpy - cy)
        s = d / max(pov_r, 1.0) + b.get('partial_bonus', 0.0)
        if _is_same_target(b, locked_pos, 90.0):
            s -= 2.5
        if s < best_s:
            best_s, best = s, b
    return best

def _pick_best(bots, cx, cy, pov_r, cfg, locked_pos, box_h_smooth=None, aim_holding=False):
    if not bots:
        return None, float('inf')
    mode = cfg.get('target_priority_mode', 'Gần tâm nhất')
    if mode in ('closest_crosshair', 'Gần tâm nhất'):
        return _pick_closest_to_crosshair_v9(bots, cx, cy, pov_r, cfg, box_h_smooth, aim_holding=aim_holding)
    best = _pick_by_score(bots, cx, cy, pov_r, locked_pos)
    if best is None:
        return None, float('inf')
    bx, by = best['center']
    return best, math.hypot(bx - cx, by - cy)

def select_target_with_kill_confirm(bots, cx, cy, pov_r, cfg, locked_pos,
                                    kill_state, kill_pending_frames,
                                    kill_pending_ts, is_firing, box_h_smooth=None,
                                    aim_holding=False):
    now = time.time()
    confirm_frames = int(cfg.get('kill_confirm_frames', 2))
    hold_ms = float(cfg.get('kill_confirm_hold_ms', 100))
    lost_px = float(cfg.get('kill_confirm_lost_px', 140 if aim_holding else 100))
    confirm_enable = bool(cfg.get('kill_confirm_enable', True))
    require_fire = bool(cfg.get('kill_confirm_require_fire', True))

    locked_bot = None
    if locked_pos is not None:
        for b in bots:
            if _is_same_target(b, locked_pos, lost_px):
                locked_bot = b
                break

    if not confirm_enable:
        best, _ = _pick_best(bots, cx, cy, pov_r, cfg, locked_pos, box_h_smooth, aim_holding=aim_holding)
        return best, 'TỰ DO', 0, 0.0, 'chọn_tự_do'

    if kill_state in ('ENGAGED', 'ĐANG KHÓA'):
        if locked_bot is not None:
            return locked_bot, 'ĐANG KHÓA', 0, 0.0, 'giữ_mục_tiêu'
        if aim_holding:
            return None, 'ĐANG KHÓA', 0, now, 'giữ_aim'
        if require_fire and is_firing:
            return None, 'CHỜ XÁC NHẬN HẠ', 0, now, 'mất_mục_tiêu_đang_bắn'
        return None, 'CHỜ XÁC NHẬN HẠ', 0, now, 'mất_mục_tiêu_chờ'

    if kill_state in ('KILL_PENDING', 'CHỜ XÁC NHẬN HẠ'):
        elapsed_ms = (now - kill_pending_ts) * 1000.0
        if locked_bot is not None:
            return locked_bot, 'ĐANG KHÓA', 0, 0.0, 'thấy_lại_mục_tiêu'
        if kill_pending_frames >= confirm_frames or elapsed_ms >= hold_ms:
            best, _ = _pick_best(bots, cx, cy, pov_r, cfg, locked_pos, box_h_smooth, aim_holding=aim_holding)
            return best, 'TỰ DO', 0, 0.0, 'đã_xác_nhận_hạ'
        return None, 'CHỜ XÁC NHẬN HẠ', kill_pending_frames + 1, kill_pending_ts, 'đang_chờ_hạ'

    best, _ = _pick_best(bots, cx, cy, pov_r, cfg, locked_pos, box_h_smooth, aim_holding=aim_holding)
    if best is not None:
        return best, 'ĐANG KHÓA', 0, 0.0, 'khóa_mới'
    return None, 'TỰ DO', 0, 0.0, 'không_mục_tiêu'

def select_hard_sticky_target(bots, cx, cy, pov_r, cfg, locked_center, locked_bot_cache,
                              hold_frames, switch_pending_frames, aim_holding=False):
    if not bool(cfg.get('hard_sticky_enable', True)):
        return None, locked_center, None, 0, 0, 'tắt'

    radius = float(cfg.get('hard_sticky_radius_px', 240.0)) * (1.35 if aim_holding else 1.0)
    max_lost = int(cfg.get('hard_sticky_max_lost_frames', 120)) * (3 if aim_holding else 1)
    switch_confirm = int(cfg.get('hard_sticky_switch_confirm_frames', 6)) * (2 if aim_holding else 1)
    switch_dist = float(cfg.get('hard_sticky_switch_center_dist_px', 45.0))

    if locked_center is not None:
        found = None
        best_d = radius
        for b in bots:
            bx, by = b['center']
            d = math.hypot(bx - locked_center[0], by - locked_center[1])
            if d < best_d:
                best_d = d
                found = b
        if found is not None:
            new_center = (
                locked_center[0] * 0.35 + found['center'][0] * 0.65,
                locked_center[1] * 0.35 + found['center'][1] * 0.65,
            )
            return found, new_center, found, 0, 0, 'bám_chặt'
        if hold_frames < max_lost:
            return None, locked_center, locked_bot_cache, hold_frames + 1, 0, 'giữ_khi_mất'
        if not aim_holding:
            locked_center = None
            locked_bot_cache = None
            hold_frames = 0

    if not bots:
        return None, locked_center if aim_holding else None, locked_bot_cache if aim_holding else None, hold_frames, 0, 'không_có_mục_tiêu'

    best_new, _ = _pick_best(bots, cx, cy, pov_r, cfg, locked_center, None, aim_holding=aim_holding)
    if best_new is None:
        return None, locked_center if aim_holding else None, locked_bot_cache if aim_holding else None, hold_frames, 0, 'không_chọn_được'

    if locked_center is not None:
        dist_new_to_lock = math.hypot(best_new['center'][0] - locked_center[0],
                                      best_new['center'][1] - locked_center[1])
        if dist_new_to_lock < switch_dist:
            return None, locked_center, locked_bot_cache, hold_frames, 0, 'giữ_mục_tiêu_cũ'
        switch_pending_frames += 1
        if switch_pending_frames < switch_confirm:
            return None, locked_center, locked_bot_cache, hold_frames, switch_pending_frames, 'chờ_đổi_mục_tiêu'
        if aim_holding:
            return None, locked_center, locked_bot_cache, hold_frames, switch_pending_frames, 'giữ_aim_không_đổi'
        locked_center = None
        locked_bot_cache = None
        hold_frames = 0
        switch_pending_frames = 0

    return best_new, best_new['center'], best_new, 0, 0, 'khóa_mới'

# ==================== CAMERA ====================
class CameraManager:
    def __init__(self):
        self.camera = None
        self.fail_count = 0
        self.last_restart = 0
        self.lock = threading.Lock()
        self._current_monitor = -1
        self._use_fallback = False

    def _get_target_monitor(self):
        with CFG_LOCK:
            idx = int(CFG.get('monitor_index', 0))
        return max(0, min(idx, max(0, len(MONITORS) - 1)))

    def _create_dxcam_with_timeout(self, mon_idx, timeout=2.0):
        if not DXCAM_OK:
            return None
        res = [None]
        err = [None]

        def _init_cam():
            try:
                cam = dxcam.create(output_idx=mon_idx, device_idx=0, output_color="BGRA")
                with CFG_LOCK:
                    target_fps = int(CFG.get('camera_fps', 1000))
                for fps_try in (max(target_fps, 240), 240, 120, 60):
                    try:
                        cam.start(target_fps=fps_try, video_mode=True)
                        break
                    except Exception:
                        continue
                res[0] = cam
            except Exception as e:
                err[0] = e

        th = threading.Thread(target=_init_cam, daemon=True)
        th.start()
        th.join(timeout=timeout)
        if th.is_alive() or err[0] is not None:
            return None
        return res[0]

    def _grab_fallback(self, mon):
        if not PIL_OK or ImageGrab is None:
            return None
        try:
            l = int(mon['left'])
            t = int(mon['top'])
            r = l + int(mon['width'])
            b = t + int(mon['height'])
            im = ImageGrab.grab(bbox=(l, t, r, b), all_screens=True)
            arr = np.array(im)
            if arr.size == 0:
                return None
            return cv2.cvtColor(arr, cv2.COLOR_RGB2BGR)
        except Exception:
            return None

    def _stop(self, cam):
        if cam is None:
            return
        for fn in ("stop", "release"):
            try:
                getattr(cam, fn)()
            except Exception:
                pass

    def _restart_if_needed(self):
        target = self._get_target_monitor()
        need_restart = (self.camera is None and not self._use_fallback) or \
                       (target != self._current_monitor) or \
                       STATE.get('camera_restart_requested', False)
        if not need_restart:
            return
        if self.camera is not None:
            self._stop(self.camera)
            self.camera = None
        STATE['camera_restart_requested'] = False
        self._use_fallback = False

        mon = MONITORS[target] if MONITORS else {'left': 0, 'top': 0, 'width': 1920, 'height': 1080}
        STATE['screen_w'] = mon['width']
        STATE['screen_h'] = mon['height']
        STATE['screen_left'] = mon['left']
        STATE['screen_top'] = mon['top']
        STATE['monitor_index'] = target

        cam = self._create_dxcam_with_timeout(target, timeout=2.0)
        if cam is not None:
            self.camera = cam
            self._current_monitor = target
            self._use_fallback = False
            STATE['camera_ok'] = True
            self.fail_count = 0
        else:
            self.camera = None
            self._current_monitor = target
            self._use_fallback = True
            STATE['camera_ok'] = bool(PIL_OK and ImageGrab is not None)

    def get_frame(self):
        with self.lock:
            now = time.time()
            target = self._get_target_monitor()
            if (self.camera is None and not self._use_fallback and now - self.last_restart >= 0.5) or \
               STATE.get('camera_restart_requested', False) or \
               (target != self._current_monitor and now - self.last_restart >= 0.2):
                self.last_restart = now
                self._restart_if_needed()

            mon = MONITORS[target] if MONITORS else {'left': 0, 'top': 0, 'width': 1920, 'height': 1080}

            if self.camera is not None and not self._use_fallback:
                try:
                    frame = self.camera.get_latest_frame()
                    if frame is not None:
                        self.fail_count = 0
                        return frame
                    self.fail_count += 1
                    if self.fail_count > 120:
                        self._stop(self.camera)
                        self.camera = None
                        self._use_fallback = True
                        self.fail_count = 0
                    return self._grab_fallback(mon)
                except Exception:
                    self.fail_count += 1
                    self._stop(self.camera)
                    self.camera = None
                    self._use_fallback = True
                    return self._grab_fallback(mon)

            return self._grab_fallback(mon)

    def stop(self):
        with self.lock:
            if self.camera is not None:
                self._stop(self.camera)
                self.camera = None
            self._current_monitor = -1
            self._use_fallback = False
            STATE['camera_ok'] = False

# ==================== VÒNG LẶP AIMBOT ====================
def aimbot_loop():
    global model

    try:
        if os.name == 'nt':
            ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x00000080)
    except Exception:
        pass

    try:
        ctypes.WinDLL('winmm').timeBeginPeriod(1)
    except Exception:
        pass

    try_connect_serial()
    _start_serial_writer()
    load_yolo()
    start_fire_hooks()
    start_side_button_hooks()
    start_aim_key_hooks()
    start_noricoi()

    cam_mgr = CameraManager()

    smooth_ax = smooth_ay = 0.0
    has_aim = False; miss = 0
    accum_x = accum_y = 0.0
    in_dz = False
    fps_t0 = time.time(); fps_cnt = 0
    cleanup_counter = 0

    prev_target_center = None
    target_vx = target_vy = 0.0
    smooth_vx = smooth_vy = 0.0
    target_vel_mag_smooth = 0.0

    pre_aim_x = None; pre_aim_y = None
    frame_dt_hist = deque(maxlen=8)
    last_frame_ts = 0.0

    box_h_ema = None
    box_top_y_ema = None
    head_ratio_ema = None
    head_y_ema = None
    y_in_deadband = False
    y_lock_center = None
    y_lock_frames_count = 0
    y_axis_locked = False

    head_y_bypass_count = 0
    box_top_bypass_count = 0

    x_lerp_mult_ema = 1.0
    high_lia_ema = 0.0

    linreg_vel = LinRegVelocity(window=3)

    hs_locked_center = None
    hs_locked_bot_cache = None
    hs_hold_frames = 0
    hs_switch_pending_frames = 0

    prev_custom_gate = False
    prev_aim_holding = False

    if PANEL_REF is not None:
        PANEL_REF.cam_mgr = cam_mgr

    while STATE['running']:
        try:
            if PANEL_REF is not None and PANEL_REF.cam_mgr is None:
                PANEL_REF.cam_mgr = cam_mgr

            if not is_master_enabled():
                has_aim = False
                accum_x = accum_y = 0.0
                in_dz = False
                prev_target_center = None
                smooth_vx = smooth_vy = 0.0
                target_vx = target_vy = 0.0
                target_vel_mag_smooth = 0.0
                pre_aim_x = None
                pre_aim_y = None
                hs_locked_center = None
                hs_locked_bot_cache = None
                hs_hold_frames = 0
                hs_switch_pending_frames = 0
                y_axis_locked = False
                y_in_deadband = False
                y_lock_frames_count = 0
                STATE['track_id'] = None
                STATE['aimlock_active'] = False
                STATE['noricoi_active'] = False
                STATE['current_locked_target'] = None
                STATE['kill_state'] = 'TỰ DO'
                STATE['aim_block_reason'] = 'khóa_hoặc_tắt'
                time.sleep(0.01)
                continue

            cfg = CFG
            spin_active = STATE['spin_active']
            aim_only_when_firing = cfg.get('aim_only_when_firing', True)
            fast_aim_when_firing = cfg.get('fast_aim_when_firing', True)
            aim_key_gate = bool(STATE.get('aim_key_gate', True))
            aim_holding = aim_key_gate

            if prev_aim_holding and not aim_holding:
                hs_locked_center = None
                hs_locked_bot_cache = None
                hs_hold_frames = 0
                hs_switch_pending_frames = 0
                STATE['current_locked_target'] = None
                STATE['kill_state'] = 'TỰ DO'
                has_aim = False
                accum_x = accum_y = 0.0
            prev_aim_holding = aim_holding

            pov_r = float(cfg.get('pov_radius', 85.0))
            osks_enable = cfg.get('osks_enable', True)
            osks_packets = int(cfg.get('osks_packets', 3500))
            osks_max_total = float(cfg.get('osks_max_total', 400000))
            prefire_ms = float(cfg.get('osks_prefire_predict_ms', 4))
            osks_lock_repeat = cfg.get('osks_lock_repeat', True)

            anti_jitter = cfg.get('anti_jitter_enable', True)
            vel_clamp = float(cfg.get('velocity_clamp', 450.0))
            prefire_clamp = float(cfg.get('prefire_clamp_px', 45.0))
            deadband_px = float(cfg.get('deadband_px', 0.02))
            deadzone_px = float(cfg.get('deadzone', 0.35))

            mv_lock_enable = cfg.get('movement_lock_enable', True)
            mv_lock_boost = float(cfg.get('movement_lock_boost', 4.5))
            mv_lock_radius = float(cfg.get('movement_lock_radius', 110.0))
            mv_lock_max_px = float(cfg.get('movement_lock_max_px', 65.0))

            stable_y_enable = cfg.get('stable_y_enable', True)
            y_axis_lock_enable = cfg.get('y_axis_lock_enable', True)
            y_smooth_factor = float(cfg.get('y_smooth_factor', 0.55))
            y_gain_scale = float(cfg.get('y_gain_scale', 1.05))
            y_deadband_enter = float(cfg.get('y_deadband_enter', 1.0))
            y_deadband_exit = float(cfg.get('y_deadband_exit', 3.5))
            y_deadband_px = float(cfg.get('y_deadband_px', 0.5))
            y_head_ema_alpha = float(cfg.get('y_head_ema_alpha', 0.65))
            y_vel_clamp = float(cfg.get('y_vel_clamp', 85.0))
            y_prefire_clamp = float(cfg.get('y_prefire_clamp_px', 8.0))
            box_h_ema_alpha = float(cfg.get('box_h_ema_alpha', 0.65))
            y_anchor_ema_alpha = float(cfg.get('y_anchor_ema_alpha', 0.85))
            y_lock_frames = int(cfg.get('y_lock_frames', 1))
            y_unlock_threshold = float(cfg.get('y_unlock_threshold', 5.0))
            y_no_predict_when_lock = cfg.get('y_no_predict_when_lock', True)

            y_overshoot_guard = bool(cfg.get('y_overshoot_guard', True))
            y_ema_bypass_threshold_px = float(cfg.get('y_ema_bypass_threshold_px', 8.0))
            y_ema_bypass_hold_frames = int(cfg.get('y_ema_bypass_hold_frames', 3))
            y_no_velocity_predict = bool(cfg.get('y_no_velocity_predict', True))
            y_follow_boost_dist = float(cfg.get('y_follow_boost_dist', 18.0))
            y_follow_boost_mult = float(cfg.get('y_follow_boost_mult', 4.5))

            adaptive_x_lerp_enable = bool(cfg.get('adaptive_x_lerp_enable', True))
            x_lerp_near_mult = float(cfg.get('x_lerp_near_mult', 2.10))
            x_lerp_far_mult = float(cfg.get('x_lerp_far_mult', 3.60))
            x_lerp_far_dist_px = float(cfg.get('x_lerp_far_dist_px', 180.0))

            center_boost_enable = bool(cfg.get('center_lia_boost_enable', True))
            center_boost_dist = float(cfg.get('center_lia_boost_dist', 75.0))
            center_boost_mult = float(cfg.get('center_lia_boost_mult', 1.85))

            high_lia_smooth_enable = bool(cfg.get('high_lia_smooth_enable', True))
            high_lia_dy_threshold = float(cfg.get('high_lia_dy_threshold', 60.0))
            high_lia_y_smooth_mult = float(cfg.get('high_lia_y_smooth_mult', 1.05))
            high_lia_x_smooth_mult = float(cfg.get('high_lia_x_smooth_mult', 1.02))

            linreg_vel_enable = bool(cfg.get('linreg_vel_enable', True))
            linreg_window = int(cfg.get('linreg_window', 3))
            linreg_min_frames = int(cfg.get('linreg_min_frames', 2))
            linreg_blend = float(cfg.get('linreg_blend', 0.85))

            if linreg_vel.hist.maxlen != linreg_window:
                linreg_vel = LinRegVelocity(window=linreg_window)

            fov_edge_enable = bool(cfg.get('fov_edge_enable', True))
            fov_edge_threshold = float(cfg.get('fov_edge_threshold', 0.85))
            fov_edge_turbo_mult = float(cfg.get('fov_edge_turbo_mult', 1.65))

            fov_trigger_enable = bool(cfg.get('fov_trigger_lock_enable', False))
            fov_trigger_edge_boost = float(cfg.get('fov_trigger_edge_boost', 1.3))

            far_snap_thr = float(cfg.get('far_snap_px_threshold', 800.0))
            far_snap_pkt_mult = int(cfg.get('far_snap_packet_mult', 2))
            far_snap_max_pkt = int(cfg.get('far_snap_max_packets', 75))

            eye_ratio = float(cfg.get('eye_crop_ratio', 0.65))

            frame = cam_mgr.get_frame()
            if frame is None:
                time.sleep(0.005)
                continue
            full = frame[:, :, :3] if (frame.ndim == 3 and frame.shape[2] == 4) else frame

            H, W = full.shape[:2]
            CX, CY = W // 2, H // 2
            cw, ch = max(1, int(W * eye_ratio)), max(1, int(H * eye_ratio))
            cl, ct = max(0, CX - cw // 2), max(0, CY - ch // 2)
            cw = min(cw, W - cl); ch = min(ch, H - ct)
            crop = full[ct:ct + ch, cl:cl + cw]

            fps_cnt += 1
            now = time.time()
            if now - fps_t0 >= 1.0:
                STATE['fps'] = fps_cnt / (now - fps_t0)
                fps_cnt = 0; fps_t0 = now

            if not STATE['yolo_ok'] or model is None:
                time.sleep(0.01)
                continue

            bots, _ = find_all_bots(crop, cfg, aim_holding=aim_holding)
            h, w, _ = crop.shape
            cx, cy = w // 2, h // 2
            STATE['enemy_count'] = len(bots)

            bots_in_aim_zone = [b for b in bots if b.get('in_aim_zone', False)]
            STATE['aim_zone_count'] = len(bots_in_aim_zone)

            frame_now = time.time()
            if last_frame_ts > 0:
                frame_dt_hist.append(frame_now - last_frame_ts)
            last_frame_ts = frame_now

            if prev_target_center is not None and linreg_vel_enable:
                linreg_vel.update(prev_target_center[0], prev_target_center[1], frame_now)

            curr_locked = STATE.get('current_locked_target')
            kill_state = STATE.get('kill_state', 'TỰ DO')
            kill_pending_frames = STATE.get('kill_pending_frames', 0)
            kill_pending_ts = STATE.get('kill_pending_ts', 0.0)
            is_firing_now = STATE.get('is_firing', False) or aim_key_gate

            hs_bot, hs_locked_center, hs_locked_bot_cache, hs_hold_frames, hs_switch_pending_frames, hs_reason = \
                select_hard_sticky_target(
                    bots_in_aim_zone, cx, cy, pov_r, cfg,
                    hs_locked_center, hs_locked_bot_cache,
                    hs_hold_frames, hs_switch_pending_frames,
                    aim_holding=aim_holding
                )

            STATE['hard_sticky_center'] = hs_locked_center
            STATE['hard_sticky_hold_frames'] = hs_hold_frames
            STATE['hard_sticky_switch_pending_frames'] = hs_switch_pending_frames
            STATE['hard_sticky_active'] = (hs_reason in ('bám_chặt', 'giữ_khi_mất', 'giữ_mục_tiêu_cũ', 'giữ_aim_không_đổi'))

            if hs_bot is not None:
                best_bot = hs_bot
                new_kill_state = 'ĐANG KHÓA'
                new_pending_frames = 0
                new_pending_ts = 0.0
                reason = hs_reason
            else:
                if hs_reason in ('giữ_khi_mất', 'giữ_mục_tiêu_cũ', 'chờ_đổi_mục_tiêu', 'giữ_aim_không_đổi'):
                    best_bot = hs_locked_bot_cache if aim_holding else None
                    new_kill_state = 'ĐANG KHÓA'
                    new_pending_frames = 0
                    new_pending_ts = 0.0
                    reason = hs_reason
                else:
                    best_bot, new_kill_state, new_pending_frames, new_pending_ts, reason = \
                        select_target_with_kill_confirm(
                            bots_in_aim_zone, cx, cy, pov_r, cfg, curr_locked,
                            kill_state, kill_pending_frames, kill_pending_ts,
                            is_firing_now, box_h_smooth=box_h_ema,
                            aim_holding=aim_holding
                        )
                    if best_bot is not None:
                        hs_locked_center = best_bot['center']
                        hs_locked_bot_cache = best_bot
                        hs_hold_frames = 0
                        hs_switch_pending_frames = 0

            STATE['kill_state'] = new_kill_state
            STATE['kill_pending_frames'] = new_pending_frames
            STATE['kill_pending_ts'] = new_pending_ts
            STATE['target_reason'] = reason

            if reason == 'đã_xác_nhận_hạ':
                STATE['kill_confirm_count'] += 1

            fov_trigger_ok = fov_trigger_check(best_bot, cfg, cx, cy) if (fov_trigger_enable and best_bot is not None) else True
            STATE['fov_trigger_active'] = fov_trigger_ok

            best_score = 0.0
            if best_bot is not None:
                switched = (curr_locked is None or
                            math.hypot(best_bot['center'][0] - curr_locked[0],
                                       best_bot['center'][1] - curr_locked[1]) > 60.0)
                if switched and not aim_holding:
                    STATE['current_locked_target'] = best_bot['center']
                    STATE['last_target_change_ts'] = time.time() * 1000.0
                    STATE['switch_count'] += 1
                    if cfg.get('switch_vel_reset', True):
                        smooth_vx = smooth_vy = 0.0
                        prev_target_center = None
                        box_h_ema = None
                        box_top_y_ema = None
                        head_ratio_ema = None
                        head_y_ema = None
                        y_in_deadband = False
                        y_lock_center = None
                        y_lock_frames_count = 0
                        y_axis_locked = False
                        head_y_bypass_count = 0
                        box_top_bypass_count = 0
                        high_lia_ema = 0.0
                        linreg_vel.clear()
                        target_vel_mag_smooth = 0.0
                STATE['current_locked_target'] = best_bot['center']
            else:
                if new_kill_state == 'TỰ DO' and not aim_holding:
                    STATE['current_locked_target'] = None
                    hs_locked_center = None
                    hs_locked_bot_cache = None

            best_rect = None
            dyn_pos = cfg.get('aim_position', 'Đầu')

            if best_bot:
                best_rect = best_bot['rect']
                tx, ty = best_bot['center']
                x, y, bw, bh = best_rect
                box_top_y_raw = best_bot.get('box_top_y', float(y))

                if stable_y_enable:
                    box_h_ema = float(bh) if box_h_ema is None else (box_h_ema * (1.0 - box_h_ema_alpha) + float(bh) * box_h_ema_alpha)
                    bh_smooth = box_h_ema
                else:
                    bh_smooth = float(bh)

                linreg_vx_now, linreg_vy_now = 0.0, 0.0
                linreg_active = False
                if linreg_vel_enable:
                    lvx, lvy = linreg_vel.get_velocity(min_frames=linreg_min_frames)
                    if lvx is not None:
                        linreg_vx_now, linreg_vy_now = lvx, lvy
                        linreg_active = True

                if prev_target_center is not None:
                    dvx = tx - prev_target_center[0]
                    dvy = ty - prev_target_center[1]
                    if anti_jitter:
                        if abs(dvx) < 0.02: dvx = 0
                        if abs(dvy) < 0.02: dvy = 0
                        dvx = max(-vel_clamp, min(vel_clamp, dvx))
                        y_vc = y_vel_clamp if stable_y_enable else vel_clamp
                        dvy = max(-y_vc, min(y_vc, dvy))
                    vs = max(0.0, min(1.0, cfg.get('velocity_smooth', 0.92)))
                    smooth_vx = smooth_vx * (1 - vs) + dvx * vs
                    smooth_vy = smooth_vy * (1 - vs) + dvy * vs
                else:
                    smooth_vx = smooth_vy = 0.0

                if linreg_vel_enable and linreg_active:
                    bx_vx = smooth_vx * (1.0 - linreg_blend) + linreg_vx_now * linreg_blend
                    bx_vy = smooth_vy * (1.0 - linreg_blend) + linreg_vy_now * linreg_blend
                    target_vx = max(-vel_clamp, min(vel_clamp, bx_vx))
                    y_vc_t = y_vel_clamp if stable_y_enable else vel_clamp
                    target_vy = max(-y_vc_t, min(y_vc_t, bx_vy))
                    STATE['linreg_active'] = True
                else:
                    target_vx, target_vy = smooth_vx, smooth_vy
                    STATE['linreg_active'] = False

                STATE['linreg_vx'] = linreg_vx_now
                STATE['linreg_vy'] = linreg_vy_now
                prev_target_center = (tx, ty)

                vel_mag_raw = math.hypot(target_vx, target_vy)
                target_vel_mag_smooth = target_vel_mag_smooth * 0.65 + vel_mag_raw * 0.35

                vp = float(cfg.get('velocity_predict', 1.05))
                pred_tx = tx + target_vx * vp
                x_s = float(cfg.get('aim_x_shift', 0.0))
                y_s = float(cfg.get('aim_y_shift', 0.0))

                dyn_pos, _ = dynamic_aim_pos(cfg, target_vel_mag_smooth)
                STATE['dynamic_aim_used'] = dyn_pos

                if best_bot.get('partial') and best_bot.get('head_anchor'):
                    hx, hy = best_bot['head_anchor']
                    hy_raw = float(hy)
                    if stable_y_enable:
                        if head_y_ema is None:
                            head_y_ema = hy_raw
                            head_y_bypass_count = 0
                        else:
                            dy_box = abs(hy_raw - head_y_ema)
                            if y_overshoot_guard and dy_box > y_ema_bypass_threshold_px:
                                head_y_ema = hy_raw
                                head_y_bypass_count = y_ema_bypass_hold_frames
                                STATE['y_ema_bypass_count'] += 1
                            elif y_overshoot_guard and head_y_bypass_count > 0:
                                head_y_ema = hy_raw
                                head_y_bypass_count -= 1
                            else:
                                head_y_ema = head_y_ema * (1.0 - y_anchor_ema_alpha) + hy_raw * y_anchor_ema_alpha
                        hy_use = head_y_ema
                    else:
                        hy_use = hy_raw

                    aim_x_anchor = float(hx) + target_vx * vp + x_s
                    aim_y_anchor = (hy_use + y_s) if ((y_axis_locked and y_no_predict_when_lock) or y_no_velocity_predict) else (hy_use + target_vy * vp * 0.35 + y_s)
                    STATE['vis_mode'] = 'head_only'
                else:
                    ratio_raw = AIM_RATIOS.get(dyn_pos, compute_head_ratio(cfg, bh_smooth))
                    if stable_y_enable:
                        head_ratio_ema = ratio_raw if head_ratio_ema is None else (head_ratio_ema * (1.0 - y_head_ema_alpha) + ratio_raw * y_head_ema_alpha)
                        ratio = head_ratio_ema
                    else:
                        ratio = ratio_raw

                    if stable_y_enable:
                        if box_top_y_ema is None:
                            box_top_y_ema = box_top_y_raw
                            box_top_bypass_count = 0
                        else:
                            dy_box = abs(box_top_y_raw - box_top_y_ema)
                            if y_overshoot_guard and dy_box > y_ema_bypass_threshold_px:
                                box_top_y_ema = box_top_y_raw
                                box_top_bypass_count = y_ema_bypass_hold_frames
                                STATE['y_ema_bypass_count'] += 1
                            elif y_overshoot_guard and box_top_bypass_count > 0:
                                box_top_y_ema = box_top_y_raw
                                box_top_bypass_count -= 1
                            else:
                                box_top_y_ema = box_top_y_ema * (1.0 - box_h_ema_alpha) + box_top_y_raw * box_h_ema_alpha
                        y_top_use = box_top_y_ema
                    else:
                        y_top_use = box_top_y_raw

                    aim_x_anchor = pred_tx + x_s
                    y_anchor_base = y_top_use + bh_smooth * ratio
                    aim_y_anchor = (y_anchor_base + y_s) if ((y_axis_locked and y_no_predict_when_lock) or y_no_velocity_predict) else (y_anchor_base + target_vy * vp * 0.35 + y_s)
                    STATE['vis_mode'] = 'full'

                avg_dt = (sum(frame_dt_hist) / len(frame_dt_hist)) if frame_dt_hist else (1.0 / 240.0)
                lead_s = (prefire_ms / 1000.0) + avg_dt * 1.0

                off_x = target_vx * lead_s * vp
                off_y = 0.0 if (y_no_velocity_predict and stable_y_enable) else (target_vy * lead_s * vp * 0.35)
                if anti_jitter:
                    off_x = max(-prefire_clamp, min(prefire_clamp, off_x))
                    y_pc = y_prefire_clamp if stable_y_enable else prefire_clamp
                    off_y = max(-y_pc, min(y_pc, off_y))

                if y_axis_locked and y_no_predict_when_lock:
                    off_y = 0.0

                pre_aim_x = aim_x_anchor + off_x
                pre_aim_y = aim_y_anchor + off_y
                STATE['pre_aim_x'] = pre_aim_x
                STATE['pre_aim_y'] = pre_aim_y

                dist_raw = math.hypot(aim_x_anchor - cx, aim_y_anchor - cy)
                sm = compute_adaptive_smooth(dist_raw, cfg, pov_r)
                STATE['smooth_used'] = sm
                lerp = 1.0 / max(sm, 0.01)

                if adaptive_x_lerp_enable:
                    t_x = min(dist_raw / max(x_lerp_far_dist_px, 1.0), 1.0)
                    t_x = t_x * t_x
                    x_mult_target = x_lerp_near_mult + (x_lerp_far_mult - x_lerp_near_mult) * t_x
                    x_lerp_mult_ema = x_lerp_mult_ema * 0.65 + x_mult_target * 0.35
                    lerp_x = min(1.0, lerp * x_lerp_mult_ema)
                    STATE['x_lerp_mult_used'] = x_lerp_mult_ema
                else:
                    lerp_x = lerp
                    STATE['x_lerp_mult_used'] = 1.0

                lerp_y = (lerp * y_smooth_factor) if stable_y_enable else lerp

                dy_raw_abs = abs(aim_y_anchor - cy)
                if high_lia_smooth_enable and dy_raw_abs > high_lia_dy_threshold:
                    lerp_x = lerp_x / high_lia_x_smooth_mult
                    if not y_axis_locked:
                        lerp_y = lerp_y * high_lia_y_smooth_mult
                    high_lia_ema = min(1.0, high_lia_ema * 0.8 + 1.0 * 0.2)
                    STATE['high_lia_active'] = True
                else:
                    high_lia_ema = high_lia_ema * 0.8
                    STATE['high_lia_active'] = high_lia_ema > 0.3

                raw_ax = float(aim_x_anchor)
                raw_ay = float(aim_y_anchor)

                if not has_aim:
                    smooth_ax, smooth_ay = raw_ax, raw_ay
                else:
                    smooth_ax += (raw_ax - smooth_ax) * lerp_x
                    if not y_axis_locked:
                        dy_err = abs(raw_ay - smooth_ay)
                        if stable_y_enable and dy_err > y_follow_boost_dist:
                            boost = min(y_follow_boost_mult, 1.0 + (dy_err - y_follow_boost_dist) / max(y_follow_boost_dist, 1.0))
                            lerp_y_eff = min(1.0, lerp_y * boost)
                            STATE['y_follow_boost_count'] += 1
                        else:
                            lerp_y_eff = lerp_y
                        smooth_ay += (raw_ay - smooth_ay) * lerp_y_eff

                has_aim = True; miss = 0
                STATE['track_id'] = best_bot['track_id']
                STATE['est_distance'] = best_bot['est_distance']
                STATE['box_height'] = best_bot['box_height']
                STATE['score'] = best_score
                STATE['target_class'] = dyn_pos
            else:
                miss += 1
                if miss > 1 and not aim_holding and new_kill_state == 'TỰ DO':
                    has_aim = False
                    accum_x = accum_y = 0.0
                    in_dz = False
                    prev_target_center = None
                    smooth_vx = smooth_vy = 0.0
                    pre_aim_x = None; pre_aim_y = None
                    STATE['current_locked_target'] = None
                    frame_dt_hist.clear()
                    target_vx = target_vy = 0.0
                    target_vel_mag_smooth = 0.0
                    STATE['vis_mode'] = 'full'
                    STATE['locked_frames'] = 0
                    box_h_ema = box_top_y_ema = head_ratio_ema = head_y_ema = None
                    y_in_deadband = False
                    y_lock_center = None
                    y_lock_frames_count = 0
                    y_axis_locked = False
                    head_y_bypass_count = box_top_bypass_count = 0
                    x_lerp_mult_ema = 1.0
                    high_lia_ema = 0.0
                    linreg_vel.clear()
                STATE['track_id'] = None

            if best_bot is not None:
                STATE['locked_frames'] += 1
            elif not aim_holding:
                STATE['locked_frames'] = 0

            cleanup_counter += 1
            if cleanup_counter >= 500:
                cleanup_counter = 0
                gc.collect()

            if spin_active:
                send_move(40, 0)
                time.sleep(0.001)
                continue

            can_aim = True
            block_reason = 'không có'
            eff_pov_r = pov_r * (1.55 if aim_holding else 1.1)

            if best_bot is not None:
                bx_c = best_bot['rect'][0] + best_bot['rect'][2] / 2
                by_c = best_bot['rect'][1] + best_bot['rect'][3] / 2
                if math.hypot(bx_c - cx, by_c - cy) > eff_pov_r:
                    can_aim = False
                    block_reason = 'ngoài vùng aim'

            if aim_only_when_firing and not aim_key_gate:
                can_aim = False
                block_reason = 'chỉ aim khi giữ phím aim'

            if not aim_key_gate:
                can_aim = False
                block_reason = 'khóa phím aim'
            if fov_trigger_enable and not fov_trigger_ok:
                can_aim = False
                block_reason = 'ngoài vùng kích hoạt'
            if best_bot is None:
                block_reason = 'không có mục tiêu'
            STATE['aim_block_reason'] = block_reason

            just_started_aim_key = (aim_key_gate and not prev_custom_gate)
            prev_custom_gate = aim_key_gate

            frame_dx_sent = 0
            frame_dy_sent = 0

            speed_val = max(0.05, min(100.0, float(cfg.get('aim_speed', 5.0))))
            speed_mult = (speed_val / 5.0) if speed_val <= 5.0 else (1.0 + ((speed_val - 5.0) / 5.0) ** 1.35)

            if just_started_aim_key and osks_enable and best_bot is not None and cfg['in_game'] and speed_val >= 1.0:
                x_s = float(cfg.get('aim_x_shift', 0.0))
                y_s = float(cfg.get('aim_y_shift', 0.0))
                if pre_aim_x is not None:
                    snap_x, snap_y = pre_aim_x, pre_aim_y
                elif best_bot.get('partial') and best_bot.get('head_anchor'):
                    hx, hy = best_bot['head_anchor']
                    snap_x, snap_y = float(hx + x_s), float(hy + y_s)
                else:
                    tx, _ = best_bot['center']
                    x, y, _, bh = best_bot['rect']
                    ratio = AIM_RATIOS.get(dyn_pos, compute_head_ratio(cfg, bh))
                    snap_x, snap_y = float(tx + x_s), float(y + bh * ratio + y_s)

                snap_dx = snap_x - cx
                snap_dy = snap_y - cy
                snap_dist = math.hypot(snap_dx, snap_dy)

                osks_pkt_use = max(1, int(osks_packets * speed_mult))
                osks_total_use = osks_max_total * speed_mult
                if snap_dist > far_snap_thr:
                    osks_pkt_use = min(osks_pkt_use * far_snap_pkt_mult, far_snap_max_pkt * 100)
                    osks_total_use = min(osks_total_use * 1.5, 5000000)

                if snap_dist > 0.02:
                    smx, smy = send_snap(snap_dx, snap_dy, max_packets=osks_pkt_use, max_total=osks_total_use)
                    STATE['snap_count'] += 1
                    frame_dx_sent += smx
                    frame_dy_sent += smy
                    smooth_ax, smooth_ay = snap_x, snap_y
                    accum_x = accum_y = 0.0
                    y_axis_locked = False
                    y_lock_frames_count = 0
                    y_lock_center = None

            if cfg['in_game'] and has_aim and best_rect and can_aim:
                fast_aim_trigger = aim_key_gate
                vp = float(cfg.get('velocity_predict', 1.05))
                x_s = float(cfg.get('aim_x_shift', 0.0))
                y_s = float(cfg.get('aim_y_shift', 0.0))

                if best_bot.get('partial') and best_bot.get('head_anchor'):
                    hx, hy = best_bot['head_anchor']
                    raw_tx = float(hx + x_s) + target_vx * vp
                    raw_ty = float(hy + y_s)
                else:
                    tx, _ = best_bot['center']
                    x, y, _, bh = best_bot['rect']
                    bh_s = box_h_ema if box_h_ema is not None else float(bh)
                    ratio = head_ratio_ema if (stable_y_enable and head_ratio_ema is not None) else AIM_RATIOS.get(dyn_pos, compute_head_ratio(cfg, bh_s))
                    y_top_s = box_top_y_ema if box_top_y_ema is not None else float(y)
                    raw_tx = float(tx + target_vx * vp + x_s)
                    raw_ty = float(y_top_s + bh_s * ratio + y_s)

                if fast_aim_trigger and fast_aim_when_firing:
                    if pre_aim_x is not None and osks_lock_repeat:
                        raw_tx, raw_ty = pre_aim_x, pre_aim_y
                    blend_fast = min(1.0, speed_val / 20.0)
                    aim_x_now = cx + (raw_tx - cx) * blend_fast
                    aim_y_now = cy + (raw_ty - cy) * blend_fast
                else:
                    aim_x_now = smooth_ax
                    aim_y_now = smooth_ay

                dx = aim_x_now - cx
                dy = aim_y_now - cy
                dist = math.hypot(dx, dy)
                y_abs = abs(dy)

                if stable_y_enable:
                    if y_in_deadband and y_abs > y_deadband_exit:
                        y_in_deadband = False
                    elif not y_in_deadband and y_abs < y_deadband_enter:
                        y_in_deadband = True
                        y_lock_center = dy
                else:
                    y_in_deadband = False

                if stable_y_enable and y_axis_lock_enable:
                    if y_in_deadband:
                        y_lock_frames_count += 1
                        if y_lock_frames_count >= y_lock_frames and not y_axis_locked:
                            y_axis_locked = True
                            y_lock_center = dy
                    elif y_axis_locked and y_abs > y_unlock_threshold:
                        y_axis_locked = False
                        y_lock_frames_count = 0
                else:
                    y_axis_locked = False
                    y_lock_frames_count = 0

                STATE['y_axis_locked'] = y_axis_locked
                STATE['y_smooth_active'] = y_in_deadband

                if dist <= eff_pov_r:
                    aimlock_px = float(cfg.get('turbo_aimlock_px', 950))
                    max_step_far = float(cfg.get('turbo_max_step_far', 35000))
                    vel_boost = float(cfg.get('turbo_vel_boost', 115.0))
                    micro_lock_px = float(cfg.get('micro_lock_px', 0.8))

                    aimlock_on = (dist <= aimlock_px)
                    STATE['aimlock_active'] = aimlock_on

                    mv_lock_boost_used = 1.0
                    STATE['movement_lock_active'] = False
                    if (mv_lock_enable and aimlock_on and STATE['locked_frames'] >= 2
                            and dist <= mv_lock_radius and dist > micro_lock_px):
                        mv_lock_boost_used = mv_lock_boost
                        STATE['movement_lock_active'] = True
                    STATE['movement_lock_boost_used'] = mv_lock_boost_used

                    dz_enter = deadzone_px * 0.5
                    dz_exit = deadzone_px * 1.2
                    if dist <= dz_enter:
                        in_dz = True
                    elif dist >= dz_exit:
                        in_dz = False

                    micro_lock_on = (dist <= micro_lock_px) and anti_jitter

                    if not (in_dz or micro_lock_on):
                        est_d = best_bot.get('est_distance', 1.0) if best_bot else 1.0
                        gain = compute_gain_turbo(dist, cfg['lock_zone'], target_vx, target_vy, vel_boost, est_dist=est_d) * speed_mult

                        if fov_edge_enable and dist > pov_r * fov_edge_threshold:
                            gain *= fov_edge_turbo_mult
                            STATE['fov_edge_active'] = True
                        else:
                            STATE['fov_edge_active'] = False

                        if center_boost_enable and dist <= center_boost_dist and dist > micro_lock_px:
                            gain *= center_boost_mult
                            STATE['center_boost_used'] = center_boost_mult
                        else:
                            STATE['center_boost_used'] = 1.0

                        if fov_trigger_enable and fov_trigger_ok:
                            gain *= fov_trigger_edge_boost

                        gain *= mv_lock_boost_used
                        if mv_lock_boost_used > 1.0:
                            max_lock_px = mv_lock_max_px * mv_lock_boost_used
                            if gain * dist > max_lock_px:
                                gain = max_lock_px / max(dist, 0.01)
                        STATE['turbo_boost_used'] = gain

                        skip_frame = False
                        if fast_aim_trigger and fast_aim_when_firing:
                            max_fast_px = float(cfg.get('max_px_per_frame', 18000)) * max(0.05, speed_mult)
                            step_fast = math.hypot(dx, dy)
                            k_f = (max_fast_px / step_fast) if (step_fast > max_fast_px and step_fast > 0) else 1.0
                            mx_f = dx * k_f * speed_mult
                            my_f = 0.0 if (stable_y_enable and (y_axis_locked or y_in_deadband)) else dy * k_f * y_gain_scale * speed_mult
                        else:
                            if anti_jitter and dist <= deadband_px and dist > micro_lock_px:
                                accum_x = accum_y = 0.0
                                STATE['jitter_skip_count'] += 1
                                skip_frame = True
                            else:
                                mx_f = dx * gain + accum_x
                                abs_dy = abs(dy)
                                if stable_y_enable:
                                    if y_axis_locked or y_in_deadband:
                                        my_f = 0.0
                                        accum_y = 0.0
                                    else:
                                        y_gain = gain * y_gain_scale * (max(0.45, abs_dy / 40.0) if abs_dy < 40.0 else 1.0)
                                        my_f = dy * y_gain + accum_y
                                        if abs_dy < y_deadband_px * 3.0:
                                            accum_y = 0.0
                                        max_my = (abs_dy + 0.5) * max(1.0, speed_mult)
                                        if abs(my_f) > max_my:
                                            my_f = max_my if my_f > 0 else -max_my
                                else:
                                    my_f = dy * gain + accum_y

                        if not skip_frame:
                            if dist > 2500.0:
                                step = math.hypot(mx_f, my_f)
                                if step > max_step_far * max(1.0, speed_mult):
                                    k = (max_step_far * max(1.0, speed_mult)) / step
                                    mx_f *= k; my_f *= k

                            total_step = math.hypot(mx_f, my_f)
                            max_px_frame = float(cfg.get('max_px_per_frame', 18000)) * max(0.05, speed_mult)
                            if total_step > max_px_frame and total_step > 0:
                                k = max_px_frame / total_step
                                mx_f *= k; my_f *= k
                                total_step = max_px_frame

                            if total_step > 127.0:
                                max_pkt = max(1, int(cfg.get('max_packets_per_frame', 65) * max(0.1, speed_mult)))
                                if dist > far_snap_thr:
                                    max_pkt = min(max_pkt * far_snap_pkt_mult, far_snap_max_pkt * 50)
                                n_pkt = min(int(math.ceil(total_step / 127.0)), max_pkt)
                                step_x = mx_f / n_pkt
                                step_y = my_f / n_pkt
                                for _ in range(n_pkt):
                                    smx, smy = send_move(step_x, step_y)
                                    frame_dx_sent += smx; frame_dy_sent += smy
                            else:
                                smx, smy = send_move(mx_f, my_f)
                                frame_dx_sent += smx; frame_dy_sent += smy

                            if frame_dx_sent != 0 or frame_dy_sent != 0:
                                if abs(mx_f) > 2.0 and not y_axis_locked:
                                    accum_x = 0.0
                                if abs(my_f) > 2.0 and not y_in_deadband:
                                    accum_y = 0.0
                                smooth_ax += (aim_x_now - smooth_ax) * 0.5
                                smooth_ay += (aim_y_now - smooth_ay) * 0.5

            if frame_dx_sent != 0 or frame_dy_sent != 0:
                STATE['shot_count'] += 1

            time.sleep(cfg.get('loop_sleep', 0.0))

        except Exception:
            time.sleep(0.01)
            continue

    cam_mgr.stop()
    STATE['camera_ok'] = False
    try:
        ctypes.WinDLL('winmm').timeEndPeriod(1)
    except Exception:
        pass

# ==================== ĐỒNG BỘ REMOTE QUA SERVER ONLINE ====================
REMOTE_SYNC_KEYS = [
    "master_enable",
    "aim_key_custom_vk",
    "aim_key_custom_name",
    "aim_key_mode",
    "aim_position",
    "pov_radius",
    "pov_detect_mult",
    "pov_detect_y_scale",
    "sticky_out_pov_px",
    "eye_crop_ratio",
    "yolo_conf",
    "yolo_iou",
    "aim_speed",
    "smooth",
    "deadzone",
    "lock_zone",
    "velocity_predict",
    "y_gain_scale",
    "y_smooth_factor",
    "aim_only_when_firing",
    "fast_aim_when_firing",
    "y_axis_lock_enable",
    "stable_y_enable",
    "anti_jitter_enable",
    "hard_sticky_enable",
    "osks_enable",
    "noricoi_enable",
]

class RemoteServerClient:
    def __init__(self):
        self.sid = uuid.uuid4().hex[:10]
        self.tok = secrets.token_urlsafe(12)
        self.lock = threading.Lock()
        self.pending_push = {}
        self.last_remote_cfg = {}

    def _get_cfg_snapshot(self):
        with CFG_LOCK:
            return {k: CFG[k] for k in REMOTE_SYNC_KEYS if k in CFG}

    def push_key(self, key, val):
        if key not in REMOTE_SYNC_KEYS:
            return
        with self.lock:
            self.pending_push[key] = val

    def register_session_with_verify(self, verify_res):
        with self.lock:
            if verify_res.get("remote_sid"):
                self.sid = str(verify_res["remote_sid"])
            if verify_res.get("remote_tok"):
                self.tok = str(verify_res["remote_tok"])
            rem_cfg = verify_res.get("config")
            if isinstance(rem_cfg, dict):
                self.last_remote_cfg = dict(rem_cfg)

    def _apply_remote_cfg_if_changed(self, rem_cfg):
        if not isinstance(rem_cfg, dict):
            return
        changed = False
        with self.lock:
            for k, rv in rem_cfg.items():
                if k not in REMOTE_SYNC_KEYS:
                    continue
                if k in self.pending_push:
                    continue
                prev_rv = self.last_remote_cfg.get(k)
                if prev_rv != rv:
                    with CFG_LOCK:
                        cur = CFG.get(k)
                        if isinstance(cur, bool):
                            CFG[k] = bool(rv)
                        elif isinstance(cur, int) and not isinstance(cur, bool):
                            CFG[k] = int(float(rv))
                        elif isinstance(cur, float):
                            CFG[k] = float(rv)
                        else:
                            CFG[k] = rv
                        if k == "aim_key_custom_vk":
                            vk_i = int(CFG["aim_key_custom_vk"])
                            CFG["aim_key_custom_name"] = vk_to_name(vk_i)
                            CFG["aim_key_mode"] = "Tùy chỉnh"
                            STATE["aim_key_custom_vk"] = vk_i
                    changed = True
            self.last_remote_cfg = dict(rem_cfg)

        action = rem_cfg.get("_action")
        if action == "save":
            save_config()
        elif action == "reset":
            reset_config_to_default()
            if PANEL_REF is not None:
                try:
                    PANEL_REF.root.after(0, PANEL_REF._sync_menu_from_cfg)
                except Exception:
                    pass

        if changed:
            save_config()
            if PANEL_REF is not None:
                try:
                    PANEL_REF.root.after(0, PANEL_REF._sync_menu_from_cfg)
                except Exception:
                    pass

    def flush_pending_and_pull(self):
        if not is_key_authenticated():
            return
        with self.lock:
            sid = self.sid
            tok = self.tok
            to_push = dict(self.pending_push)
            self.pending_push.clear()

        for k, v in to_push.items():
            try:
                q = (
                    f"{KEY_SERVER_URL}/api/remote/set?"
                    f"sid={urllib.parse.quote(sid)}&tok={urllib.parse.quote(tok)}"
                    f"&key={urllib.parse.quote(k)}&val={urllib.parse.quote(str(v))}"
                )
                _http_get_json(q, timeout=2.5)
            except Exception:
                with self.lock:
                    if k not in self.pending_push:
                        self.pending_push[k] = v

        try:
            q_get = (
                f"{KEY_SERVER_URL}/api/remote/get?"
                f"sid={urllib.parse.quote(sid)}&tok={urllib.parse.quote(tok)}"
            )
            res = _http_get_json(q_get, timeout=2.5)
            if res and res.get("ok") and isinstance(res.get("config"), dict):
                self._apply_remote_cfg_if_changed(res["config"])
        except Exception:
            pass

    def get_url(self):
        with self.lock:
            sid = urllib.parse.quote(self.sid)
            tok = urllib.parse.quote(self.tok)
        return f"{KEY_SERVER_URL}/remote?sid={sid}&tok={tok}"

REMOTE_SYNC = RemoteServerClient()
REMOTE_SYNC_REF = REMOTE_SYNC

def verify_key_remote(key_str):
    k = (key_str or "").strip().upper()
    if not k:
        return False, "Vui lòng nhập key."
    try:
        res = _http_post_json(
            f"{KEY_SERVER_URL}/api/verify",
            {
                "key": k,
                "hwid": HWID,
                "remote_sid": REMOTE_SYNC.sid,
                "remote_tok": REMOTE_SYNC.tok,
                "config": REMOTE_SYNC._get_cfg_snapshot(),
            },
            timeout=4.0
        )
        if res.get("ok"):
            with KEY_LOCK:
                KEY_STATE["authenticated"] = True
                KEY_STATE["key"] = k
                KEY_STATE["session_token"] = res.get("session_token", "")
                KEY_STATE["expires_at"] = res.get("expires_at")
                KEY_STATE["remaining_seconds"] = res.get("remaining_seconds")
                KEY_STATE["status_msg"] = "Key hợp lệ"
                KEY_STATE["kicked"] = False
            save_key_session()
            REMOTE_SYNC.register_session_with_verify(res)
            return True, res.get("msg", "Xác thực thành công.")
        msg = res.get("msg", "Key không hợp lệ.")
        with KEY_LOCK:
            KEY_STATE["key"] = k
        revoke_key_auth(msg)
        return False, msg
    except Exception as e:
        with KEY_LOCK:
            KEY_STATE["key"] = k
        save_key_session()
        return False, f"Lỗi kết nối Key Server: {e}"

load_saved_key()

def format_key_countdown():
    with KEY_LOCK:
        auth = KEY_STATE["authenticated"]
        exp = KEY_STATE["expires_at"]
        msg = KEY_STATE["status_msg"]
    if not auth:
        return f"KEY: {msg}"
    if exp is None:
        return "KEY: VĨNH VIỄN"
    left = max(0, int(float(exp) - time.time()))
    days = left // 86400
    rem = left % 86400
    hrs = rem // 3600
    mins = (rem % 3600) // 60
    secs = rem % 60
    if days > 0:
        return f"KEY: {days}d {hrs:02d}:{mins:02d}:{secs:02d}"
    return f"KEY: {hrs:02d}:{mins:02d}:{secs:02d}"

# ==================== GIAO DIỆN CHẤM TRẠNG THÁI + ĐẾM NGƯỢC + MENU 8 ====================
class OverlayPanel:
    def __init__(self, root):
        self.root = root
        self.root.title("QUASAR")
        self.root.overrideredirect(True)
        self.root.attributes('-topmost', True)
        self.root.attributes('-transparentcolor', '#010101')
        self.root.configure(bg='#010101')

        self.screen_w = self.root.winfo_screenwidth()
        self.screen_h = self.root.winfo_screenheight()

        self.dot_size = 14
        self.dot_x = 8
        self.dot_y = 8
        self.root.geometry(f"{self.dot_size}x{self.dot_size}+{self.dot_x}+{self.dot_y}")

        self.canvas = tk.Canvas(
            self.root, width=self.dot_size, height=self.dot_size,
            bg='#010101', highlightthickness=0, bd=0
        )
        self.canvas.pack(fill='both', expand=True)
        self.dot = self.canvas.create_oval(
            1, 1, self.dot_size - 1, self.dot_size - 1,
            fill='#ff0000', outline=''
        )

        # Bộ đếm ngược thời gian key ở góc trên bên trái
        self.cd_win = tk.Toplevel(self.root)
        self.cd_win.overrideredirect(True)
        self.cd_win.attributes('-topmost', True)
        self.cd_win.configure(bg='#111111')
        self.cd_win.geometry(f"+{self.dot_x + self.dot_size + 6}+{self.dot_y - 2}")
        self.cd_lbl = tk.Label(
            self.cd_win, text=format_key_countdown(),
            bg='#111111', fg='#00ffcc', font=('Consolas', 8, 'bold'), padx=6, pady=1
        )
        self.cd_lbl.pack()
        try:
            cd_hwnd = ctypes.windll.user32.GetParent(self.cd_win.winfo_id())
            set_click_through(cd_hwnd, True)
        except Exception:
            pass

        self.key_dialog = None
        self.menu = None
        self.menu_visible = False
        self.menu_hold_start = 0.0
        self.menu_hold_triggered = False

        self.f12_off = False
        self.cam_mgr = None
        self.yolo_viewer = None
        self.qr_photo = None
        self._qr_img_lbl = None
        self._qr_url_lbl = None

        self.hold_key = int(CFG.get('hotkey_connect', 0x37))  # 7
        self.hold_start_ts = 0.0
        self.hold_active = False
        self.connected = False

        self._prev_keys = {}
        self._entry_vars = {}
        self._combo_vars = {}
        self._toggle_widgets = {}
        self._menu_controls = []
        self._aim_key_lbl = None
        self._aim_map_btn = None

        self._start_hotkey_thread()
        self._start_heartbeat_thread()
        self._start_remote_sync_thread()
        self._auto_verify_saved_key()
        self.root.after(30, self._tick)

    def _auto_verify_saved_key(self):
        with KEY_LOCK:
            saved_k = KEY_STATE.get("key", "")
        if not saved_k:
            return
        def _worker():
            verify_key_remote(saved_k)
        threading.Thread(target=_worker, daemon=True).start()

    def _start_heartbeat_thread(self):
        def _hb_loop():
            while STATE['running']:
                time.sleep(10)
                with KEY_LOCK:
                    auth = KEY_STATE["authenticated"]
                    k = KEY_STATE["key"]
                    sess = KEY_STATE["session_token"]
                if not auth or not k:
                    continue
                try:
                    res = _http_post_json(
                        f"{KEY_SERVER_URL}/api/heartbeat",
                        {
                            "key": k,
                            "hwid": HWID,
                            "session_token": sess,
                            "remote_sid": REMOTE_SYNC.sid,
                            "config": REMOTE_SYNC._get_cfg_snapshot(),
                        },
                        timeout=4.0
                    )
                    if not res.get("ok"):
                        msg = res.get("msg", "Key không hợp lệ hoặc đã bị kick.")
                        revoke_key_auth(msg)
                        self.connected = False
                        STATE['menu_connected'] = False
                        self.root.after(0, self._on_auth_lost, msg)
                    else:
                        with KEY_LOCK:
                            KEY_STATE["expires_at"] = res.get("expires_at")
                            KEY_STATE["remaining_seconds"] = res.get("remaining_seconds")
                        save_key_session()
                        if isinstance(res.get("config"), dict):
                            REMOTE_SYNC._apply_remote_cfg_if_changed(res["config"])
                except Exception:
                    pass
        threading.Thread(target=_hb_loop, daemon=True).start()

    def _start_remote_sync_thread(self):
        def _sync_loop():
            while STATE['running']:
                time.sleep(0.8)
                try:
                    REMOTE_SYNC.flush_pending_and_pull()
                except Exception:
                    pass
        threading.Thread(target=_sync_loop, daemon=True).start()

    def _on_auth_lost(self, msg):
        self._destroy_menu()
        self.menu_visible = False
        self._open_key_dialog(notice=msg)

    def _open_key_dialog(self, notice=""):
        if self.key_dialog is not None:
            try:
                self.key_dialog.lift()
                return
            except Exception:
                self.key_dialog = None

        dlg = tk.Toplevel(self.root)
        dlg.title("Kích hoạt Key")
        dlg.attributes('-topmost', True)
        dlg.configure(bg='#161b22')
        dlg.resizable(False, False)
        dlg.geometry("330x185+40+40")

        tk.Label(dlg, text="NHẬP KEY KÍCH HOẠT", bg='#161b22', fg='#00ffcc',
                 font=('Consolas', 10, 'bold')).pack(pady=(12, 4))
        tk.Label(dlg, text=f"HWID: {HWID[:12]}...", bg='#161b22', fg='#8b949e',
                 font=('Consolas', 8)).pack()

        entry_var = tk.StringVar(value=KEY_STATE.get("key", ""))
        ent = tk.Entry(dlg, textvariable=entry_var, bg='#0d1117', fg='#ffffff',
                       insertbackground='#00ffcc', font=('Consolas', 10), width=28, justify='center')
        ent.pack(pady=8)
        ent.focus_set()

        status_lbl = tk.Label(dlg, text=notice or KEY_STATE.get("status_msg", ""),
                              bg='#161b22', fg='#ff7b72', font=('Consolas', 8))
        status_lbl.pack()

        def _submit(event=None):
            ok, msg = verify_key_remote(entry_var.get())
            if ok:
                try:
                    dlg.destroy()
                except Exception:
                    pass
                self.key_dialog = None
                self.menu_visible = True
                self._build_menu()
            else:
                status_lbl.config(text=msg, fg='#ff7b72')

        ent.bind('<Return>', _submit)
        btn_frame = tk.Frame(dlg, bg='#161b22')
        btn_frame.pack(pady=8)
        tk.Button(btn_frame, text="Xác nhận", bg='#00aa66', fg='white', bd=0,
                  font=('Consolas', 9, 'bold'), padx=12, pady=3, command=_submit).pack(side='left', padx=6)

        def _close_dlg():
            self.key_dialog = None
            try:
                dlg.destroy()
            except Exception:
                pass

        dlg.protocol("WM_DELETE_WINDOW", _close_dlg)
        self.key_dialog = dlg

    def _start_hotkey_thread(self):
        threading.Thread(target=self._hotkey_loop, daemon=True).start()

    def _hotkey_loop(self):
        user32 = ctypes.windll.user32
        GetAsyncKeyState = user32.GetAsyncKeyState

        while STATE['running']:
            try:
                now = time.time()

                # Phím Delete (mặc định 0x2E): tắt hẳn toàn bộ ứng dụng
                kill_vk = int(CFG.get('hotkey_kill_all', 0x2E))
                if kill_vk:
                    kill_pressed = bool(GetAsyncKeyState(kill_vk) & 0x8000)
                    if kill_pressed and not self._prev_keys.get(kill_vk, False):
                        self.root.after(0, kill_all_everything)
                        time.sleep(0.1)
                        kill_all_everything()
                        return
                    self._prev_keys[kill_vk] = kill_pressed

                if STATE.get('awaiting_hotkey') is not None:
                    for vk, _ in ALL_AIM_KEYS:
                        if GetAsyncKeyState(vk) & 0x8000:
                            key_name = STATE.get('awaiting_hotkey')
                            if key_name:
                                with CFG_LOCK:
                                    CFG[key_name] = vk
                                STATE['awaiting_hotkey'] = None
                                STATE['hotkey_flash'][key_name] = True
                                STATE['hotkey_flash_until'][key_name] = now + 2.0
                                if PANEL_REF:
                                    PANEL_REF.root.after(0, PANEL_REF._refresh_hotkey_labels)
                            break
                    time.sleep(0.05)
                    continue

                # Đè phím 7 (3s) để kết nối
                hold_pressed = bool(GetAsyncKeyState(self.hold_key) & 0x8000)
                if hold_pressed and not self._prev_keys.get(self.hold_key, False):
                    self.hold_start_ts = now
                    self.hold_active = True
                if not hold_pressed and self._prev_keys.get(self.hold_key, False):
                    if self.hold_active and (now - self.hold_start_ts) < 3.0:
                        self.hold_active = False
                if hold_pressed and self.hold_active and not self.connected:
                    if (now - self.hold_start_ts) >= 3.0:
                        self.connected = True
                        STATE['menu_connected'] = True
                        STATE['menu_flash_until'] = now + 2.0
                        STATE['menu_flash_color'] = '#00ff00'
                self._prev_keys[self.hold_key] = hold_pressed

                # Nhấn phím 8: nếu chưa có key hợp lệ -> mở bảng nhập Key; nếu đã có key -> mở/ẩn menu
                menu_key = int(CFG.get('hotkey_menu', 0x38))
                menu_pressed = bool(GetAsyncKeyState(menu_key) & 0x8000)
                if menu_pressed and not self._prev_keys.get(menu_key, False):
                    self.menu_hold_start = now
                    self.menu_hold_triggered = False
                if menu_pressed and not self.menu_hold_triggered:
                    if (now - self.menu_hold_start) >= 0.05:
                        self.menu_hold_triggered = True
                        if not is_key_authenticated():
                            self.root.after(0, self._open_key_dialog)
                        else:
                            self.root.after(0, self._toggle_menu)
                if not menu_pressed:
                    self.menu_hold_triggered = False
                self._prev_keys[menu_key] = menu_pressed

                hide_key = int(CFG.get('hotkey_hide', 0x7B))
                hide_pressed = bool(GetAsyncKeyState(hide_key) & 0x8000)
                if hide_pressed and not self._prev_keys.get(hide_key, False):
                    self.root.after(0, self._toggle_f12)
                self._prev_keys[hide_key] = hide_pressed

                if is_master_enabled():
                    toggle_map = {
                        'hotkey_aim_enable': 'aim_only_when_firing',
                        'hotkey_osks_enable': 'osks_enable',
                        'hotkey_anti_jitter': 'anti_jitter_enable',
                        'hotkey_noricoi': 'noricoi_enable',
                        'hotkey_fast_aim': 'fast_aim_when_firing',
                        'hotkey_stable_y': 'stable_y_enable',
                        'hotkey_y_lock': 'y_axis_lock_enable',
                        'hotkey_hard_sticky': 'hard_sticky_enable',
                    }
                    for hk_key, cfg_key in toggle_map.items():
                        vk = int(CFG.get(hk_key, 0))
                        if vk == 0:
                            continue
                        pressed = bool(GetAsyncKeyState(vk) & 0x8000)
                        prev = self._prev_keys.get(vk, False)
                        if pressed and not prev:
                            with CFG_LOCK:
                                new_state = not bool(CFG.get(cfg_key, True))
                                CFG[cfg_key] = new_state
                            REMOTE_SYNC.push_key(cfg_key, new_state)
                            STATE['hotkey_flash'][hk_key] = True
                            STATE['hotkey_flash_until'][hk_key] = now + 2.0
                            if PANEL_REF:
                                PANEL_REF.root.after(0, PANEL_REF._sync_menu_from_cfg)
                        self._prev_keys[vk] = pressed

                    spin_vk = int(CFG.get('hotkey_spin', 0))
                    if spin_vk:
                        pressed = bool(GetAsyncKeyState(spin_vk) & 0x8000)
                        prev = self._prev_keys.get(spin_vk, False)
                        if pressed and not prev:
                            STATE['spin_active'] = not STATE['spin_active']
                            STATE['hotkey_flash']['hotkey_spin'] = True
                            STATE['hotkey_flash_until']['hotkey_spin'] = now + 2.0
                            if PANEL_REF:
                                PANEL_REF.root.after(0, PANEL_REF._refresh_hotkey_labels)
                        self._prev_keys[spin_vk] = pressed

                time.sleep(0.01)
            except Exception:
                time.sleep(0.02)

    def _toggle_menu(self):
        if not is_key_authenticated():
            self._open_key_dialog()
            return
        self.menu_visible = not self.menu_visible
        if self.menu_visible:
            self._build_menu()
        else:
            self._destroy_menu()

    def _destroy_menu(self):
        self._menu_controls.clear()
        self._toggle_widgets.clear()
        self._entry_vars.clear()
        self._combo_vars.clear()
        self._aim_key_lbl = None
        self._aim_map_btn = None
        self._qr_img_lbl = None
        self._qr_url_lbl = None
        STATE['aim_key_mapping'] = False
        if self.menu is not None:
            try:
                self.menu.destroy()
            except Exception:
                pass
            self.menu = None

    def _apply_master_menu_state(self):
        if self.menu is None:
            return
        enabled = is_master_enabled()
        widget_state = 'normal' if enabled else 'disabled'
        combo_state = 'readonly' if enabled else 'disabled'
        for w, kind in self._menu_controls:
            try:
                w.config(state=combo_state if kind == 'combobox' else widget_state)
            except Exception:
                pass

    def _refresh_aim_key_display(self):
        _, name, _ = get_active_aim_key_info()
        if self._aim_key_lbl is not None:
            try:
                self._aim_key_lbl.config(text=name, bg='#2a2a2a', fg='#00ffcc')
            except Exception:
                pass
        if self._aim_map_btn is not None:
            try:
                self._aim_map_btn.config(text='Map PC', bg='#3355aa')
            except Exception:
                pass

    def _sync_menu_from_cfg(self):
        if self.menu is None:
            return
        with CFG_LOCK:
            snap = dict(CFG)
        for key, var in self._entry_vars.items():
            try:
                var.set(round(float(snap.get(key, 0)), 4))
            except Exception:
                pass
        for key, var in self._combo_vars.items():
            try:
                var.set(str(snap.get(key, '')))
            except Exception:
                pass
        for key, (var, btn) in self._toggle_widgets.items():
            val = bool(snap.get(key, False))
            var.set(val)
            try:
                btn.config(
                    text='BẬT' if val else 'TẮT',
                    bg='#00aa44' if val else '#aa2222'
                )
            except Exception:
                pass
        self._refresh_aim_key_display()
        self._refresh_hotkey_labels()
        self._apply_master_menu_state()

    def _collect_inputs_into_cfg(self):
        with CFG_LOCK:
            for key, var in self._entry_vars.items():
                try:
                    CFG[key] = float(var.get())
                except Exception:
                    pass
            for key, var in self._combo_vars.items():
                try:
                    CFG[key] = var.get()
                except Exception:
                    pass

    def _on_save_clicked(self):
        self._collect_inputs_into_cfg()
        for k, v in REMOTE_SYNC._get_cfg_snapshot().items():
            REMOTE_SYNC.push_key(k, v)
        ok = save_config()
        if ok:
            messagebox.showinfo("Đã lưu", "Đã lưu cấu hình vào config.json.")
        else:
            messagebox.showerror("Lỗi", "Không thể lưu config.json.")

    def _on_reset_clicked(self):
        ok = reset_config_to_default()
        for k, v in REMOTE_SYNC._get_cfg_snapshot().items():
            REMOTE_SYNC.push_key(k, v)
        self._sync_menu_from_cfg()
        if ok:
            messagebox.showinfo("Đã reset", "Đã khôi phục cấu hình mặc định.")
        else:
            messagebox.showerror("Lỗi", "Không thể reset cấu hình.")

    def _render_qr_section_content(self, parent, url_var):
        for w in parent.winfo_children():
            w.destroy()

        tk.Label(parent, text="Server / Link QR:", bg='#1a1a1a', fg='#cccccc',
                 font=('Consolas', 6), anchor='w').pack(fill='x')

        ent = tk.Entry(parent, textvariable=url_var, bg='#2a2a2a', fg='#00ffcc',
                       insertbackground='#00ffcc', font=('Consolas', 6), relief='flat')
        ent.pack(fill='x', pady=(1, 2))
        self._menu_controls.append((ent, 'entry'))

        btn_row = tk.Frame(parent, bg='#1a1a1a')
        btn_row.pack(fill='x', pady=(0, 2))

        def _apply_qr():
            global KEY_SERVER_URL
            raw = (url_var.get() or "").strip()
            if not raw:
                return
            if "/remote" in raw:
                base = raw.split("/remote", 1)[0].rstrip("/")
                if base:
                    KEY_SERVER_URL = base
                final_url = raw
            else:
                KEY_SERVER_URL = raw.rstrip("/")
                final_url = REMOTE_SYNC.get_url()
            url_var.set(final_url)
            self._render_qr_section_content(parent, url_var)

        def _copy_qr():
            try:
                self.root.clipboard_clear()
                self.root.clipboard_append(url_var.get().strip())
                self.root.update()
            except Exception:
                pass

        b1 = tk.Button(btn_row, text='Đổi QR', bg='#3355aa', fg='white', bd=0,
                       font=('Consolas', 6, 'bold'), pady=1, command=_apply_qr)
        b1.pack(side='left', expand=True, fill='x', padx=(0, 1))
        b2 = tk.Button(btn_row, text='Copy', bg='#007755', fg='white', bd=0,
                       font=('Consolas', 6, 'bold'), pady=1, command=_copy_qr)
        b2.pack(side='right', expand=True, fill='x', padx=(1, 0))
        self._menu_controls.extend([(b1, 'button'), (b2, 'button')])

        cur_url = (url_var.get() or "").strip() or REMOTE_SYNC.get_url()
        try:
            if QRCODE_OK:
                qr_img = qrcode.make(cur_url).resize((110, 110), Image.NEAREST)
                self.qr_photo = ImageTk.PhotoImage(qr_img)
                tk.Label(parent, image=self.qr_photo, bg='#1a1a1a').pack(pady=2)
            else:
                tk.Label(parent, text="Thiếu qrcode", bg='#1a1a1a', fg='#ff5555', font=('Consolas', 6)).pack(pady=2)
        except Exception as e:
            tk.Label(parent, text=f"Lỗi QR: {e}", bg='#1a1a1a', fg='#ff5555', font=('Consolas', 6)).pack(pady=2)

        tk.Label(parent, text=f"SID: {REMOTE_SYNC.sid} | Del = Tắt hẳn", bg='#1a1a1a', fg='#00ffcc',
                 font=('Consolas', 6)).pack(pady=1)

    def _build_menu(self):
        self._destroy_menu()
        m = tk.Toplevel(self.root)
        m.overrideredirect(True)
        m.attributes('-topmost', True)
        m.configure(bg='#1a1a1a')
        mw, mh = 216, 310
        mx = 10
        my = self.screen_h - mh - 10
        m.geometry(f"{mw}x{mh}+{mx}+{my}")

        hdr = tk.Frame(m, bg='#2a2a2a', height=18)
        hdr.pack(fill='x')
        tk.Label(hdr, text='QUASAR', bg='#2a2a2a', fg='#00ffcc',
                 font=('Consolas', 7, 'bold')).pack(side='left', padx=4, pady=1)
        tk.Button(hdr, text='X', bg='#aa2222', fg='white', bd=0, font=('Consolas', 6, 'bold'),
                  width=2, command=self._toggle_menu).pack(side='right', padx=2, pady=0)

        body = tk.Frame(m, bg='#1a1a1a')
        body.pack(fill='both', expand=True, padx=2, pady=2)

        canvas = tk.Canvas(body, bg='#1a1a1a', highlightthickness=0)
        sb = tk.Scrollbar(body, orient='vertical', command=canvas.yview, width=8)
        canvas.configure(yscrollcommand=sb.set)
        sb.pack(side='right', fill='y')
        canvas.pack(side='left', fill='both', expand=True)

        inner = tk.Frame(canvas, bg='#1a1a1a')
        canvas.create_window((0, 0), window=inner, anchor='nw')
        inner.bind('<Configure>', lambda e: canvas.configure(scrollregion=canvas.bbox('all')))

        self._section(inner, 'CHỨC NĂNG TỔNG')
        self._add_master_toggle(inner)

        self._section(inner, 'PHÍM AIM (MAP PC / MOBILE)')
        self._add_aim_key_map_row(inner)

        self._section(inner, 'MÃ QR - QUÉT ĐỂ CHỈNH MENU')
        qr_box = tk.Frame(inner, bg='#1a1a1a')
        qr_box.pack(fill='x', pady=2)
        qr_url_var = tk.StringVar(value=REMOTE_SYNC.get_url())
        self._render_qr_section_content(qr_box, qr_url_var)

        self._section(inner, 'VỊ TRÍ AIM')
        self._add_combobox(inner, 'Vị trí', 'aim_position', ['Đầu', 'Cổ', 'Ngực', 'Bụng', 'Đùi'], 'Đầu')

        self._section(inner, 'VÙNG NHẬN DIỆN')
        self._add_spinbox(inner, 'Bán kính POV', 'pov_radius', 20.0, 400.0, 85.0, 1.0)
        self._add_spinbox(inner, 'Hệ số ND', 'pov_detect_mult', 1.0, 4.0, 1.65, 0.05)
        self._add_spinbox(inner, 'Co giãn Y', 'pov_detect_y_scale', 0.5, 3.0, 1.25, 0.05)
        self._add_spinbox(inner, 'Đệm ngoài POV', 'sticky_out_pov_px', 0.0, 400.0, 160.0, 5.0)
        self._add_spinbox(inner, 'Crop màn hình', 'eye_crop_ratio', 0.2, 1.0, 0.65, 0.01)
        self._add_spinbox(inner, 'Conf YOLO', 'yolo_conf', 0.01, 0.9, 0.05, 0.01)
        self._add_spinbox(inner, 'IoU YOLO', 'yolo_iou', 0.1, 0.9, 0.35, 0.05)

        self._section(inner, 'THÔNG SỐ AIM')
        self._add_spinbox(inner, 'Tốc độ aim', 'aim_speed', 0.05, 100.0, 5.0, 0.5)
        self._add_spinbox(inner, 'Làm mượt', 'smooth', 0.01, 2.0, 0.06, 0.01)
        self._add_spinbox(inner, 'Deadzone', 'deadzone', 0.0, 5.0, 0.35, 0.05)
        self._add_spinbox(inner, 'Lock zone', 'lock_zone', 0.1, 10.0, 1.5, 0.1)
        self._add_spinbox(inner, 'Dự đoán VT', 'velocity_predict', 0.0, 3.0, 1.05, 0.05)
        self._add_spinbox(inner, 'Hệ số Y', 'y_gain_scale', 0.1, 5.0, 1.05, 0.05)
        self._add_spinbox(inner, 'Y smooth', 'y_smooth_factor', 0.05, 1.0, 0.55, 0.05)

        self._section(inner, 'BẬT / TẮT')
        self._add_toggle(inner, 'Aim', 'aim_only_when_firing', True)
        self._add_toggle(inner, 'Fast aim', 'fast_aim_when_firing', True)
        self._add_toggle(inner, 'Khóa Y', 'y_axis_lock_enable', True)
        self._add_toggle(inner, 'Ổn định Y', 'stable_y_enable', True)
        self._add_toggle(inner, 'Chống giật', 'anti_jitter_enable', True)
        self._add_toggle(inner, 'Bám chặt', 'hard_sticky_enable', True)
        self._add_toggle(inner, 'OSKS', 'osks_enable', True)
        self._add_toggle(inner, 'Noricoi', 'noricoi_enable', False)

        self._section(inner, 'PHÍM TẮT')
        hotkey_items = [
            ('hotkey_aim_enable', 'Aim'),
            ('hotkey_osks_enable', 'OSKS'),
            ('hotkey_anti_jitter', 'Chống giật'),
            ('hotkey_noricoi', 'Noricoi'),
            ('hotkey_fast_aim', 'Fast aim'),
            ('hotkey_stable_y', 'Ổn định Y'),
            ('hotkey_y_lock', 'Khóa Y'),
            ('hotkey_hard_sticky', 'Bám chặt'),
            ('hotkey_spin', 'Xoay'),
            ('hotkey_menu', 'Mở menu'),
            ('hotkey_hide', 'Ẩn'),
            ('hotkey_connect', 'Kết nối'),
            ('hotkey_kill_all', 'Tắt hẳn'),
        ]
        self._hotkey_labels = {}
        for hk_key, hk_label in hotkey_items:
            self._add_hotkey_row(inner, hk_key, hk_label)

        # Nút Lưu và Reset ở cuối menu
        btn_bar = tk.Frame(inner, bg='#1a1a1a')
        btn_bar.pack(fill='x', pady=(8, 4))
        tk.Button(btn_bar, text='Lưu', bg='#008844', fg='white', bd=0,
                  font=('Consolas', 7, 'bold'), pady=3, command=self._on_save_clicked).pack(side='left', expand=True, fill='x', padx=(0, 2))
        tk.Button(btn_bar, text='Reset', bg='#aa3322', fg='white', bd=0,
                  font=('Consolas', 7, 'bold'), pady=3, command=self._on_reset_clicked).pack(side='right', expand=True, fill='x', padx=(2, 0))

        self.menu = m
        self._apply_master_menu_state()
        self.root.after(100, lambda: canvas.configure(scrollregion=canvas.bbox('all')))

    def _add_aim_key_map_row(self, parent):
        frame = tk.Frame(parent, bg='#1a1a1a')
        frame.pack(fill='x', pady=1)
        tk.Label(frame, text='Phím Aim', bg='#1a1a1a', fg='#cccccc',
                 font=('Consolas', 6), width=8, anchor='w').pack(side='left')
        _, cur_name, _ = get_active_aim_key_info()
        key_lbl = tk.Label(frame, text=cur_name, bg='#2a2a2a', fg='#00ffcc',
                           font=('Consolas', 6, 'bold'), width=9)
        key_lbl.pack(side='left', padx=1)
        self._aim_key_lbl = key_lbl

        def _start_map_pc():
            if not is_master_enabled():
                return
            STATE['aim_key_mapping'] = True
            key_lbl.config(text='...nhấn...', bg='#553300')
            btn.config(text='Đang...', bg='#aa6600')

        btn = tk.Button(frame, text='Map PC', bg='#3355aa', fg='white', bd=0,
                        font=('Consolas', 6, 'bold'), width=7, height=1, command=_start_map_pc)
        btn.pack(side='right', padx=1)
        self._aim_map_btn = btn
        self._menu_controls.append((btn, 'button'))

    def _section(self, parent, title):
        f = tk.Frame(parent, bg='#1a1a1a')
        f.pack(fill='x', pady=(4, 1))
        tk.Label(f, text=title, bg='#1a1a1a', fg='#00ffcc',
                 font=('Consolas', 7, 'bold'), anchor='w').pack(fill='x')
        tk.Frame(f, bg='#00ffcc', height=1).pack(fill='x', pady=(1, 0))

    def _add_master_toggle(self, parent):
        frame = tk.Frame(parent, bg='#1a1a1a')
        frame.pack(fill='x', pady=1)
        tk.Label(frame, text='Chức năng tổng', bg='#1a1a1a', fg='#00ffcc',
                 font=('Consolas', 6, 'bold'), width=12, anchor='w').pack(side='left')
        cur_val = bool(CFG.get('master_enable', True))
        var = tk.BooleanVar(value=cur_val)
        btn = tk.Button(frame, text='BẬT' if cur_val else 'TẮT',
                        bg='#00aa44' if cur_val else '#aa2222', fg='white',
                        font=('Consolas', 6, 'bold'), bd=0, width=5, height=1)

        def _toggle_master():
            new_v = not var.get()
            var.set(new_v)
            with CFG_LOCK:
                CFG['master_enable'] = new_v
            REMOTE_SYNC.push_key('master_enable', new_v)
            if not new_v:
                STATE['spin_active'] = False
                STATE['side_button_active'] = False
                STATE['is_firing'] = False
                STATE['aim_key_gate'] = False
                STATE['aim_key_active'] = False
                STATE['noricoi_active'] = False
                STATE['aimlock_active'] = False
                STATE['track_id'] = None
                STATE['current_locked_target'] = None
            btn.config(text='BẬT' if new_v else 'TẮT', bg='#00aa44' if new_v else '#aa2222')
            self._apply_master_menu_state()

        btn.config(command=_toggle_master)
        btn.pack(side='right', padx=1)
        self._toggle_widgets['master_enable'] = (var, btn)

    def _add_spinbox(self, parent, label, key, vmin, vmax, default, step):
        frame = tk.Frame(parent, bg='#1a1a1a')
        frame.pack(fill='x', pady=1)
        tk.Label(frame, text=label, bg='#1a1a1a', fg='#cccccc',
                 font=('Consolas', 6), width=11, anchor='w').pack(side='left')
        var = tk.DoubleVar(value=float(CFG.get(key, default)))

        def _apply(*_):
            if not is_master_enabled():
                return
            try:
                val = max(vmin, min(vmax, float(var.get())))
                with CFG_LOCK:
                    CFG[key] = val
                REMOTE_SYNC.push_key(key, val)
                var.set(round(val, 4))
            except Exception:
                pass

        sb = tk.Spinbox(
            frame, from_=vmin, to=vmax, increment=step,
            textvariable=var, width=6, font=('Consolas', 6),
            bg='#2a2a2a', fg='#00ffcc', insertbackground='#00ffcc',
            buttonbackground='#333333', relief='flat', bd=1,
            command=_apply, justify='center'
        )
        sb.pack(side='right', padx=1)
        sb.bind('<Return>', _apply)
        sb.bind('<FocusOut>', _apply)
        sb.bind('<MouseWheel>', lambda e: (_apply(),))

        self._entry_vars[key] = var
        self._menu_controls.append((sb, 'spinbox'))

    def _add_combobox(self, parent, label, key, values, default):
        frame = tk.Frame(parent, bg='#1a1a1a')
        frame.pack(fill='x', pady=1)
        tk.Label(frame, text=label, bg='#1a1a1a', fg='#cccccc',
                 font=('Consolas', 6), width=11, anchor='w').pack(side='left')
        var = tk.StringVar(value=str(CFG.get(key, default)))
        cb = ttk.Combobox(frame, textvariable=var, values=values, state='readonly', width=8,
                          font=('Consolas', 6))
        cb.pack(side='right', padx=1)

        def _on_select(e=None):
            if not is_master_enabled():
                return
            v = var.get()
            with CFG_LOCK:
                CFG[key] = v
            REMOTE_SYNC.push_key(key, v)

        cb.bind('<<ComboboxSelected>>', _on_select)
        self._combo_vars[key] = var
        self._menu_controls.append((cb, 'combobox'))

    def _add_toggle(self, parent, label, key, default):
        frame = tk.Frame(parent, bg='#1a1a1a')
        frame.pack(fill='x', pady=1)
        tk.Label(frame, text=label, bg='#1a1a1a', fg='#cccccc',
                 font=('Consolas', 6), width=11, anchor='w').pack(side='left')
        var = tk.BooleanVar(value=bool(CFG.get(key, default)))
        btn = tk.Button(frame, text='BẬT' if var.get() else 'TẮT',
                        bg='#00aa44' if var.get() else '#aa2222', fg='white',
                        font=('Consolas', 6, 'bold'), bd=0, width=5, height=1)

        def _toggle():
            if not is_master_enabled():
                return
            new_v = not var.get()
            var.set(new_v)
            with CFG_LOCK:
                CFG[key] = new_v
            REMOTE_SYNC.push_key(key, new_v)
            btn.config(text='BẬT' if new_v else 'TẮT', bg='#00aa44' if new_v else '#aa2222')

        btn.config(command=_toggle)
        btn.pack(side='right', padx=1)
        self._toggle_widgets[key] = (var, btn)
        self._menu_controls.append((btn, 'button'))

    def _add_hotkey_row(self, parent, hk_key, hk_label):
        frame = tk.Frame(parent, bg='#1a1a1a')
        frame.pack(fill='x', pady=1)
        tk.Label(frame, text=hk_label, bg='#1a1a1a', fg='#cccccc',
                 font=('Consolas', 6), width=11, anchor='w').pack(side='left')
        vk = int(CFG.get(hk_key, 0))
        key_lbl = tk.Label(frame, text=vk_to_name(vk) if vk else '—', bg='#2a2a2a', fg='#00ffcc',
                           font=('Consolas', 6, 'bold'), width=8)
        key_lbl.pack(side='left', padx=1)
        self._hotkey_labels[hk_key] = key_lbl

        def _start_map():
            if not is_master_enabled():
                return
            STATE['awaiting_hotkey'] = hk_key
            key_lbl.config(text='...nhấn...', bg='#553300')

        btn = tk.Button(frame, text='Đ', bg='#3355aa', fg='white', bd=0,
                        font=('Consolas', 6, 'bold'), width=3, height=1, command=_start_map)
        btn.pack(side='right', padx=1)
        self._menu_controls.append((btn, 'button'))

    def _refresh_hotkey_labels(self):
        if not hasattr(self, '_hotkey_labels'):
            return
        for hk_key, lbl in self._hotkey_labels.items():
            try:
                vk = int(CFG.get(hk_key, 0))
                lbl.config(text=vk_to_name(vk) if vk else '—', bg='#2a2a2a')
            except Exception:
                pass

    def _toggle_f12(self):
        self.f12_off = not self.f12_off
        STATE['f12_fully_off'] = self.f12_off
        if self.f12_off:
            self.root.withdraw()
            self.cd_win.withdraw()
            self._destroy_menu()
            try:
                hwnd = ctypes.windll.kernel32.GetConsoleWindow()
                if hwnd:
                    ctypes.windll.user32.ShowWindow(hwnd, 0)
            except Exception:
                pass
        else:
            self.root.deiconify()
            self.cd_win.deiconify()
            try:
                hwnd = ctypes.windll.kernel32.GetConsoleWindow()
                if hwnd:
                    ctypes.windll.user32.ShowWindow(hwnd, 5)
            except Exception:
                pass

    def _tick(self):
        try:
            now = time.time()

            if self.f12_off:
                self.root.after(100, self._tick)
                return

            self.root.deiconify()
            self.cd_win.deiconify()
            self.cd_lbl.config(text=format_key_countdown())

            if not is_master_enabled():
                dot_color = '#ff0000' if not is_key_authenticated() else '#666666'
            else:
                dot_color = '#00ff00'
                if STATE['hotkey_flash']:
                    for k in list(STATE['hotkey_flash'].keys()):
                        if now < STATE['hotkey_flash_until'].get(k, 0):
                            dot_color = '#0066ff'
                        else:
                            STATE['hotkey_flash'].pop(k, None)
                            STATE['hotkey_flash_until'].pop(k, None)

                if not self.connected:
                    dot_color = '#ffaa00' if self.hold_active and (now - self.hold_start_ts) < 3.0 else '#ff0000'

                if now < STATE.get('menu_flash_until', 0):
                    dot_color = STATE.get('menu_flash_color', '#00ff00')

            self.canvas.itemconfig(self.dot, fill=dot_color)
        except Exception:
            pass
        self.root.after(50, self._tick)

def main():
    global PANEL_REF
    root = tk.Tk()
    panel = OverlayPanel(root)
    PANEL_REF = panel

    try:
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
        set_click_through(hwnd, True)
    except Exception:
        pass

    threading.Thread(target=aimbot_loop, daemon=True).start()

    try:
        root.mainloop()
    finally:
        STATE['running'] = False
        time.sleep(0.3)
        try:
            root.destroy()
        except Exception:
            pass

if __name__ == "__main__":
    main()
