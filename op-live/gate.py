# -*- coding: utf-8 -*-
"""动作闸门：每次执行鼠标/键盘动作前调用 gate()，支持暂停等待与退出中止。"""
import json
import os
import sys
import time

BASE = os.path.dirname(os.path.abspath(__file__))
STATE_FILE = os.path.join(BASE, "state.json")


def _read():
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _write(st):
    tmp = STATE_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False, indent=1)
    for _ in range(40):
        try:
            os.replace(tmp, STATE_FILE)
            return
        except PermissionError:
            time.sleep(0.02)
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False, indent=1)


def log_add(text):
    st = _read()
    ts = time.strftime("%H:%M:%S")
    st.setdefault("history", []).append(f"[{ts}] {text}")
    st["history"] = st["history"][-120:]
    _write(st)


def set_ui(step=None, current=None, add=None, think=None):
    st = _read()
    if st.get("stopped"):
        raise SystemExit("STOPPED_BY_USER")
    if step is not None:
        st["step"] = step
    if current is not None:
        st["current"] = current
    if think is not None:
        st["think"] = think
    if add:
        ts = time.strftime("%H:%M:%S")
        st.setdefault("history", []).append(f"[{ts}] {add}")
        st["history"] = st["history"][-120:]
    _write(st)


def gate():
    """若用户点了退出则抛出 SystemExit；若点了暂停则原地等待直到继续。"""
    announced = False
    while True:
        st = _read()
        if st.get("stopped"):
            raise SystemExit("STOPPED_BY_USER")
        if not st.get("paused"):
            if announced:
                log_add("已继续执行")
            return
        if not announced:
            log_add("已暂停，等待点击「继续」…")
            announced = True
        time.sleep(0.15)


def sleep(sec):
    """可暂停/可中断的等待。"""
    end = time.time() + sec
    while True:
        gate()
        left = end - time.time()
        if left <= 0:
            return
        time.sleep(min(0.08, left))


def pause_gate_exit_cleanup(pyautogui=None):
    """退出时确保不留下按下的鼠标键。"""
    try:
        if pyautogui is not None:
            pyautogui.mouseUp()
    except Exception:
        pass
