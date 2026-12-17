# -*- coding: utf-8 -*-
"""90fps 平滑鼠标移动：缓动曲线 + SetCursorPos 直接驱动，每帧 ~11ms。"""
import ctypes
import time

user32 = ctypes.windll.user32


def cursor():
    import ctypes.wintypes as wt
    pt = wt.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


def move_to(x, y, duration=0.6, fps=90, gate=None, ease=True):
    """从当前位置平滑移动到 (x, y)。
    duration: 总时长(秒)；fps: 帧率（默认 90）；gate: 可选的暂停检查函数（每 8 帧调用一次）。
    """
    import ctypes.wintypes as wt
    x0, y0 = cursor()
    dx, dy = x - x0, y - y0
    if duration <= 0 or (dx == 0 and dy == 0):
        user32.SetCursorPos(int(x), int(y))
        return
    frames = max(1, int(duration * fps))
    dt = 1.0 / fps
    t0 = time.perf_counter()
    for i in range(1, frames + 1):
        u = i / frames
        if ease:
            # ease-out cubic：起步快、收尾柔和，轨迹自然
            e = 1 - (1 - u) ** 3
        else:
            e = u
        cx = int(round(x0 + dx * e))
        cy = int(round(y0 + dy * e))
        user32.SetCursorPos(cx, cy)
        if gate is not None and i % 8 == 0:
            gate()
        target = t0 + i * dt
        while True:
            now = time.perf_counter()
            if now >= target:
                break
            if target - now > 0.002:
                time.sleep(target - now - 0.001)


def click(x=None, y=None, button="left", duration=0.45, fps=90, gate=None):
    """移动到目标并单击。"""
    if x is not None:
        move_to(x, y, duration=duration, fps=fps, gate=gate)
    if button == "left":
        user32.mouse_event(0x0002, 0, 0, 0, 0)  # LEFTDOWN
        time.sleep(0.03)
        user32.mouse_event(0x0004, 0, 0, 0, 0)  # LEFTUP
    elif button == "right":
        user32.mouse_event(0x0008, 0, 0, 0, 0)
        time.sleep(0.03)
        user32.mouse_event(0x0010, 0, 0, 0, 0)


def double_click(x=None, y=None, duration=0.45, fps=90, gate=None):
    if x is not None:
        move_to(x, y, duration=duration, fps=fps, gate=gate)
    for _ in range(2):
        user32.mouse_event(0x0002, 0, 0, 0, 0)
        time.sleep(0.03)
        user32.mouse_event(0x0004, 0, 0, 0, 0)
        time.sleep(0.06)
