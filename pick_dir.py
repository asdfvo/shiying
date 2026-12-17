# -*- coding: utf-8 -*-
"""
拾影 · 文件夹选择框辅助脚本
===========================

为什么单独写成一个脚本：
    Windows 上 tkinter 的窗口最好在独立进程里跑。服务端用 subprocess 起这个脚本，
    它弹系统原生的「选择文件夹」对话框，把选中的路径打印到 stdout 就退出；
    这样弹窗期间不会卡住 HTTP 服务线程，用户点取消 / 关闭窗口也不影响服务。

用法：
    python pick_dir.py [初始目录]
输出：
    选了目录 -> 标准输出打印该路径（UTF-8，一行）
    点了取消 -> 不输出，退出码 0
    环境异常 -> 输出 __ERR__ 开头的一行说明
"""

import os
import sys


def main():
    # 让 stdout 固定用 UTF-8：服务端按 utf-8 解码，中文路径才不会乱码
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    # 初始定位到当前下载目录；目录不存在就不传，让系统自己选默认位置
    initial = ""
    if len(sys.argv) > 1 and os.path.isdir(sys.argv[1]):
        initial = sys.argv[1]

    try:
        import tkinter as tk
        from tkinter import filedialog
    except Exception as exc:
        print("__ERR__" + str(exc))
        return

    try:
        # 建一个隐藏的主窗口当父窗口，并置顶，保证对话框出现在浏览器窗口前面
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        root.update()

        path = filedialog.askdirectory(
            parent=root,
            initialdir=initial or None,
            title="选择下载文件夹",
            mustexist=False,      # 允许在这里新建文件夹
        )
        root.destroy()
    except Exception as exc:
        print("__ERR__" + str(exc))
        return

    if path:
        # tkinter 返回的是正斜杠路径，统一成 Windows 反斜杠形式
        print(os.path.normpath(path))


if __name__ == "__main__":
    main()
