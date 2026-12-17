"""
GhostFish v4 - صياد تلقائي لماب «تجمع العرب» على Roblox
=========================================================
مبني على تحليل تسجيل حقيقي للعبة (1920x1080):

  الرمي   : hold على الماوس -> شريط أزرق بيعبّى وبيفضى (ping-pong) -> release وهو مليان.
  الانتظار: ممكن يطوّل دقيقتين. الرسائل اللي بتطلع بالنص بنتجاهلها.
  اللعبة  : شريط بني غامق، عليه علامة رمادية (السمكة) بتتحرك عشوائي،
            وصندوق < > أحمر لما يكون بعيد عنها وأبيض لما يغطيها.
            hold = الصندوق يمين، release = يسار. للصندوق تسارع (inertia).
            تحته شريط تقدم أبيض بيزيد بس والصندوق مغطي العلامة.
  النهاية : الشريط بيختفي. إذا آخر تقدم >= 85% صيدة، غير هيك ضاعت.
  بعد الصيدة: الصنارة بتنشال من الإيد -> لازم نكبس رقم خانتها.

التحكم كل فريم (موازنة، مش توقيت ثابت):
  الصندوق بيمشي بسرعة ثابتة وبيقلب فوراً؛ المشكلة هي تأخير اللعبة.
  منتوقّع وين رح يكون الصندوق لما يوصل أمرنا (حسب أوامر آخر L ثانية)
  ووين رح تكون السمكة، ومنمسك/منفلت. لما السمكة واقفة بيطلع ضغطات
  سريعة (~15/ث) بتثبّت الصندوق فوقها. السرعة والتأخير بيتعلّمهم لحاله.

إيقاف: زر إيقاف / F8 / الماوس للزاوية فوق-يسار.
أزرار التشغيل والإيقاف (F7 / F8) بتتغيّر من تبويب «الأساسي» (لابتوبات الـ Fn).
"""

import ctypes
import json
import os
import random
from collections import deque
import sys
import time

# لازم قبل أي شي: إحداثيات حقيقية على شاشة 125%
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

import numpy as np
import mss

try:
    import win32api
    import win32con
    HAVE_WIN32 = True
except ImportError:
    HAVE_WIN32 = False

try:
    import pydirectinput
    pydirectinput.PAUSE = 0
    pydirectinput.FAILSAFE = False
    HAVE_PDI = True
except ImportError:
    HAVE_PDI = False

from PyQt5 import QtCore, QtGui, QtWidgets


# =============================================================================
#  الإعدادات الافتراضية (مقاسة من الفيديو على 1920x1080)
# =============================================================================
# الشريط البني: x 504..1416 ، صف القراءة y=782
# شريط التقدم : x 726..1194 ، y=852
# شريط الرمي  : x 760..1160 ، y=879
# خانة 1      : x 552..640  ، y 993..1080 ، كل خانة 81.5px
DEFAULTS = {
    "track_left": 504, "track_right": 1416, "track_y": 782,
    "slot_key": "1", "slot1_x": 552, "slot_step": 81.5, "slot_y": 993,
    "auto_equip": True, "auto_locate": True, "detect_escape": True,
    # الرمي
    "cast_target": 0.93, "cast_timeout": 4.0,
    # التحكم
    "box_speed": 1000.0, "latency": 0.05, "mk_lead": 1.0, "deadzone": 6, "hold_right": True,
    # التوقيت
    "bite_wait": 180.0, "end_confirm": 0.40, "post_catch": 2.5,
    "win_threshold": 0.85,
    # أزرار التحكم (virtual-key codes) - F7 / F8 افتراضياً، وبتتغيّر من الواجهة
    "start_vk": 0x76, "stop_vk": 0x77,
}

_VK_NAMES = {
    0x08: "Backspace", 0x09: "Tab", 0x0D: "Enter", 0x13: "Pause", 0x14: "Caps Lock",
    0x20: "Space", 0x21: "Page Up", 0x22: "Page Down", 0x23: "End", 0x24: "Home",
    0x25: "←", 0x26: "↑", 0x27: "→", 0x28: "↓", 0x2C: "Print Screen",
    0x2D: "Insert", 0x2E: "Delete", 0x6A: "Num *", 0x6B: "Num +", 0x6D: "Num -",
    0x6E: "Num .", 0x6F: "Num /", 0x90: "Num Lock", 0x91: "Scroll Lock",
    0xBA: ";", 0xBB: "=", 0xBC: ",", 0xBD: "-", 0xBE: ".", 0xBF: "/", 0xC0: "`",
    0xDB: "[", 0xDC: "\\", 0xDD: "]", 0xDE: "'",
}
# أزرار ما بتنفع: الماوس، Esc (للإلغاء)، Shift/Ctrl/Alt/Win لحالهم
_VK_SKIP = {0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x1B, 0x10, 0x11, 0x12,
            0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5, 0x5B, 0x5C, 0x5D}


def key_name(vk):
    vk = int(vk)
    if 0x70 <= vk <= 0x87:
        return f"F{vk - 0x6F}"
    if 0x30 <= vk <= 0x39 or 0x41 <= vk <= 0x5A:
        return chr(vk)
    if 0x60 <= vk <= 0x69:
        return f"Num {vk - 0x60}"
    return _VK_NAMES.get(vk, f"زر {vk}")


def key_down(vk):
    return HAVE_WIN32 and bool(win32api.GetAsyncKeyState(int(vk)) & 0x8000)

SETTINGS_DIR = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "GhostFish")
SETTINGS_FILE = os.path.join(SETTINGS_DIR, "settings.json")


def load_settings():
    cfg = dict(DEFAULTS)
    try:
        with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
            saved = json.load(f)
        for k, v in saved.items():
            if k in cfg:
                cfg[k] = type(DEFAULTS[k])(v)
    except Exception:
        pass
    return cfg


def save_settings(cfg):
    os.makedirs(SETTINGS_DIR, exist_ok=True)
    with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)


# =============================================================================
#  هندسة الشاشة: كل شي محسوب نسبةً لعرض الشريط البني
# =============================================================================
REF_W = 912.0  # عرض الشريط على 1080p


def geometry(cfg):
    L, R, Y = cfg["track_left"], cfg["track_right"], cfg["track_y"]
    w = max(50, R - L)
    s = w / REF_W
    g = {
        "L": L, "R": R, "Y": Y, "scale": s,
        "prog_l": int(L + 0.2434 * w), "prog_r": int(L + 0.7566 * w), "prog_y": int(Y + 70 * s),
        "cast_l": int(L + 0.2807 * w), "cast_r": int(L + 0.7193 * w), "cast_y": int(Y + 97 * s),
    }
    # منطقة القراءة أثناء اللعبة: الشريط + شريط التقدم بصورة وحدة
    g["grab"] = {"left": L - 4, "top": Y - 6, "width": w + 8, "height": g["prog_y"] - Y + 12}
    g["cast_grab"] = {"left": g["cast_l"] - 4, "top": g["cast_y"] - 14,
                      "width": g["cast_r"] - g["cast_l"] + 8, "height": 28}
    return g


# =============================================================================
#  الرؤية (دوال صافية: بتنفحص على فريمات الفيديو بدون اللعبة)
# =============================================================================
def _runs(mask):
    """رجّع [(start, end)] لكل مقطع True متصل."""
    m = np.concatenate(([0], mask.astype(np.int8), [0]))
    d = np.diff(m)
    return list(zip(np.where(d == 1)[0], np.where(d == -1)[0]))


def detect_game(img, g):
    """
    img: BGRA من mss لمنطقة g['grab'].
    يرجّع dict: track (bool), box (center px أو None), box_l, box_r, marker, progress (0..1)
    كل الإحداثيات نسبةً لبداية الشريط (0 = يسار الشريط).
    """
    a = img[:, :, :3].astype(np.int16)
    off_x = 4
    w = g["R"] - g["L"]
    row_i = 6  # track_y داخل الصورة
    rows = a[max(0, row_i - 2):row_i + 3, off_x:off_x + w]
    # BGR
    b, gg, r = rows[..., 0], rows[..., 1], rows[..., 2]

    # الصندوق بينكشف من لونه هو: أحمر (150,18,17)، أبيض (245)، أو وردي وقت التحوّل.
    # الشريط شفاف، فاللي وراه (رمل، شمسية سودا، كراسي) بيغيّر لونه -> ما منعتمد عليه.
    # أي لون على الخط بين الأحمر (150,18,17) والأبيض (245,245,245) = لون الصندوق
    # (r = 142.5 + 0.4185*g ، و g ≈ b). هيك بيمسك الأحمر والوردي والأبيض.
    rf, gf = r.astype(np.float32), gg.astype(np.float32)
    boxc = (np.abs(gg - b) < 25) & (np.abs(rf - (142.5 + 0.4185 * gf)) < 28) & (r >= 115)
    marker = (np.abs(r - 124) < 20) & (np.abs(gg - 128) < 20) & (np.abs(b - 131) < 20) & (np.abs(r - b) < 16)

    box_colm = boxc.sum(0) >= 3
    marker_col = marker.sum(0) >= 3

    res = {"track": False, "box": None, "box_l": None, "box_r": None,
           "marker": None, "progress": 0.0, "color": None}

    m = box_colm.copy()
    for s, e in _runs(~m):            # سدّ فراغ الأسهم < > والسمكة جوا الصندوق
        if e - s <= 45 * g["scale"] and s > 0 and e < len(m):
            m[s:e] = True
    best = None
    for s, e in _runs(m):
        ln = e - s
        if 200 * g["scale"] <= ln <= 360 * g["scale"] and box_colm[s:e].mean() > 0.7:
            if best is None or ln > best[1] - best[0]:
                best = (s, e)
    color = None
    if best is not None:
        seg = gg[:, best[0]:best[1]][boxc[:, best[0]:best[1]]]
        color = "red" if seg.size and np.median(seg) < 60 else "white"

    if best is not None:
        res["box_l"], res["box_r"] = float(best[0]), float(best[1])
        res["box"] = (best[0] + best[1]) / 2.0
        res["color"] = color

    if marker_col.any():
        cands = [(s, e) for s, e in _runs(marker_col) if 8 * g["scale"] <= e - s <= 40 * g["scale"]]
        if cands:
            if best is not None and color == "white":
                # وهي جوا الصندوق الأبيض: خذ اللي جوا الصندوق
                inside = [c for c in cands if best[0] - 5 <= c[0] and c[1] <= best[1] + 5]
                cands = inside or cands
            mr = max(cands, key=lambda t: t[1] - t[0])
            res["marker"] = (mr[0] + mr[1]) / 2.0

    # اللعبة شغّالة = في صندوق بحجمه الصحيح على صف الشريط
    res["track"] = best is not None

    # شريط التقدم
    py = g["prog_y"] - g["grab"]["top"]
    if 0 <= py < a.shape[0]:
        pl = g["prog_l"] - g["grab"]["left"]
        pr = g["prog_r"] - g["grab"]["left"]
        prow = a[max(0, py - 1):py + 2, pl:pr]
        white = (prow.min(-1) > 190).sum(0) >= 2
        if white.any():
            res["progress"] = float(np.where(white)[0].max() + 1) / max(1, pr - pl)
    return res


def detect_cast_fill(img, g):
    """نسبة امتلاء شريط الرمي الأزرق (0..1)، أو None إذا مش ظاهر."""
    a = img[:, :, :3].astype(np.int16)
    b, gg, r = a[..., 0], a[..., 1], a[..., 2]
    blue = (b > 210) & (r < 60) & (gg > 140) & (gg < 200)
    cols = np.where(blue.sum(0) >= 4)[0]
    if len(cols) < 8:
        return None
    width = g["cast_r"] - g["cast_l"]
    return float(min(1.0, (cols.max() - 4) / max(1, width)))


def detect_equipped(img):
    """img = خانة الصنارة. الإطار الأبيض = ممسوكة."""
    a = img[:, :, :3]
    return int((a.min(-1) > 235).sum()) > 350


# ---------- البحث بكل الشاشة (لما Roblox مش full screen أو النافذة تحركت) ----------
BOX_TO_TRACK = 912.0 / 281.0   # عرض الشريط ÷ عرض الصندوق

# نسبة ارتفاع الشاشة لـ 1080 (شاشة 1024x768 = 0.71). واجهة Roblox بتصغر مع الشاشة،
# فكل الأحجام الثابتة بالبكسل بتنضرب فيها. بتتحدد لما يبلّش المحرك.
SK = 1.0


def locate_box(img, step=2):
    """
    دوّر على الصندوق الأحمر بكل الصورة. اللعبة دايماً بتبلّش والصندوق أحمر
    على أول الشريط من اليسار. يرجّع (left, right, y_center) أو None.
    لون الصندوق (150,18,17) أغمق من زر OKAY (233,40,44) وراس Fly2 (193,31,34).
    """
    a = img[::step, ::step, :3].astype(np.int16)
    b, g, r = a[..., 0], a[..., 1], a[..., 2]
    red = (r >= 122) & (r <= 178) & (g < 38) & (b < 38)
    hits = []
    for yi in np.where(red.sum(1) * step >= 150 * SK)[0]:
        row = red[yi].copy()
        for gs, ge in _runs(~row):          # سدّ فراغات الأسهم < > جوا الصندوق
            if ge - gs <= 40 // step and gs > 0 and ge < len(row):
                row[gs:ge] = True
        s, e = max(_runs(row), key=lambda t: t[1] - t[0])
        ln = (e - s) * step
        if 170 * SK <= ln <= 420 and red[yi, s:e].mean() > 0.6:
            hits.append((yi, s, e))
    if not hits:
        return None
    # أطول مجموعة صفوف متتالية بنفس الحدود تقريباً
    best, cur = [], [hits[0]]
    for h in hits[1:]:
        p = cur[-1]
        if h[0] - p[0] <= 2 and abs(h[1] - p[1]) <= 3 and abs(h[2] - p[2]) <= 3:
            cur.append(h)
        else:
            best = max(best, cur, key=len)
            cur = [h]
    best = max(best, cur, key=len)
    height = (best[-1][0] - best[0][0] + 1) * step
    if height < 26 * SK or height > 90:
        return None
    l = int(np.median([h[1] for h in best])) * step
    rr = int(np.median([h[2] for h in best])) * step
    y = (best[0][0] + best[-1][0]) * step // 2
    # لازم يكون في glyph (< >) جوا
    # لازم يكون في أسهم (< >) جوا: بكسلات مش حمراء بنص الصندوق
    inner = red[best[0][0]:best[-1][0] + 1, l // step:rr // step]
    if (~inner).sum() < 15:
        return None
    return l, rr, y


def locate_cast(img, step=2):
    """دوّر على شريط الرمي الأزرق. يرجّع (left, right, y) أو None."""
    a = img[::step, ::step, :3].astype(np.int16)
    b, g, r = a[..., 0], a[..., 1], a[..., 2]
    blue = (b > 210) & (r < 60) & (g > 140) & (g < 200)
    rows = np.where(blue.sum(1) * step >= 60 * SK)[0]
    if len(rows) < 4:
        return None
    y0, y1 = rows.min(), rows.max()
    if (y1 - y0) * step > 60:
        return None
    cols = np.where(blue[y0:y1 + 1].sum(0) >= 2)[0]
    return int(cols.min()) * step, int(cols.max()) * step, int((y0 + y1) * step // 2)


def detect_error_toast(img):
    """
    رسالة Error «السمكة هربت»: لوح غامق (7,11,15) فوق، فيه دائرة حمرا (248,2,5)
    قطرها ~34px وجواها X غامق، وجنبها نص أبيض. (رسائل information زرقا و Success خضرا -> لا)
    img: BGRA لأعلى الشاشة. يرجّع True/False.
    """
    a = img[:, :, :3].astype(np.int16)
    b, g, r = a[..., 0], a[..., 1], a[..., 2]
    red = ((r > 200) & (g < 70) & (b < 80)).astype(np.int32)
    H, W = red.shape
    if H < 60 or W < 60 or red.sum() < 300:
        return False
    k = 40
    ii = np.pad(red.cumsum(0).cumsum(1), ((1, 0), (1, 0)))
    win = ii[k:, k:] - ii[:-k, k:] - ii[k:, :-k] + ii[:-k, :-k]
    tries = 0
    while tries < 4:
        tries += 1
        y, x = np.unravel_index(int(win.argmax()), win.shape)
        if win[y, x] < 350:
            return False
        win[max(0, y - k):y + k, max(0, x - k):x + k] = 0      # لا ترجع لنفس المكان
        y0, x0 = max(0, y - 10), max(0, x - 10)
        sub = red[y0:y + k + 10, x0:x + k + 10]
        ys, xs = np.where(sub)
        hh, ww = ys.max() - ys.min() + 1, xs.max() - xs.min() + 1
        if not (24 <= hh <= 52 and 24 <= ww <= 52 and abs(hh - ww) <= 10):
            continue
        cy, cx = y0 + (ys.min() + ys.max()) // 2, x0 + (xs.min() + xs.max()) // 2
        if a[cy, cx].sum() > 200:                               # نص الدائرة (الـ X) غامق
            continue
        x1 = x0 + xs.max()
        band = a[max(0, cy - 18):cy + 18, x1 + 15:min(W, x1 + 330)]
        if band.size == 0:
            continue
        dark = (band.max(-1) < 45).mean()
        text = int((band.min(-1) > 185).sum())
        if dark > 0.6 and text >= 25:
            return True
    return False


def locate_equipped(img):
    """
    دوّر على الإطار الأبيض حوالين الخانة المختارة بأسفل الشاشة.
    يرجّع مراكز x للإطارات (نسبةً للصورة). بعد الصيدة اللعبة بتمسك الغرض اللي
    انصاد (مثلاً خانة 8) فلازم نعرف وين الإطار، مش بس إنه في إطار.
    """
    a = img[:, :, :3]
    white = a.min(-1) > 235
    # الإطار ممكن ينقص من تحت على الشاشات الصغيرة، فالحد نسبي لحجم الشاشة
    cols = np.where(white.sum(0) >= max(20, int(42 * SK)))[0]
    centers = []
    for c in cols:
        d = cols - c
        m = (d >= int(50 * SK)) & (d <= 115)
        if m.any():
            cx = (c + cols[m].max()) / 2.0
            if not centers or abs(cx - centers[-1]) > 30:
                centers.append(cx)
    return centers


# =============================================================================
#  التحكم (موازنة لحظية)
# =============================================================================
class Tracker:
    """
    تحكم لحظي مبني على حركة الصندوق الحقيقية:
      الصندوق بيمشي بسرعة ثابتة تقريباً V، يمين مع hold ويسار مع release،
      وبيقلب فوراً. المشكلة الوحيدة هي التأخير L (قراءة الشاشة + Roblox).
    كل فريم: منتوقّع وين رح يكون الصندوق لما يوصل أمرنا الجديد للعبة
    (حسب الأوامر اللي بعتناها آخر L ثانية)، ووين رح تكون السمكة، ومنقرر.
    V و L بيتعلّمهم لحاله من اللعب.
    """
    def __init__(self, V=1000.0, L=0.05, deadzone=6.0, lead=1.0, min_switch=0.016, hold_dir=1):
        self.V, self.L = V, L
        self.db, self.lead, self.min_switch = deadzone, lead, min_switch
        self.hold_dir = hold_dir
        self.cmds = [(-1e9, -1)]          # (وقت, اتجاه الصندوق) ؛ البداية: فالت = يسار
        self.hist = deque(maxlen=10)      # (t, box)
        self.mk_hist = deque(maxlen=6)
        self.vm = 0.0
        self.pending = None               # (t_switch, dir) لقياس التأخير
        self.last_switch = -1e9
        self.l_samples = 0

    @property
    def dir(self):
        return self.cmds[-1][1]

    def _integral(self, now):
        """مجموع اتجاه الحركة خلال [now-L, now] (بالثواني)."""
        a = now - self.L
        tot = 0.0
        cs = self.cmds
        for i in range(len(cs) - 1, -1, -1):
            t0, d = cs[i]
            t1 = cs[i + 1][0] if i + 1 < len(cs) else now
            lo, hi = max(t0, a), min(t1, now)
            if hi > lo:
                tot += d * (hi - lo)
            if t0 <= a:
                break
        return tot

    def _vel(self, hist, now, span=0.035):
        if len(hist) < 2:
            return None
        t1, x1 = hist[-1]
        for t0, x0 in reversed(hist):
            if t1 - t0 >= span:
                return (x1 - x0) / (t1 - t0)
        t0, x0 = hist[0]
        return (x1 - x0) / (t1 - t0) if t1 > t0 else None

    def update(self, now, box, mk, half_w, track_w):
        """يرجّع True = hold ، False = release."""
        if box is not None:
            self.hist.append((now, box))
        if mk is not None:
            self.mk_hist.append((now, mk))
            v = self._vel(self.mk_hist, now, 0.03)
            if v is not None:
                self.vm = 0.5 * self.vm + 0.5 * max(-2500, min(2500, v))

        v = self._vel(self.hist, now)
        at_wall = box is not None and (box - half_w < 4 or box + half_w > track_w - 4)
        # تعلّم التأخير: من لحظة تغيير الأمر لحد ما الصندوق يمشي بالاتجاه الجديد
        if self.pending and v is not None:
            ts, d = self.pending
            if v * d > 0.45 * self.V:
                meas = now - ts - 0.0175     # نص نافذة قياس السرعة
                if 0.0 <= meas <= 0.3:
                    self.L = 0.8 * self.L + 0.2 * max(0.01, meas)
                    self.l_samples += 1
                self.pending = None
            elif now - ts > 0.4:
                self.pending = None
        # تعلّم السرعة: بعد ما يكون الأمر ثابت فترة وما في حيط
        if v is not None and not at_wall and now - self.last_switch > self.L + 0.07:
            sp = abs(v)
            if 200 < sp < 5000:
                self.V = 0.92 * self.V + 0.08 * sp

        if box is None or mk is None:
            return self.dir == self.hold_dir

        box_pred = box + self.V * self._integral(now)
        box_pred = max(half_w, min(track_w - half_w, box_pred))
        mk_pred = mk + self.vm * self.L * self.lead
        e = mk_pred - box_pred
        want = self.dir
        if e > self.db:
            want = 1
        elif e < -self.db:
            want = -1
        if want != self.dir and now - self.last_switch >= self.min_switch:
            self.cmds.append((now, want))
            if len(self.cmds) > 64:
                self.cmds = self.cmds[-32:]
            self.last_switch = now
            self.pending = (now, want)
        return self.dir == self.hold_dir


# =============================================================================
#  المحرّك
# =============================================================================
class Engine(QtCore.QThread):
    status = QtCore.pyqtSignal(dict)
    logmsg = QtCore.pyqtSignal(str)
    preview = QtCore.pyqtSignal(object, dict)  # (صورة الشريط numpy, نتيجة الكشف)
    located = QtCore.pyqtSignal(int, int, int)  # لقى الشريط بمكان جديد
    learned = QtCore.pyqtSignal(float, float)   # (التأخير، سرعة الصندوق) بعد كل جولة

    def __init__(self, cfg, dry_run=False):
        super().__init__()
        self.cfg = dict(cfg)
        self.g = geometry(self.cfg)
        self.dry = dry_run            # معاينة بس: ما بيضغط شي
        self._stop = False
        self._holding = False
        self.stats = {"caught": 0, "lost": 0, "casts": 0}
        self._last_prev = 0.0
        self.mon = None  # الشاشة الرئيسية كاملة
        self.rod_x = None  # مكان خانة الصنارة على الشاشة (بنتعلّمه أول مرة)

    # ---------- إدخال ----------
    def _mouse(self, down):
        if self.dry:
            return
        if HAVE_WIN32:
            win32api.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN if down else win32con.MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
        elif HAVE_PDI:
            (pydirectinput.mouseDown if down else pydirectinput.mouseUp)(button="left")

    def hold(self, state):
        if state != self._holding:
            self._holding = state
            self._mouse(state)

    def press_key(self, key):
        if self.dry:
            return
        key = str(key)
        if HAVE_PDI:
            try:
                # مسكة قصيرة بدل ضغطة 0ms: اللعبة لما تكون ثقيلة ممكن ما تلحق تشوفها
                pydirectinput.keyDown(key)
                time.sleep(0.06)
                pydirectinput.keyUp(key)
                return
            except Exception:
                pass
        if HAVE_WIN32 and key.isdigit():
            vk = 0x30 + int(key)
            sc = win32api.MapVirtualKey(vk, 0)
            win32api.keybd_event(vk, sc, 0, 0)
            time.sleep(0.04)
            win32api.keybd_event(vk, sc, win32con.KEYEVENTF_KEYUP, 0)

    def request_stop(self):
        self._stop = True

    def stopped(self):
        if self._stop:
            return True
        if HAVE_WIN32:
            if key_down(self.cfg["stop_vk"]):
                self._stop = True
                return True
            x, y = win32api.GetCursorPos()
            if x <= 2 and y <= 2:
                self._stop = True
                return True
        return False

    def sleep(self, sec):
        end = time.perf_counter() + sec
        while time.perf_counter() < end:
            if self.stopped():
                return False
            time.sleep(0.02)
        return True

    # ---------- رؤية ----------
    def grab_game(self, sct):
        return np.asarray(sct.grab(self.g["grab"]))

    def slot_rect(self):
        c = self.cfg
        idx = 9 if c["slot_key"] == "0" else int(c["slot_key"]) - 1
        x = int(c["slot1_x"] + idx * c["slot_step"])
        return {"left": x, "top": int(c["slot_y"]), "width": 88, "height": 87}

    def grab_screen(self, sct, top_frac=0.0, bottom_frac=1.0):
        m = self.mon
        t = m["top"] + int(m["height"] * top_frac)
        h = int(m["height"] * (bottom_frac - top_frac))
        return np.asarray(sct.grab({"left": m["left"], "top": t, "width": m["width"], "height": h})), m["left"], t

    def frame_centers(self, sct):
        img, ox, _ = self.grab_screen(sct, 0.72, 1.0)
        return [ox + c for c in locate_equipped(img)]

    def learn_rod(self, sct):
        """
        اعرف وين خانة الصنارة على هالشاشة: اكبس زرها وشوف وين صار الإطار الأبيض.
        إذا الإطار اختفى يعني كانت بالإيد وانشالت، فاكبس كمان مرة.
        هيك بيشتغل على أي حجم شاشة وأي عدد خانات.
        """
        key = self.cfg["slot_key"]
        for _ in range(2):
            self.press_key(key)
            if not self.sleep(0.5):
                return False
            cs = self.frame_centers(sct)
            if len(cs) == 1:
                self.rod_x = cs[0]
                self.logmsg.emit(f"عرفت مكان خانة الصنارة ({key}) على الشاشة: x {int(cs[0])}")
                return True
        return False

    def is_equipped(self, sct):
        """الصنارة بالإيد = الإطار الأبيض على خانة الصنارة نفسها، مش على أي خانة."""
        r = self.slot_rect()
        centers = self.frame_centers(sct)
        if centers:
            if self.rod_x is not None:
                want, tol = self.rod_x, 30 * SK
            else:
                want, tol = r["left"] + r["width"] / 2.0, self.cfg["slot_step"] * 0.5
            return any(abs(c - want) <= tol for c in centers)
        try:
            return detect_equipped(np.asarray(sct.grab(r)))
        except Exception:
            return False

    def try_locate(self, sct):
        """دوّر على الصندوق الأحمر بكل الشاشة. إذا لقيناه بمكان جديد حدّث الإعدادات."""
        img, ox, oy = self.grab_screen(sct, 0.25, 1.0)
        found = locate_box(img)
        if not found:
            return False
        l, r, y = found
        l += ox
        y += oy
        width = (r - l + ox) * BOX_TO_TRACK
        R = int(round(l + width))
        c = self.cfg
        if abs(c["track_left"] - l) > 4 or abs(c["track_y"] - y) > 4 or abs(c["track_right"] - R) > 8:
            c["track_left"], c["track_right"], c["track_y"] = int(l), R, int(y)
            self.g = geometry(c)
            self.located.emit(int(l), R, int(y))
            self.logmsg.emit(f"لقيت الشريط بمكان جديد: x {l}-{R}, y {y}")
        return True

    def emit_preview(self, img, det):
        now = time.perf_counter()
        if now - self._last_prev > 0.066:
            self._last_prev = now
            self.preview.emit(img[:, :, :3].copy(), det)

    # ---------- المراحل ----------
    def ensure_rod(self, sct):
        if not self.cfg["auto_equip"]:
            return True
        if self.rod_x is None and self.learn_rod(sct):
            return True
        for _ in range(3):
            if self.is_equipped(sct):
                return True
            self.logmsg.emit(f"الصنارة مش بالإيد -> كبس {self.cfg['slot_key']}")
            self.press_key(self.cfg["slot_key"])
            if not self.sleep(0.5):
                return False
        ok = self.is_equipped(sct)
        if not ok:
            self.logmsg.emit("ما قدرت أتأكد إنه الصنارة بالإيد. رح أكمّل وأجرّب.")
        return True

    def cast(self, sct):
        """hold -> راقب الشريط الأزرق -> release وهو مليان."""
        c, g = self.cfg, self.g
        self.status.emit({"phase": "رمي"})
        self.hold(False)
        time.sleep(0.05)
        self.hold(True)
        t0 = time.perf_counter()
        seen, dipped, last = False, False, None
        released_on = None
        while True:
            if self.stopped():
                self.hold(False)
                return False
            el = time.perf_counter() - t0
            g = self.g
            fill = detect_cast_fill(np.asarray(sct.grab(g["cast_grab"])), g)
            if fill is None and not seen and el > 0.25:
                # مش بمكانه المتوقع: دوّر عليه بكل الشاشة
                img, ox, oy = self.grab_screen(sct, 0.3, 1.0)
                cb = locate_cast(img)
                if cb:
                    cl, cr, cy = cb[0] + ox, cb[1] + ox, cb[2] + oy
                    g["cast_l"], g["cast_r"], g["cast_y"] = cl, max(cr, cl + 50), cy
                    g["cast_grab"] = {"left": cl - 4, "top": cy - 14, "width": g["cast_r"] - cl + 8, "height": 28}
                    self.logmsg.emit(f"لقيت شريط الرمي: x {cl}-{cr}, y {cy}")
                    continue
            if fill is not None:
                seen = True
                if fill < c["cast_target"] - 0.15:
                    dipped = True
                rising = last is not None and fill > last
                if dipped and rising and fill >= c["cast_target"]:
                    released_on = fill
                    break
                last = fill
            if not seen and el > 1.5:
                released_on = None  # ما ظهر الشريط: release بعد وقت ثابت
                break
            if el > c["cast_timeout"]:
                break
            time.sleep(0.005)
        self.hold(False)
        self.stats["casts"] += 1
        if released_on is not None:
            self.logmsg.emit(f"رميت على {released_on * 100:.0f}%")
        else:
            self.logmsg.emit("رميت (ما شفت شريط الرمي بوضوح)")
        return True

    def wait_bite(self, sct):
        """يرجّع True (عضّت) / False (ما عضّت) / "escaped" (هربت قبل الشريط) / None (وقف)."""
        self.status.emit({"phase": "استنى السمكة"})
        t0 = time.perf_counter()
        hits = 0
        last_search = 0.0
        last_toast = 0.0
        toast_armed = False   # ما منصدّق الرسالة إلا بعد ما نشوف الشاشة بدونها (عشان رسالة قديمة)
        while time.perf_counter() - t0 < self.cfg["bite_wait"]:
            if self.stopped():
                return None
            now = time.perf_counter()
            if self.cfg["auto_locate"] and now - last_search > 0.12:
                last_search = now
                self.try_locate(sct)
            if self.cfg["detect_escape"] and now - last_toast > 0.25:
                last_toast = now
                top, _, _ = self.grab_screen(sct, 0.0, 0.35)
                if detect_error_toast(top):
                    if toast_armed:
                        return "escaped"
                else:
                    toast_armed = True
            img = self.grab_game(sct)
            det = detect_game(img, self.g)
            self.emit_preview(img, det)
            hits = hits + 1 if det["track"] else 0
            if hits >= 2:
                return True
            if int(time.perf_counter() - t0) % 5 == 0:
                self.status.emit({"phase": f"استنى السمكة  {int(time.perf_counter() - t0)}s"})
            time.sleep(0.02)
        return False

    def play(self, sct):
        """التحكم اللحظي (موازنة). يرجّع 'caught' / 'lost' / 'stopped'."""
        c = self.cfg
        hold_dir = 1 if c["hold_right"] else -1
        w = self.g["R"] - self.g["L"]
        half_w = 140.5 * self.g["scale"]
        tr = Tracker(V=c["box_speed"], L=c["latency"], deadzone=c["deadzone"],
                     lead=c["mk_lead"], hold_dir=hold_dir)
        best_prog = last_prog = 0.0
        gone_since = None
        frames, fps_t, fps = 0, time.perf_counter(), 0.0
        clicks = 0
        tele = []
        t0 = time.perf_counter()

        while True:
            if self.stopped():
                self.hold(False)
                return "stopped"
            now = time.perf_counter()
            img = self.grab_game(sct)
            det = detect_game(img, self.g)
            self.emit_preview(img, det)

            if not det["track"]:
                self.hold(False)
                if gone_since is None:
                    gone_since = now
                elif now - gone_since >= (c["end_confirm"] if best_prog >= 0.5 else max(1.2, c["end_confirm"])):
                    # تقدم قليل -> استنى أكثر قبل ما نحكي ضاعت (ممكن الكشف رجف لحظة)
                    result = "caught" if max(last_prog, best_prog * 0.98) >= c["win_threshold"] else "lost"
                    self.finish_game(tr, tele, result, clicks, now - t0)
                    return result
                continue
            gone_since = None
            if det["progress"] > 0:
                last_prog = det["progress"]
                best_prog = max(best_prog, last_prog)

            box, mk = det["box"], det["marker"]
            if box is not None and det["box_l"] is not None:
                half_w = (det["box_r"] - det["box_l"]) / 2.0
            want = tr.update(now, box, mk, half_w, w)
            if want != self._holding:
                clicks += 1
            self.hold(want)
            if len(tele) < 20000:
                tele.append((round(now - t0, 4), box, mk, int(self._holding), round(last_prog, 3),
                             round(tr.L * 1000), round(tr.V)))

            frames += 1
            if now - fps_t >= 0.25:
                fps = frames / (now - fps_t)
                frames, fps_t = 0, now
                self.status.emit({"phase": "صيد", "fps": fps, "progress": last_prog,
                                  "holding": self._holding, "lat": tr.L, "speed": tr.V, **self.stats})

    def finish_game(self, tr, tele, result, clicks, dur):
        """احفظ اللي تعلّمه (سرعة الصندوق والتأخير) وسجل الجولة للتحليل."""
        if tr.l_samples >= 3:
            self.cfg["latency"] = round(min(0.2, max(0.01, tr.L)), 3)
        if 200 < tr.V < 5000:
            self.cfg["box_speed"] = round(tr.V, 1)
        self.learned.emit(self.cfg["latency"], self.cfg["box_speed"])
        self.logmsg.emit(f"الجولة: {dur:.1f}s، {clicks / max(dur, 0.1):.0f} ضغطة/ث، "
                         f"تأخير {tr.L * 1000:.0f}ms، سرعة الصندوق {tr.V:.0f}px/s")
        try:
            d = os.path.join(SETTINGS_DIR, "logs")
            os.makedirs(d, exist_ok=True)
            fn = os.path.join(d, time.strftime("game_%Y%m%d_%H%M%S_") + result + ".csv")
            with open(fn, "w", encoding="utf-8") as f:
                f.write("t,box,marker,hold,progress,latency_ms,speed\n")
                for row in tele:
                    f.write(",".join("" if v is None else str(round(v, 1) if isinstance(v, float) else v)
                                     for v in row) + "\n")
            logs = sorted(x for x in os.listdir(d) if x.endswith(".csv"))
            for old in logs[:-30]:
                os.remove(os.path.join(d, old))
        except Exception as e:
            self.logmsg.emit(f"ما قدرت أحفظ سجل الجولة: {e!r}")

    def run(self):
        mode = "معاينة (بدون ضغط)" if self.dry else "تشغيل"
        self.logmsg.emit(f"بلّشت - {mode}. للإيقاف: {key_name(self.cfg['stop_vk'])} "
                         f"أو {key_name(self.cfg['start_vk'])} أو الماوس للزاوية فوق-يسار.")
        try:
            with mss.mss() as sct:
                self.mon = sct.monitors[1]
                global SK
                SK = min(1.6, max(0.5, self.mon["height"] / 1080.0))
                if abs(SK - 1.0) > 0.05:
                    self.logmsg.emit(f"الشاشة {self.mon['width']}x{self.mon['height']}: القياسات x{SK:.2f}")
                if self.dry:
                    self.preview_loop(sct)
                else:
                    self.main_loop(sct)
        except Exception as e:  # ما بدنا البرنامج يسكّر بصمت
            self.logmsg.emit(f"خطأ: {e!r}")
        finally:
            self.hold(False)
            self.status.emit({"phase": "واقف", **self.stats})
            self.logmsg.emit(f"وقفت. صيدات: {self.stats['caught']} - ضاعت: {self.stats['lost']}")

    def preview_loop(self, sct):
        last_search = 0.0
        while not self.stopped():
            now = time.perf_counter()
            if self.cfg["auto_locate"] and now - last_search > 0.12:
                last_search = now
                self.try_locate(sct)
            img = self.grab_game(sct)
            det = detect_game(img, self.g)
            fill = detect_cast_fill(np.asarray(sct.grab(self.g["cast_grab"])), self.g)
            eq = self.is_equipped(sct)
            self.emit_preview(img, det)
            self.status.emit({"phase": "معاينة", "cast_fill": fill, "equipped": eq,
                              "progress": det["progress"], **self.stats})
            time.sleep(0.03)

    def game_visible(self, sct):
        return detect_game(self.grab_game(sct), self.g)["track"]

    def main_loop(self, sct):
        while not self.stopped():
            # حماية: إذا اللعبة لسا عالشاشة ممنوع نرمي، كمّل لعب
            if self.game_visible(sct):
                self.logmsg.emit("الشريط لسا ظاهر -> بكمّل لعب بدل ما أرمي")
                result = self.play(sct)
                if result == "stopped":
                    break
                self.stats[result] += 1
                self.logmsg.emit("صدت سمكة" if result == "caught" else "ضاعت السمكة")
                continue
            if not self.ensure_rod(sct):
                break
            if not self.cast(sct):
                break
            bite = self.wait_bite(sct)
            if bite is None:
                break
            if bite == "escaped":
                self.stats["lost"] += 1
                self.logmsg.emit("السمكة هربت قبل ما يطلع الشريط -> برمي من جديد")
                self.status.emit({"phase": "هربت", **self.stats})
                if not self.sleep(1.0):
                    break
                continue
            if not bite:
                self.logmsg.emit("ما عضّت ولا سمكة -> برمي من جديد")
                continue
            self.logmsg.emit("عضّت! بلّشت اللعب")
            result = self.play(sct)
            if result == "stopped":
                break
            self.stats[result] += 1
            self.logmsg.emit("صدت سمكة" if result == "caught" else "ضاعت السمكة")
            self.status.emit({"phase": "صدت" if result == "caught" else "ضاعت", **self.stats})
            if not self.sleep(self.cfg["post_catch"] * random.uniform(0.85, 1.2)):
                break


# =============================================================================
#  تحديد الشريط بالماوس
# =============================================================================
class RegionPicker(QtWidgets.QWidget):
    picked = QtCore.pyqtSignal(int, int, int, int)

    def __init__(self):
        super().__init__(None, QtCore.Qt.FramelessWindowHint | QtCore.Qt.WindowStaysOnTopHint | QtCore.Qt.Tool)
        self.setAttribute(QtCore.Qt.WA_TranslucentBackground)
        self.setCursor(QtCore.Qt.CrossCursor)
        geo = QtWidgets.QApplication.primaryScreen().geometry()
        self.setGeometry(geo)
        self.p0 = self.p1 = None

    def paintEvent(self, e):
        p = QtGui.QPainter(self)
        p.fillRect(self.rect(), QtGui.QColor(0, 0, 0, 90))
        p.setPen(QtGui.QColor("#e8e8e8"))
        p.setFont(QtGui.QFont("Segoe UI", 14))
        p.drawText(self.rect().adjusted(0, 60, 0, 0), QtCore.Qt.AlignHCenter | QtCore.Qt.AlignTop,
                   "ارسم مستطيل على الشريط البني من أوله لآخره (والصيد شغّال). Esc للإلغاء")
        if self.p0 and self.p1:
            r = QtCore.QRect(self.p0, self.p1).normalized()
            p.setCompositionMode(QtGui.QPainter.CompositionMode_Clear)
            p.fillRect(r, QtCore.Qt.transparent)
            p.setCompositionMode(QtGui.QPainter.CompositionMode_SourceOver)
            p.setPen(QtGui.QPen(QtGui.QColor("#4ea1ff"), 2))
            p.drawRect(r)

    def mousePressEvent(self, e):
        self.p0 = self.p1 = e.pos()
        self.update()

    def mouseMoveEvent(self, e):
        self.p1 = e.pos()
        self.update()

    def mouseReleaseEvent(self, e):
        r = QtCore.QRect(self.p0, e.pos()).normalized()
        self.close()
        if r.width() > 100:
            tl = self.mapToGlobal(r.topLeft())
            self.picked.emit(tl.x(), tl.y(), r.width(), r.height())

    def keyPressEvent(self, e):
        if e.key() == QtCore.Qt.Key_Escape:
            self.close()


# =============================================================================
#  الواجهة
# =============================================================================
QSS = """
* { font-family: 'Segoe UI'; font-size: 13px; }
QWidget#root { background: #15171a; }
QLabel { color: #d9dde3; }
QLabel#title { font-size: 20px; font-weight: 600; color: #f2f4f7; }
QLabel#sub { color: #7d8590; font-size: 12px; }
QLabel#phase { font-size: 22px; font-weight: 600; color: #f2f4f7; }
QLabel#num { font-size: 22px; font-weight: 600; color: #f2f4f7; }
QLabel#numlbl { color: #7d8590; font-size: 11px; }
QFrame#card { background: #1d2024; border: 1px solid #2a2e34; border-radius: 10px; }
QLabel#cardtitle { color: #9aa4b0; font-size: 12px; font-weight: 600; }
QPushButton { background: #262a30; color: #d9dde3; border: 1px solid #343a42; border-radius: 7px; padding: 8px 14px; }
QPushButton:hover { background: #2e333a; }
QPushButton:disabled { color: #59606a; border-color: #262a30; }
QPushButton#primary { background: #2f6fde; border: none; color: white; font-weight: 600; }
QPushButton#primary:hover { background: #3a7bea; }
QPushButton#danger { background: #a83a3a; border: none; color: white; font-weight: 600; }
QPushButton#danger:hover { background: #b84545; }
QSpinBox, QDoubleSpinBox, QComboBox { background: #15171a; color: #e6e9ee; border: 1px solid #343a42; border-radius: 6px; padding: 4px 6px; min-width: 80px; }
QCheckBox { color: #d9dde3; }
QPlainTextEdit { background: #121417; color: #b9c0c8; border: 1px solid #2a2e34; border-radius: 8px; font-family: Consolas; font-size: 12px; }
QProgressBar { background: #121417; border: 1px solid #2a2e34; border-radius: 5px; height: 10px; text-align: center; color: transparent; }
QProgressBar::chunk { background: #e8e8e8; border-radius: 4px; }
QTabWidget::pane { border: none; }
QTabBar::tab { background: transparent; color: #7d8590; padding: 8px 14px; border: none; }
QTabBar::tab:selected { color: #f2f4f7; border-bottom: 2px solid #2f6fde; }
"""


def card(title):
    f = QtWidgets.QFrame()
    f.setObjectName("card")
    v = QtWidgets.QVBoxLayout(f)
    v.setContentsMargins(14, 12, 14, 14)
    v.setSpacing(8)
    if title:
        t = QtWidgets.QLabel(title)
        t.setObjectName("cardtitle")
        v.addWidget(t)
    return f, v


class StripView(QtWidgets.QLabel):
    """معاينة حيّة للشريط مع اللي شايفه البرنامج."""

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(90)
        self.setAlignment(QtCore.Qt.AlignCenter)
        self.setText("المعاينة بتظهر هون لما تشغّل")
        self.setStyleSheet("background:#121417; border:1px solid #2a2e34; border-radius:8px; color:#59606a;")

    def show_frame(self, rgb_bgr, det):
        a = np.ascontiguousarray(rgb_bgr[:, :, ::-1])
        h, w, _ = a.shape
        qi = QtGui.QImage(a.data, w, h, 3 * w, QtGui.QImage.Format_RGB888).copy()
        pm = QtGui.QPixmap.fromImage(qi).scaled(self.width() - 4, self.height() - 4,
                                                QtCore.Qt.IgnoreAspectRatio, QtCore.Qt.FastTransformation)
        sx = pm.width() / w
        p = QtGui.QPainter(pm)
        if det.get("box_l") is not None:
            p.setPen(QtGui.QPen(QtGui.QColor("#4ea1ff"), 2))
            x0 = (det["box_l"] + 4) * sx
            x1 = (det["box_r"] + 4) * sx
            p.drawRect(QtCore.QRectF(x0, 2, x1 - x0, pm.height() * 0.55))
        if det.get("marker") is not None:
            p.setPen(QtGui.QPen(QtGui.QColor("#ffd24a"), 2))
            xm = (det["marker"] + 4) * sx
            p.drawLine(QtCore.QPointF(xm, 0), QtCore.QPointF(xm, pm.height() * 0.6))
        p.end()
        self.setPixmap(pm)


class MainWindow(QtWidgets.QWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName("root")
        self.setWindowTitle("GhostFish")
        self.setLayoutDirection(QtCore.Qt.RightToLeft)
        self.engine = None
        self.cfg = load_settings()
        self.w = {}
        self._build()
        self._apply_cfg(self.cfg)
        self.setStyleSheet(QSS)
        self.resize(820, 720)
        self._log("أهلا. افتح Roblox على ماب «تجمع العرب» وخلّي الشاشة 1920x1080.")

        # زر التشغيل/الإيقاف من أي مكان (حتى وRoblox قدّام)
        self._hk = QtCore.QTimer(self)
        self._hk.timeout.connect(self._poll_hotkey)
        self._hk.start(60)
        self._f7 = False
        # التقاط زر جديد
        self._cap_key = None
        self._cap_timer = QtCore.QTimer(self)
        self._cap_timer.timeout.connect(self._poll_capture)
        self._update_key_labels()

    # ---------- بناء ----------
    def _build(self):
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)

        head = QtWidgets.QHBoxLayout()
        tv = QtWidgets.QVBoxLayout()
        t = QtWidgets.QLabel("GhostFish")
        t.setObjectName("title")
        s = QtWidgets.QLabel("صياد تلقائي - تجمع العرب")
        s.setObjectName("sub")
        tv.addWidget(t)
        tv.addWidget(s)
        head.addLayout(tv)
        head.addStretch(1)
        self.btn_start = QtWidgets.QPushButton("تشغيل  F7")
        self.btn_start.setObjectName("primary")
        self.btn_preview = QtWidgets.QPushButton("معاينة بدون ضغط")
        self.btn_stop = QtWidgets.QPushButton("إيقاف  F8")
        self.btn_stop.setObjectName("danger")
        self.btn_stop.setEnabled(False)
        for b in (self.btn_start, self.btn_preview, self.btn_stop):
            head.addWidget(b)
        root.addLayout(head)
        self.btn_start.clicked.connect(lambda: self.start(False))
        self.btn_preview.clicked.connect(lambda: self.start(True))
        self.btn_stop.clicked.connect(self.stop)

        # الحالة
        st, sv = card(None)
        row = QtWidgets.QHBoxLayout()
        self.lbl_phase = QtWidgets.QLabel("واقف")
        self.lbl_phase.setObjectName("phase")
        row.addWidget(self.lbl_phase)
        row.addStretch(1)
        self.nums = {}
        for key, txt in (("caught", "صيدات"), ("lost", "ضاعت"), ("casts", "رميات"), ("fps", "FPS")):
            box = QtWidgets.QVBoxLayout()
            n = QtWidgets.QLabel("0")
            n.setObjectName("num")
            n.setAlignment(QtCore.Qt.AlignCenter)
            l = QtWidgets.QLabel(txt)
            l.setObjectName("numlbl")
            l.setAlignment(QtCore.Qt.AlignCenter)
            box.addWidget(n)
            box.addWidget(l)
            row.addSpacing(18)
            row.addLayout(box)
            self.nums[key] = n
        sv.addLayout(row)
        self.prog = QtWidgets.QProgressBar()
        self.prog.setRange(0, 100)
        self.prog.setValue(0)
        sv.addWidget(self.prog)
        self.lbl_extra = QtWidgets.QLabel("")
        self.lbl_extra.setObjectName("sub")
        sv.addWidget(self.lbl_extra)
        root.addWidget(st)

        # المعاينة
        pv, pvl = card("اللي شايفه البرنامج  (أزرق = الصندوق، أصفر = السمكة)")
        self.strip = StripView()
        self.strip.setLayoutDirection(QtCore.Qt.LeftToRight)
        pvl.addWidget(self.strip)
        root.addWidget(pv)

        # التبويبات
        tabs = QtWidgets.QTabWidget()
        tabs.addTab(self._tab_main(), "الأساسي")
        tabs.addTab(self._tab_adv(), "متقدّم")
        self.log = QtWidgets.QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(400)
        self.log.setLayoutDirection(QtCore.Qt.RightToLeft)
        tabs.addTab(self.log, "السجل")
        root.addWidget(tabs, 1)

    def _form(self):
        w = QtWidgets.QWidget()
        f = QtWidgets.QFormLayout(w)
        f.setContentsMargins(4, 10, 4, 4)
        f.setHorizontalSpacing(16)
        f.setVerticalSpacing(10)
        return w, f

    def _spin(self, key, lo, hi, step=1.0, dec=0):
        if dec == 0 and isinstance(DEFAULTS[key], int):
            s = QtWidgets.QSpinBox()
            s.setRange(int(lo), int(hi))
        else:
            s = QtWidgets.QDoubleSpinBox()
            s.setRange(lo, hi)
            s.setDecimals(dec)
            s.setSingleStep(step)
        s.setLayoutDirection(QtCore.Qt.LeftToRight)
        self.w[key] = s
        return s

    def _tab_main(self):
        w, f = self._form()
        pick = QtWidgets.QPushButton("حدّد الشريط بالماوس")
        pick.clicked.connect(self.pick_region)
        self.lbl_region = QtWidgets.QLabel("")
        self.lbl_region.setObjectName("sub")
        hb = QtWidgets.QHBoxLayout()
        hb.addWidget(pick)
        hb.addWidget(self.lbl_region)
        hb.addStretch(1)
        f.addRow("مكان الشريط", hb)
        al = QtWidgets.QCheckBox("دوّر على الشريط لحالك بكل الشاشة (لو Roblox مش full screen)")
        self.w["auto_locate"] = al
        f.addRow("", al)
        de = QtWidgets.QCheckBox("إذا طلعت «السمكة هربت» قبل الشريط، ارمي فوراً")
        self.w["detect_escape"] = de
        f.addRow("", de)

        cb = QtWidgets.QComboBox()
        cb.addItems([str(i) for i in range(1, 10)] + ["0"])
        self.w["slot_key"] = cb
        f.addRow("خانة الصنارة", cb)
        ae = QtWidgets.QCheckBox("ارجع امسك الصنارة لحالك بعد كل صيدة")
        self.w["auto_equip"] = ae
        f.addRow("", ae)

        self.btn_key = {}
        for k, label in (("start_vk", "زر التشغيل"), ("stop_vk", "زر الإيقاف")):
            b = QtWidgets.QPushButton()
            b.setMinimumWidth(150)
            b.clicked.connect(lambda _=False, k=k: self._begin_capture(k))
            self.btn_key[k] = b
            kb = QtWidgets.QHBoxLayout()
            kb.addWidget(b)
            kb.addStretch(1)
            f.addRow(label, kb)
        hint = QtWidgets.QLabel("كبسة على الزر وبعدين اكبس الزر اللي بدك إياه. Esc للإلغاء.")
        hint.setObjectName("sub")
        f.addRow("", hint)
        f.addRow("قوة الرمي (0.5 - 1)", self._spin("cast_target", 0.5, 1.0, 0.01, 2))
        f.addRow("أقصى انتظار للسمكة (ثانية)", self._spin("bite_wait", 20, 600, 10, 0))
        f.addRow("استراحة بعد الصيدة (ثانية)", self._spin("post_catch", 0.5, 15, 0.5, 1))

        bb = QtWidgets.QHBoxLayout()
        save = QtWidgets.QPushButton("حفظ الإعدادات")
        save.clicked.connect(self.save)
        reset = QtWidgets.QPushButton("رجّع الافتراضي")
        reset.clicked.connect(self.reset)
        bb.addWidget(save)
        bb.addWidget(reset)
        bb.addStretch(1)
        f.addRow("", bb)
        return w

    def _tab_adv(self):
        w, f = self._form()
        f.addRow("تأخير اللعبة (ثانية) - بيتعلّمه لحاله", self._spin("latency", 0.0, 0.25, 0.005, 3))
        f.addRow("سرعة الصندوق (px/s) - بيتعلّمها لحاله", self._spin("box_speed", 200, 5000, 50, 0))
        f.addRow("توقّع حركة السمكة (0 = لا)", self._spin("mk_lead", 0.0, 2.0, 0.1, 1))
        f.addRow("منطقة الهدوء (بكسل)", self._spin("deadzone", 0, 60))
        hr = QtWidgets.QCheckBox("hold = الصندوق يمين")
        self.w["hold_right"] = hr
        f.addRow("", hr)
        f.addRow("تأكيد نهاية اللعبة (ثانية)", self._spin("end_confirm", 0.1, 2.0, 0.05, 2))
        f.addRow("نسبة التقدم للنجاح", self._spin("win_threshold", 0.3, 1.0, 0.05, 2))
        f.addRow("الشريط: يسار", self._spin("track_left", 0, 7680))
        f.addRow("الشريط: يمين", self._spin("track_right", 0, 7680))
        f.addRow("الشريط: ارتفاع", self._spin("track_y", 0, 4320))
        f.addRow("خانة 1: x", self._spin("slot1_x", 0, 7680))
        f.addRow("خانة 1: y", self._spin("slot_y", 0, 4320))
        f.addRow("عرض الخانة", self._spin("slot_step", 20, 300, 0.5, 1))
        return w

    # ---------- إعدادات ----------
    def _apply_cfg(self, cfg):
        for k, wd in self.w.items():
            v = cfg[k]
            if isinstance(wd, QtWidgets.QCheckBox):
                wd.setChecked(bool(v))
            elif isinstance(wd, QtWidgets.QComboBox):
                wd.setCurrentIndex(max(0, wd.findText(str(v))))
            else:
                wd.setValue(v)
        self._show_region()

    def _gather(self):
        c = dict(self.cfg)
        for k, wd in self.w.items():
            if isinstance(wd, QtWidgets.QCheckBox):
                c[k] = wd.isChecked()
            elif isinstance(wd, QtWidgets.QComboBox):
                c[k] = wd.currentText()
            else:
                c[k] = type(DEFAULTS[k])(wd.value())
        return c

    def _show_region(self):
        c = self._gather() if self.w else self.cfg
        self.lbl_region.setText(f"x {c['track_left']} - {c['track_right']}   y {c['track_y']}")

    def save(self):
        self.cfg = self._gather()
        save_settings(self.cfg)
        self._log("انحفظت الإعدادات.")

    def reset(self):
        self.cfg = dict(DEFAULTS)
        self._apply_cfg(self.cfg)
        self._update_key_labels()
        self._log("رجعت للإعدادات الافتراضية (ما انحفظت لسا).")

    def pick_region(self):
        self.picker = RegionPicker()
        self.picker.picked.connect(self._on_picked)
        self.picker.show()
        self.picker.activateWindow()

    def _on_learned(self, lat, speed):
        self.w["latency"].setValue(lat)
        self.w["box_speed"].setValue(speed)
        self.cfg = self._gather()
        save_settings(self.cfg)

    def _on_located(self, l, r, y):
        self.w["track_left"].setValue(l)
        self.w["track_right"].setValue(r)
        self.w["track_y"].setValue(y)
        self._show_region()
        self.cfg = self._gather()
        save_settings(self.cfg)

    def _on_picked(self, x, y, w, h):
        self.w["track_left"].setValue(x)
        self.w["track_right"].setValue(x + w)
        self.w["track_y"].setValue(y + h // 2)
        self._show_region()
        self._log(f"الشريط: x {x}-{x + w}, y {y + h // 2}. جرّب «معاينة» وتأكد إنه الأزرق والأصفر صح.")

    # ---------- تشغيل ----------
    def start(self, dry):
        if self.engine and self.engine.isRunning():
            return
        self.cfg = self._gather()
        save_settings(self.cfg)
        self.engine = Engine(self.cfg, dry_run=dry)
        self.engine.status.connect(self.on_status)
        self.engine.logmsg.connect(self._log)
        self.engine.preview.connect(self.strip.show_frame)
        self.engine.located.connect(self._on_located)
        self.engine.learned.connect(self._on_learned)
        self.engine.finished.connect(self.on_finished)
        self.btn_start.setEnabled(False)
        self.btn_preview.setEnabled(False)
        self.btn_stop.setEnabled(True)
        self.engine.start()

    def stop(self):
        if self.engine:
            self.engine.request_stop()

    def on_finished(self):
        self.btn_start.setEnabled(True)
        self.btn_preview.setEnabled(True)
        self.btn_stop.setEnabled(False)

    # ---------- أزرار التحكم ----------
    def _update_key_labels(self):
        s, p = key_name(self.cfg["start_vk"]), key_name(self.cfg["stop_vk"])
        self.btn_start.setText(f"تشغيل  {s}")
        self.btn_stop.setText(f"إيقاف  {p}")
        for k, b in self.btn_key.items():
            if self._cap_key != k:
                b.setText(key_name(self.cfg[k]))

    def _begin_capture(self, k):
        if not HAVE_WIN32 or (self.engine and self.engine.isRunning()):
            self._log("وقّف الصيد أول وبعدين غيّر الزر.")
            return
        self._cap_key = k
        self._cap_wait_release = True
        self.btn_key[k].setText("اكبس الزر هلأ...")
        self._cap_timer.start(20)

    def _end_capture(self):
        self._cap_timer.stop()
        self._cap_key = None
        self._update_key_labels()

    def _poll_capture(self):
        codes = [vk for vk in range(0x08, 0xFF) if vk not in _VK_SKIP]
        if self._cap_wait_release:
            # استنى لحد ما كل الأزرار تنترك (عشان ما ناخد زر كان مكبوس من قبل)
            if not any(key_down(vk) for vk in codes):
                self._cap_wait_release = False
            return
        if key_down(0x1B):  # Esc
            self._log("انلغى تغيير الزر.")
            self._end_capture()
            return
        for vk in codes:
            if key_down(vk):
                k = self._cap_key
                other = "stop_vk" if k == "start_vk" else "start_vk"
                slot_vk = 0x30 + int(self._gather()["slot_key"])
                if vk == self.cfg[other] or vk == slot_vk:
                    why = "للزر التاني" if vk == self.cfg[other] else "لخانة الصنارة (البرنامج بيكبسه لحاله)"
                    self._log(f"{key_name(vk)} مستعمل {why}. اختار زر غيره.")
                    self._cap_wait_release = True
                    return
                self.cfg = self._gather()
                self.cfg[k] = vk
                save_settings(self.cfg)
                self._f7 = True  # ما تشغّل من نفس الكبسة
                self._log(f"صار {'التشغيل' if k == 'start_vk' else 'الإيقاف'} على زر {key_name(vk)} (انحفظ).")
                self._end_capture()
                return

    def _poll_hotkey(self):
        if not HAVE_WIN32 or self._cap_key:
            return
        down = key_down(self.cfg["start_vk"])
        if down and not self._f7:
            if self.engine and self.engine.isRunning():
                self.stop()
            else:
                self.start(False)
        self._f7 = down

    def on_status(self, d):
        if "phase" in d:
            self.lbl_phase.setText(d["phase"])
        for k in ("caught", "lost", "casts"):
            if k in d:
                self.nums[k].setText(str(d[k]))
        if "fps" in d:
            self.nums["fps"].setText(f"{d['fps']:.0f}")
        if "progress" in d:
            self.prog.setValue(int(d["progress"] * 100))
        extra = []
        if "holding" in d:
            extra.append("الماوس: " + ("ماسك" if d["holding"] else "فالت"))
        if "lat" in d:
            extra.append(f"تأخير: {d['lat'] * 1000:.0f}ms   سرعة الصندوق: {d['speed']:.0f}")
        if "equipped" in d:
            extra.append("الصنارة: " + ("بالإيد" if d["equipped"] else "مش بالإيد"))
        if "cast_fill" in d:
            cf = d["cast_fill"]
            extra.append("شريط الرمي: " + (f"{cf * 100:.0f}%" if cf is not None else "مش ظاهر"))
        if extra:
            self.lbl_extra.setText("    ".join(extra))

    def _log(self, msg):
        self.log.appendPlainText(time.strftime("[%H:%M:%S]  ") + msg)

    def closeEvent(self, e):
        if self.engine and self.engine.isRunning():
            self.engine.request_stop()
            self.engine.wait(2000)
        e.accept()


def main():
    app = QtWidgets.QApplication(sys.argv)
    win = MainWindow()
    win.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
