# -*- coding: utf-8 -*-
"""桌面动作工具：90fps 平滑移动 + 点击/输入，每个动作前都过 gate 闸门。"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gate as G
import fastmouse as FM
import pyautogui

pyautogui.FAILSAFE = False
pyautogui.PAUSE = 0.0

# 时间线映射（1920x1080，剪映窗口 0,30,1536,864）
X0 = 183.0
PPS = 3.647
Y_RULER = 553
FIELD_VOL = (1434, 227)     # 音量数值框
FIELD_FADE_OUT = (1434, 300)  # 淡出时长数值框
FIELD_FADE_IN = (1434, 264)
DIAMOND = (1497, 227)       # 音量关键帧菱形按钮


def x_of(t):
    return int(round(X0 + PPS * t))


def move(x, y, dur=0.45):
    G.gate()
    FM.move_to(x, y, duration=dur, fps=90, gate=G.gate)


def click(x, y, dur=0.45, after=0.18):
    move(x, y, dur)
    FM.click(button="left")
    G.sleep(after)


def dblclick(x, y, dur=0.45, after=0.18):
    move(x, y, dur)
    FM.double_click()
    G.sleep(after)


def hotkey(*keys):
    G.gate()
    pyautogui.hotkey(*keys)
    time.sleep(0.06)


def type_text(s):
    G.gate()
    pyautogui.typewrite(s, interval=0.02)
    time.sleep(0.05)


def press(key):
    G.gate()
    pyautogui.press(key)
    time.sleep(0.06)


def set_field(x, y, value):
    """双击数值框 → 全选 → 输入新值 → 回车。"""
    dblclick(x, y)
    hotkey("ctrl", "a")
    type_text(str(value))
    press("enter")
    time.sleep(0.15)


def seek(t_sec):
    """点击时间尺定位播放头。"""
    click(x_of(t_sec), Y_RULER)
    time.sleep(0.15)
