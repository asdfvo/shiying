# -*- coding: utf-8 -*-
"""
桌面右侧「666大王 · 操作直播」悬浮小窗（美化版 + 与主窗口对话互通）。

三块信息：
  1. 状态卡片：当前步骤 / 正在做什么 / 进度条 / 暂停(F9)·退出(F10)
  2. 思考过程：666大王的实时思考要点
  3. 对话区：直接镜像 WorkBuddy 主窗口当前会话（读会话转录 jsonl），
             并且在这里发消息 = 真正在主窗口输入框里输入并回车（wbbridge.py）

依赖：customtkinter（D:/python 已安装）
"""
import ctypes
import datetime
import glob
import json
import os
import re
import threading
import time
import tkinter as tk

import customtkinter as ctk

import wbbridge

BASE = os.path.dirname(os.path.abspath(__file__))
STATE_FILE = os.path.join(BASE, "state.json")

# ---------- 配色（深色 · 靛蓝强调） ----------
BG = "#0B0D13"
CARD = "#141924"
CARD_BORDER = "#222B3D"
INSET = "#0F131C"
TEXT = "#E9EEF7"
TEXT_SOFT = "#C3CDDC"
MUTED = "#8792A6"
DIM = "#5C6679"
ACCENT = "#5B8DEF"
ACCENT_HOVER = "#6F9BF2"
ACCENT_SOFT = "#1B2942"
GREEN = "#3DDC97"
AMBER = "#F5B544"
AMBER_BG = "#3B2D12"
RED = "#FF7A7A"
RED_BG = "#3A1E24"
USER_BG = "#22385C"
USER_FG = "#DDE9FF"
AI_BG = "#1A2232"
AI_FG = "#D8E2F0"

VK_F9 = 0x78   # 暂停 / 继续
VK_F10 = 0x79  # 退出

def _detect_session_dir():
    """
    找到 WorkBuddy 桌面版的会话转录目录（里面是 <会话id>.jsonl）。

    优先顺序：
      1. 环境变量 OPLIVE_SESSION_DIR —— 手动指定
      2. ~/.workbuddy/projects/ 下最近有会话更新的那个项目目录（通常就是当前项目）
    找不到时返回空字符串，小窗仍可显示状态，只是对话区等不到主窗口消息。
    """
    env = os.environ.get("OPLIVE_SESSION_DIR", "").strip()
    if env:
        return env
    root = os.path.join(os.path.expanduser("~"), ".workbuddy", "projects")
    best, best_mtime = "", 0.0
    try:
        for d in glob.glob(os.path.join(root, "*")):
            if not os.path.isdir(d):
                continue
            for f in glob.glob(os.path.join(d, "*.jsonl")):
                try:
                    mt = os.path.getmtime(f)
                except OSError:
                    continue
                if mt > best_mtime:
                    best, best_mtime = d, mt
    except Exception:
        pass
    return best


# 会话转录目录（对话区从这里镜像主窗口的对话）
SESSION_DIR = _detect_session_dir()
MAX_BUBBLES = 30


def read_state():
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"current": "准备中…", "step": "", "think": [], "history": [], "chat": [],
                "done": False, "paused": False, "stopped": False}


def write_state(st):
    tmp = STATE_FILE + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(st, f, ensure_ascii=False, indent=1)
        for _ in range(15):
            try:
                os.replace(tmp, STATE_FILE)
                return
            except PermissionError:
                time.sleep(0.02)
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(st, f, ensure_ascii=False, indent=1)
    except Exception:
        pass


def append_history(st, text):
    ts = time.strftime("%H:%M:%S")
    st.setdefault("history", []).append(f"[{ts}] {text}")
    st["history"] = st["history"][-120:]


# =====================================================================
# 会话转录读取：把 WorkBuddy 主窗口当前对话镜像到小窗（增量读取）
# =====================================================================
class Transcript:
    def __init__(self):
        self.path = self._find_file()
        self.offset = 0          # 已读到的字节偏移
        self.buf = b""           # 不完整的行缓存
        self.messages = []       # [(who, text, "HH:MM"), ...]

    @staticmethod
    def _find_file():
        files = [f for f in glob.glob(os.path.join(SESSION_DIR, "*.jsonl"))
                 if "rollback" not in os.path.basename(f)]
        if not files:
            return None
        return max(files, key=os.path.getmtime)

    @staticmethod
    def _clean(text):
        """去掉 markdown 装饰，方便在小窗里纯文本展示。"""
        text = text.replace("**", "").replace("`", "")
        text = re.sub(r"^#{1,6}\s*", "", text, flags=re.M)
        return text.strip()

    @classmethod
    def parse_line(cls, raw):
        """一行 jsonl → (who, text, hh:mm) 或 None。"""
        try:
            d = json.loads(raw)
        except Exception:
            return None
        if d.get("type") != "message":
            return None
        role = d.get("role")
        content = d.get("content")
        if not isinstance(content, list):
            return None
        ts = ""
        try:
            ts = datetime.datetime.fromtimestamp(d.get("timestamp", 0) / 1000.0).strftime("%H:%M")
        except Exception:
            pass
        parts = []
        for p in content:
            if isinstance(p, dict) and p.get("type") in ("input_text", "output_text", "text"):
                parts.append(p.get("text") or "")
        full = "\n".join(parts)

        if role == "user":
            # 只取 <user_query> 里的真正用户输入；系统提醒/摘要/通知全部跳过
            m = re.search(r"<user_query>\s*(.*?)\s*</user_query>", full, flags=re.S)
            if not m:
                return None
            text = m.group(1).strip()
            if not text:
                return None
            return ("user", text, ts)

        if role == "assistant":
            text = cls._clean(full)
            if not text:
                return None
            if len(text) > 1500:
                text = text[:1500] + "…"
            return ("assistant", text, ts)
        return None

    def poll(self):
        """读新增内容，返回是否有新消息。"""
        if not self.path or not os.path.exists(self.path):
            self.path = self._find_file()
            if not self.path:
                return False
        try:
            size = os.path.getsize(self.path)
        except OSError:
            return False
        if size < self.offset:      # 文件被重建
            self.offset = 0
            self.buf = b""
        if size == self.offset:
            return False
        with open(self.path, "rb") as f:
            f.seek(self.offset)
            chunk = f.read()
            self.offset = f.tell()
        data = self.buf + chunk
        lines = data.split(b"\n")
        self.buf = lines[-1]        # 最后一行可能没写完，留待下次
        changed = False
        for b in lines[:-1]:
            if not b.strip():
                continue
            try:
                s = b.decode("utf-8", errors="ignore")
            except Exception:
                continue
            item = self.parse_line(s)
            if item:
                self.messages.append(item)
                changed = True
        if len(self.messages) > MAX_BUBBLES:
            self.messages = self.messages[-MAX_BUBBLES:]
        return changed


# =====================================================================
# 悬浮小窗
# =====================================================================
class Hud:
    def __init__(self, root):
        self.root = root
        root.title("666大王 · 操作直播")
        # 去掉系统标题栏，做成一块干净的悬浮面板（拖动顶部区域移动）
        root.overrideredirect(True)
        root.geometry("390x1080+1530+0")
        root.configure(fg_color=BG)
        root.attributes("-topmost", True)
        try:
            root.attributes("-alpha", 0.985)
        except Exception:
            pass
        root.resizable(False, False)
        self._drag = {"x": 0, "y": 0}

        self.started = time.time()
        self.last_state_sig = None
        self.last_chat_sig = None
        self.paused_local = False
        self.key_prev = {VK_F9: False, VK_F10: False}
        self.sending = False
        self.pending = None          # 乐观显示的本条用户消息 {"who","text","ts"}
        self.send_result = None      # 后台线程回传 (ok, msg, text)
        self.hint_reset_at = 0

        self.f_title = ctk.CTkFont(family="Microsoft YaHei UI", size=18, weight="bold")
        self.f_sub = ctk.CTkFont(family="Microsoft YaHei UI", size=10)
        self.f_bold = ctk.CTkFont(family="Microsoft YaHei UI", size=13, weight="bold")
        self.f_body = ctk.CTkFont(family="Microsoft YaHei UI", size=12)
        self.f_small = ctk.CTkFont(family="Microsoft YaHei UI", size=11)
        self.f_tiny = ctk.CTkFont(family="Microsoft YaHei UI", size=10)
        self.f_mono = ctk.CTkFont(family="Consolas", size=12)
        self.f_btn = ctk.CTkFont(family="Microsoft YaHei UI", size=12, weight="bold")

        self._build_ui()
        self.transcript = Transcript()
        self.transcript.poll()
        self.poll_state(force=True)
        self.render_chat(force=True)
        self.root.after(150, self._tick_keys)
        self.root.after(200, self._tick_state)
        self.root.after(600, self._tick_transcript)
        self.root.after(500, self._tick_clock)

    # ---------------- 界面搭建 ----------------
    def _card(self, parent, **kw):
        return ctk.CTkFrame(parent, fg_color=CARD, corner_radius=16,
                            border_width=1, border_color=CARD_BORDER, **kw)

    def _build_ui(self):
        root = self.root
        wrap = ctk.CTkFrame(root, fg_color=BG, corner_radius=0)
        wrap.pack(fill="both", expand=True, padx=14, pady=12)

        # ---------- 顶栏（也作为拖动区域） ----------
        head = ctk.CTkFrame(wrap, fg_color=BG, corner_radius=0, height=48)
        head.pack(fill="x", pady=(2, 10))
        head.pack_propagate(False)
        avatar = ctk.CTkLabel(head, text="大", width=38, height=38, corner_radius=13,
                              fg_color=ACCENT, text_color="#0A1222", font=self.f_title)
        avatar.pack(side="left")
        tbox = ctk.CTkFrame(head, fg_color=BG, corner_radius=0)
        tbox.pack(side="left", padx=(10, 0))
        ctk.CTkLabel(tbox, text="666大王", text_color=TEXT, font=self.f_title,
                     height=22, anchor="w").pack(anchor="w")
        sub = ctk.CTkFrame(tbox, fg_color=BG, corner_radius=0, height=16)
        sub.pack(anchor="w")
        self.live_dot = ctk.CTkLabel(sub, text="●", text_color=GREEN, font=self.f_tiny, width=12)
        self.live_dot.pack(side="left")
        self.live_txt = ctk.CTkLabel(sub, text="LIVE · 桌面操作直播", text_color=MUTED,
                                     font=self.f_tiny)
        self.live_txt.pack(side="left")
        self.clock = ctk.CTkLabel(head, text="00:00", text_color=MUTED, font=self.f_mono)
        self.clock.pack(side="right", padx=(0, 8))
        btn_close = ctk.CTkButton(head, text="✕", width=28, height=28, corner_radius=9,
                                  fg_color="transparent", hover_color="#2A1A20",
                                  text_color=DIM, font=self.f_small, border_width=0,
                                  command=self.stop_all)
        btn_close.pack(side="right")
        self._setup_drag(head)

        # ---------- 状态卡片 ----------
        card = self._card(wrap)
        card.pack(fill="x", pady=(0, 10))
        inner = ctk.CTkFrame(card, fg_color=CARD, corner_radius=0)
        inner.pack(fill="x", padx=14, pady=12)

        row = ctk.CTkFrame(inner, fg_color=CARD, corner_radius=0, height=24)
        row.pack(fill="x")
        self.pill = ctk.CTkLabel(row, text="进行中", height=22, corner_radius=8,
                                 fg_color=ACCENT_SOFT, text_color=ACCENT,
                                 font=self.f_tiny, padx=8)
        self.pill.pack(side="left")
        self.step_lbl = ctk.CTkLabel(row, text="", text_color=MUTED, font=self.f_small,
                                     anchor="e")
        self.step_lbl.pack(side="right")

        self.cur_lbl = ctk.CTkLabel(inner, text="准备中…", text_color=TEXT, font=self.f_bold,
                                    justify="left", anchor="w", wraplength=322, height=20)
        self.cur_lbl.pack(fill="x", pady=(10, 10))

        self.prog = ctk.CTkProgressBar(inner, height=4, corner_radius=2,
                                       fg_color="#232C3E", progress_color=ACCENT)
        self.prog.pack(fill="x", pady=(0, 12))
        self.prog.set(0)

        btns = ctk.CTkFrame(inner, fg_color=CARD, corner_radius=0)
        btns.pack(fill="x")
        self.btn_pause = ctk.CTkButton(btns, text="⏸  暂停  F9", height=34, corner_radius=10,
                                       fg_color="#222B3D", hover_color="#2C3850",
                                       text_color=TEXT, font=self.f_btn, border_width=0,
                                       command=self.toggle_pause)
        self.btn_pause.pack(side="left", fill="x", expand=True, padx=(0, 5))
        self.btn_stop = ctk.CTkButton(btns, text="■  退出  F10", height=34, corner_radius=10,
                                      fg_color="#2C1C22", hover_color="#3B242C",
                                      text_color="#FFA0A0", font=self.f_btn, border_width=0,
                                      command=self.stop_all)
        self.btn_stop.pack(side="left", fill="x", expand=True, padx=(5, 0))

        # ---------- 思考过程 ----------
        th_card = self._card(wrap)
        th_card.pack(fill="x", pady=(0, 10))
        th_head = ctk.CTkFrame(th_card, fg_color=CARD, corner_radius=0)
        th_head.pack(fill="x", padx=14, pady=(10, 2))
        ctk.CTkLabel(th_head, text="✧  思考过程", text_color=ACCENT, font=self.f_small,
                     anchor="w").pack(side="left")
        self.think_cnt = ctk.CTkLabel(th_head, text="", text_color=DIM, font=self.f_tiny)
        self.think_cnt.pack(side="right")
        self.think_box = ctk.CTkTextbox(th_card, height=104, corner_radius=10,
                                        fg_color=INSET, border_width=0,
                                        text_color=TEXT_SOFT, font=self.f_small,
                                        wrap="word", activate_scrollbars=True,
                                        scrollbar_button_color="#2A3448",
                                        scrollbar_button_hover_color="#3A4760")
        self.think_box.pack(fill="x", padx=10, pady=(4, 10))
        self.think_box.configure(state="disabled")

        # ---------- 对话卡片（自动撑满剩余高度） ----------
        chat_card = self._card(wrap)
        ch_head = ctk.CTkFrame(chat_card, fg_color=CARD, corner_radius=0)
        ch_head.pack(fill="x", padx=14, pady=(10, 4))
        ctk.CTkLabel(ch_head, text="对话", text_color=TEXT, font=self.f_bold,
                     anchor="w").pack(side="left")
        self.conn_lbl = ctk.CTkLabel(ch_head, text="● 已连接主窗口", text_color=GREEN,
                                     font=self.f_tiny)
        self.conn_lbl.pack(side="right")

        self.chat_scroll = ctk.CTkScrollableFrame(chat_card, fg_color=INSET, corner_radius=10,
                                                  scrollbar_button_color="#2A3448",
                                                  scrollbar_button_hover_color="#3A4760")
        self.chat_scroll.pack(fill="both", expand=True, padx=10, pady=(2, 10))

        # ---------- 输入区（先占住底部，避免被上面的对话区挤出屏幕） ----------
        comp = self._card(wrap)
        comp.pack(side="bottom", fill="x")
        comp_in = ctk.CTkFrame(comp, fg_color=CARD, corner_radius=0)
        comp_in.pack(fill="x", padx=10, pady=10)
        row2 = ctk.CTkFrame(comp_in, fg_color=CARD, corner_radius=0, height=42)
        row2.pack(fill="x")
        row2.pack_propagate(False)
        self.entry = ctk.CTkEntry(row2, height=42, corner_radius=12,
                                  fg_color=INSET, border_width=1, border_color=CARD_BORDER,
                                  placeholder_text="发消息…（等同在主窗口输入）",
                                  placeholder_text_color=DIM,
                                  text_color=TEXT, font=self.f_body)
        self.entry.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self.entry.bind("<Return>", self._on_enter)
        self.entry.bind("<KP_Enter>", self._on_enter)
        self.entry.bind("<FocusIn>", lambda e: self.entry.configure(border_color=ACCENT))
        self.entry.bind("<FocusOut>", lambda e: self.entry.configure(border_color=CARD_BORDER))
        self.btn_send = ctk.CTkButton(row2, text="发送", width=58, height=42, corner_radius=12,
                                      fg_color=ACCENT, hover_color=ACCENT_HOVER,
                                      text_color="#0A1222", font=self.f_btn,
                                      command=self.send_chat)
        self.btn_send.pack(side="right")
        self.hint = ctk.CTkLabel(comp_in, text="回车发送 · F9 暂停/继续 · F10 退出",
                                 text_color=DIM, font=self.f_tiny, height=16)
        self.hint.pack(pady=(6, 0))

        # 最后再把对话卡片放进中间剩余区域（pack 顺序决定优先级）
        chat_card.pack(fill="both", expand=True, pady=(0, 10))

    # ---------------- 无边框窗口拖动 ----------------
    def _setup_drag(self, w):
        """给顶栏里的框架/标签绑定拖动（跳过按钮，避免影响点击）。"""
        if isinstance(w, ctk.CTkButton):
            return
        if isinstance(w, (ctk.CTkFrame, ctk.CTkLabel)):
            w.bind("<Button-1>", self._drag_start)
            w.bind("<B1-Motion>", self._drag_move)
        for c in w.winfo_children():
            self._setup_drag(c)

    def _drag_start(self, e):
        self._drag["x"] = e.x_root - self.root.winfo_x()
        self._drag["y"] = e.y_root - self.root.winfo_y()

    def _drag_move(self, e):
        self.root.geometry(f"+{e.x_root - self._drag['x']}+{e.y_root - self._drag['y']}")

    # ---------------- 快捷键（全局轮询，无需焦点） ----------------
    def _tick_keys(self):
        try:
            u = ctypes.windll.user32
            for vk in (VK_F9, VK_F10):
                down = bool(u.GetAsyncKeyState(vk) & 0x8000)
                if down and not self.key_prev[vk]:
                    if vk == VK_F9:
                        self.toggle_pause()
                    else:
                        self.stop_all()
                self.key_prev[vk] = down
        except Exception:
            pass
        try:
            self.root.after(40, self._tick_keys)
        except Exception:
            pass

    # ---------------- 控制 ----------------
    def toggle_pause(self):
        st = read_state()
        if st.get("stopped"):
            return
        new_paused = not bool(st.get("paused"))
        st["paused"] = new_paused
        if new_paused:
            append_history(st, "【用户】暂停（F9），下一步动作前会停住")
            st["current"] = "已暂停 · 按 F9 或点「继续」恢复"
        else:
            append_history(st, "【用户】继续执行（F9）")
        write_state(st)
        self.last_state_sig = None

    def stop_all(self):
        st = read_state()
        if st.get("stopped"):
            return
        st["stopped"] = True
        st["paused"] = False
        st["current"] = "已请求退出，操作已停止"
        append_history(st, "【用户】退出（F10），立即停止后续操作")
        write_state(st)
        self.last_state_sig = None
        self.root.after(700, self.root.destroy)

    # ---------------- 对话发送（桥接到主窗口） ----------------
    def _on_enter(self, _event=None):
        self.send_chat()
        return "break"

    def send_chat(self):
        if self.sending:
            return
        text = self.entry.get().strip()
        if not text:
            return
        self.entry.delete(0, "end")
        self.sending = True
        self.pending = {"who": "user", "text": text, "ts": time.strftime("%H:%M")}
        self.conn_lbl.configure(text="● 发送中…", text_color=AMBER)
        self.hint.configure(text="正在把消息送进主窗口…", text_color=AMBER)
        self.btn_send.configure(state="disabled")
        # 记录一份到 state.json（兼容旧的 --unread / 历史）
        try:
            st = read_state()
            st.setdefault("chat", []).append({"who": "user", "text": text,
                                               "ts": time.strftime("%H:%M:%S")})
            st["chat"] = st["chat"][-60:]
            append_history(st, f"【小窗对话】{text}")
            write_state(st)
        except Exception:
            pass
        self.render_chat(force=True)
        threading.Thread(target=self._send_worker, args=(text,), daemon=True).start()

    def _send_worker(self, text):
        try:
            ok, msg = wbbridge.send_to_workbuddy(text, submit=True, minimize_after=True)
        except Exception as e:
            ok, msg = False, str(e)
        self.send_result = (ok, msg, text)

    def _consume_send_result(self):
        if not self.send_result:
            return
        ok, msg, text = self.send_result
        self.send_result = None
        self.sending = False
        self.btn_send.configure(state="normal")
        self.conn_lbl.configure(text="● 已连接主窗口", text_color=GREEN)
        if ok:
            self.hint.configure(text="已送达主窗口对话 ✓", text_color=GREEN)
            self.hint_reset_at = time.time() + 3
        else:
            self.pending = None
            self.entry.insert(0, text)
            self.hint.configure(text=f"发送失败：{msg}", text_color=RED)
            self.hint_reset_at = time.time() + 4
            self.render_chat(force=True)

    # ---------------- 轮询与渲染：状态 ----------------
    def _tick_state(self):
        self.poll_state()
        try:
            self.root.after(200, self._tick_state)
        except Exception:
            pass

    def poll_state(self, force=False):
        st = read_state()
        sig = json.dumps(st, ensure_ascii=False, sort_keys=True)
        if force or sig != self.last_state_sig:
            self.last_state_sig = sig
            self.render_state(st)

    def render_state(self, st):
        current = st.get("current") or "准备中…"
        step = st.get("step") or ""
        think_lines = st.get("think") or []
        done = bool(st.get("done"))
        paused = bool(st.get("paused"))
        stopped = bool(st.get("stopped"))

        self.cur_lbl.configure(text=current)
        self.step_lbl.configure(text=step if step else "")

        if stopped:
            pill_txt, pill_fg, pill_tc, dot = "已停止", RED_BG, RED, RED
        elif paused:
            pill_txt, pill_fg, pill_tc, dot = "已暂停", AMBER_BG, AMBER, AMBER
        elif done:
            pill_txt, pill_fg, pill_tc, dot = "已完成", "#123227", GREEN, GREEN
        else:
            pill_txt, pill_fg, pill_tc, dot = "进行中", ACCENT_SOFT, ACCENT, GREEN
        self.pill.configure(text=pill_txt, fg_color=pill_fg, text_color=pill_tc)
        self.live_dot.configure(text_color=dot)

        if not stopped:
            if paused:
                self.btn_pause.configure(text="▶  继续  F9", fg_color="#3B2D12",
                                         hover_color="#4A3918", text_color="#F7C66A")
            else:
                self.btn_pause.configure(text="⏸  暂停  F9", fg_color="#222B3D",
                                         hover_color="#2C3850", text_color=TEXT)

        # 进度条
        frac = 1.0 if done else 0.0
        if not done and "/" in step:
            try:
                a, b = step.replace("第", "").replace("步", "").split("/")
                frac = max(0.0, min(1.0, int(a.strip()) / max(1, int(b.strip()))))
            except Exception:
                frac = 0.0
        self.prog.set(frac)
        self.prog.configure(progress_color=GREEN if done else (AMBER if paused else ACCENT))

        # 思考过程
        self.think_cnt.configure(text=f"{len(think_lines)} 条" if think_lines else "")
        self.think_box.configure(state="normal")
        self.think_box.delete("1.0", "end")
        if think_lines:
            self.think_box.insert("1.0", "\n".join(f"›  {line}" for line in think_lines))
        else:
            self.think_box.insert("1.0", "（暂无）")
        self.think_box.configure(state="disabled")

    # ---------------- 轮询与渲染：对话 ----------------
    def _tick_transcript(self):
        try:
            self.transcript.poll()
            self._consume_send_result()
            self.render_chat()
        except Exception:
            pass
        try:
            self.root.after(700, self._tick_transcript)
        except Exception:
            pass

    def _tick_clock(self):
        try:
            self.clock.configure(text=time.strftime("%H:%M"))
            if self.hint_reset_at and time.time() > self.hint_reset_at:
                self.hint_reset_at = 0
                self.hint.configure(text="回车发送 · F9 暂停/继续 · F10 退出", text_color=DIM)
        except Exception:
            pass
        try:
            self.root.after(500, self._tick_clock)
        except Exception:
            pass

    def _display_messages(self):
        """转录消息 + 尚未写入转录的本地待发送消息（乐观显示）。"""
        msgs = list(self.transcript.messages)
        if self.pending:
            # 如果转录里已经出现同文本的用户消息，就不再重复显示
            same = any(w == "user" and t.strip() == self.pending["text"].strip()
                       for (w, t, _ts) in msgs[-5:])
            if not same:
                msgs.append(("user", self.pending["text"], self.pending["ts"]))
            elif not self.sending:
                self.pending = None
        return msgs[-MAX_BUBBLES:]

    def render_chat(self, force=False):
        msgs = self._display_messages()
        sig = json.dumps(msgs, ensure_ascii=False)
        if not force and sig == self.last_chat_sig:
            return
        self.last_chat_sig = sig
        for w in self.chat_scroll.winfo_children():
            w.destroy()

        if not msgs:
            ctk.CTkLabel(self.chat_scroll, text="在小窗里发消息，会直接进入主窗口对话",
                         text_color=DIM, font=self.f_small).pack(pady=24)
            return

        for who, text, ts in msgs:
            user = (who == "user")
            wrap = ctk.CTkFrame(self.chat_scroll, fg_color=INSET, corner_radius=0)
            wrap.pack(fill="x", pady=(2, 6), padx=2)
            meta = f"你 · {ts}" if user else f"666大王 · {ts}"
            ctk.CTkLabel(wrap, text=meta,
                         text_color=("#9DB8E0" if user else ACCENT),
                         font=self.f_tiny, height=14,
                         anchor="e" if user else "w").pack(fill="x",
                                                           anchor="e" if user else "w")
            bubble = ctk.CTkFrame(wrap, fg_color=(USER_BG if user else AI_BG),
                                  corner_radius=12)
            bubble.pack(anchor="e" if user else "w",
                        padx=(22, 0) if user else (0, 22), pady=(2, 0))
            ctk.CTkLabel(bubble, text=text, text_color=(USER_FG if user else AI_FG),
                         font=self.f_body, justify="left", anchor="w",
                         wraplength=246).pack(padx=11, pady=7)

        # 最后一条是用户消息 → 显示“对方正在思考”
        if msgs and msgs[-1][0] == "user":
            wrap = ctk.CTkFrame(self.chat_scroll, fg_color=INSET, corner_radius=0)
            wrap.pack(fill="x", pady=(0, 4), padx=2)
            ctk.CTkLabel(wrap, text="666大王 正在思考…", text_color=DIM,
                         font=self.f_tiny, anchor="w").pack(anchor="w")

        # 滚到最底部
        try:
            self.chat_scroll.update_idletasks()
            self.chat_scroll._parent_canvas.yview_moveto(1.0)
        except Exception:
            pass


if __name__ == "__main__":
    ctk.set_appearance_mode("dark")
    root = ctk.CTk()
    Hud(root)
    root.mainloop()
