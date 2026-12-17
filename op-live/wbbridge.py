# -*- coding: utf-8 -*-
"""
把右侧小窗里输入的文字，真正“敲进” WorkBuddy 主窗口的输入框并回车发送。
—— 效果等于用户在主窗口里手动输入，消息会进入当前会话，被 666大王 收到。

原理（Windows 桌面自动化）：
  1. 临时取消剪映窗口的置顶，避免它盖住 WorkBuddy；
  2. 恢复并聚焦 WorkBuddy 主窗口；
  3. 点击底部输入框 → 全选 → Ctrl+V 粘贴 → Enter 发送；
  4. 发送完把 WorkBuddy 再最小化（不占用户屏幕），恢复剪映置顶。
"""
import ctypes
import os
import sys
import time

import pyautogui
import win32clipboard
import win32con
import win32gui

# 关闭 pyautogui 的“鼠标到屏幕角落即中止”保护，避免偶发坐标异常时直接抛错
pyautogui.FAILSAFE = False

JIANYING_TITLE = "剪映专业版"
WB_TITLE = "WorkBuddy"


def find_window(title, class_contains=None):
    """按标题找可见顶层窗口（可加类名过滤）。"""
    found = []

    def cb(h, _):
        if win32gui.IsWindowVisible(h):
            t = win32gui.GetWindowText(h)
            if t == title or (title in t and (class_contains is None or class_contains in win32gui.GetClassName(h))):
                found.append(h)

    win32gui.EnumWindows(cb, None)
    return found[0] if found else None


def _set_clipboard(text):
    win32clipboard.OpenClipboard()
    try:
        win32clipboard.EmptyClipboard()
        win32clipboard.SetClipboardText(text, win32con.CF_UNICODETEXT)
    finally:
        win32clipboard.CloseClipboard()


def _get_clipboard():
    try:
        win32clipboard.OpenClipboard()
        try:
            if win32clipboard.IsClipboardFormatAvailable(win32con.CF_UNICODETEXT):
                return win32clipboard.GetClipboardData(win32con.CF_UNICODETEXT)
        finally:
            win32clipboard.CloseClipboard()
    except Exception:
        pass
    return None


def _save_old_clipboard():
    """尽量保存原剪贴板内容；非文本内容无法简单保存时返回 None。"""
    try:
        win32clipboard.OpenClipboard()
        try:
            fmts = []
            f = 0
            while True:
                f = win32clipboard.EnumClipboardFormats(f)
                if not f:
                    break
                fmts.append(f)
            if fmts == [win32con.CF_UNICODETEXT]:
                return win32clipboard.GetClipboardData(win32con.CF_UNICODETEXT)
        finally:
            win32clipboard.CloseClipboard()
    except Exception:
        pass
    return None


def send_to_workbuddy(text, submit=True, minimize_after=True, keep_top=False):
    """把 text 输入到 WorkBuddy 主窗口并回车发送。返回 (ok, msg)。

    keep_top=True 时不收窗口（调试用：--paste 需要看粘贴结果）。
    """
    text = (text or "").strip()
    if not text:
        return False, "空消息"
    wb = find_window(WB_TITLE, "Chrome_WidgetWin")
    if not wb:
        return False, "找不到 WorkBuddy 窗口"

    old_clip = _save_old_clipboard()
    try:
        # 1) 恢复 WorkBuddy，并临时设为置顶（这样能盖过剪映，保证点击能落在它的输入框上）
        if win32gui.IsIconic(wb):
            win32gui.ShowWindow(wb, win32con.SW_RESTORE)
        win32gui.ShowWindow(wb, win32con.SW_SHOW)
        win32gui.SetWindowPos(wb, win32con.HWND_TOPMOST, 0, 0, 0, 0,
                              win32con.SWP_NOMOVE | win32con.SWP_NOSIZE)
        try:
            win32gui.SetForegroundWindow(wb)
        except Exception:
            pass
        time.sleep(0.45)

        l, t, r, b = win32gui.GetWindowRect(wb)
        w, h = r - l, b - t
        # 输入框文本区域：相对窗口 (60% 宽, 82% 高) 处，避开底部图标
        cx, cy = l + int(w * 0.60), t + int(h * 0.82)
        pyautogui.click(cx, cy)
        time.sleep(0.25)

        # 2) 写入剪贴板 → 全选 → 粘贴
        _set_clipboard(text)
        pyautogui.hotkey("ctrl", "a")
        time.sleep(0.08)
        pyautogui.hotkey("ctrl", "v")
        time.sleep(0.35)

        if submit:
            pyautogui.press("enter")
            time.sleep(0.45)
            return True, "已发送到 WorkBuddy 主窗口"
        return True, "已粘贴（未发送）"
    except Exception as e:
        return False, f"发送失败：{e}"
    finally:
        # 还原剪贴板
        try:
            if old_clip is not None:
                _set_clipboard(old_clip)
        except Exception:
            pass
        # 3) 取消置顶；发送成功后把 WorkBuddy 收起来（不占屏幕）
        try:
            if not keep_top:
                win32gui.SetWindowPos(wb, win32con.HWND_NOTOPMOST, 0, 0, 0, 0,
                                      win32con.SWP_NOMOVE | win32con.SWP_NOSIZE)
            if minimize_after and submit:
                win32gui.ShowWindow(wb, win32con.SW_MINIMIZE)
                time.sleep(0.15)
        except Exception:
            pass


if __name__ == "__main__":
    # 测试模式：
    #   python wbbridge.py --paste "文本"    只粘贴到输入框不发送（保持前台便于截图验证）
    #   python wbbridge.py --clear           清空输入框并收走窗口（配合 --paste 用）
    #   python wbbridge.py --send "文本"     真正发送
    mode = sys.argv[1] if len(sys.argv) > 1 else "--send"
    arg = sys.argv[2] if len(sys.argv) > 2 else ""
    if mode == "--paste":
        ok, msg = send_to_workbuddy(arg, submit=False, minimize_after=False, keep_top=True)
    elif mode == "--clear":
        wb = find_window(WB_TITLE, "Chrome_WidgetWin")
        if wb:
            if win32gui.IsIconic(wb):
                win32gui.ShowWindow(wb, win32con.SW_RESTORE)
            win32gui.ShowWindow(wb, win32con.SW_SHOW)
            win32gui.SetWindowPos(wb, win32con.HWND_TOPMOST, 0, 0, 0, 0,
                                  win32con.SWP_NOMOVE | win32con.SWP_NOSIZE)
            time.sleep(0.45)
            l, t, r, b = win32gui.GetWindowRect(wb)
            pyautogui.click(l + int((r - l) * 0.60), t + int((b - t) * 0.82))
            time.sleep(0.25)
            pyautogui.hotkey("ctrl", "a")
            pyautogui.press("backspace")
            time.sleep(0.2)
            win32gui.SetWindowPos(wb, win32con.HWND_NOTOPMOST, 0, 0, 0, 0,
                                  win32con.SWP_NOMOVE | win32con.SWP_NOSIZE)
            win32gui.ShowWindow(wb, win32con.SW_MINIMIZE)
        ok, msg = True, "已清空并收走窗口"
    else:
        ok, msg = send_to_workbuddy(arg, submit=True, minimize_after=True)
    print(("OK " if ok else "ERR ") + msg)
