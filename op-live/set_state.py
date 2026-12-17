# -*- coding: utf-8 -*-
"""
更新悬浮窗状态 / 读写对话消息。
用法：
  python set_state.py "第 1 步 / 6 步" "当前动作" [--add "日志"] [--think "思考1" --think "思考2"] [--done]
  python set_state.py --unread                       # 打印未读的用户消息(JSON)，不改状态
  python set_state.py --reply "回复内容"              # 写入 666大王 的回复并自动继续
  python set_state.py --ack                          # 把当前消息全标为已读(不回复)
"""
import json
import os
import sys
import time

BASE = os.path.dirname(os.path.abspath(__file__))
STATE_FILE = os.path.join(BASE, "state.json")


def read_state():
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"history": []}


def write_state(st):
    tmp = STATE_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False, indent=1)
    for _ in range(40):
        try:
            os.replace(tmp, STATE_FILE)
            return
        except PermissionError:
            time.sleep(0.02)
    # 实在被占用就退化为直接写
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False, indent=1)


def _history(st, text):
    ts = time.strftime("%H:%M:%S")
    st.setdefault("history", []).append(f"[{ts}] {text}")
    st["history"] = st["history"][-120:]


def _unread(st):
    chat = st.get("chat") or []
    ack = int(st.get("ack", 0))
    return [m for m in chat[ack:] if m.get("who") == "user"]


def main():
    args = sys.argv[1:]

    # --- 对话相关模式 ---
    if "--unread" in args:
        st = read_state()
        print(json.dumps(_unread(st), ensure_ascii=False))
        return

    if "--reply" in args:
        i = args.index("--reply")
        text = args[i + 1]
        st = read_state()
        ts = time.strftime("%H:%M:%S")
        st.setdefault("chat", []).append({"who": "ai", "text": text, "ts": ts})
        st["chat"] = st["chat"][-60:]
        st["ack"] = len(st["chat"])
        st["paused"] = False
        _history(st, f"【666大王】回复：{text}")
        write_state(st)
        print("OK")
        return

    if "--ack" in args:
        st = read_state()
        st["ack"] = len(st.get("chat") or [])
        write_state(st)
        print("OK")
        return

    # --- 普通状态更新 ---
    done = "--done" in args
    if done:
        args.remove("--done")
    add = None
    thinks = []
    while "--add" in args:
        i = args.index("--add")
        add = args[i + 1]
        del args[i:i + 2]
    while "--think" in args:
        i = args.index("--think")
        thinks.append(args[i + 1])
        del args[i:i + 2]
    step = args[0] if len(args) > 0 else ""
    current = args[1] if len(args) > 1 else ""
    st = read_state()
    if st.get("stopped"):
        print("STOPPED")
        sys.exit(3)
    if step:
        st["step"] = step
    if current:
        st["current"] = current
    if thinks:
        st["think"] = thinks
    if done:
        st["done"] = True
        st["paused"] = False
    if add:
        _history(st, add)
    write_state(st)


if __name__ == "__main__":
    main()
