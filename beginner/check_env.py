#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""零基础 Step 0-1：检查本机工具链，并告诉你下一步该做什么。
用法（任选其一，在 lab-kit/ 目录下）：
  py beginner/check_env.py
  python beginner/check_env.py
  python3 beginner/check_env.py
只用标准库；不安装任何东西、不调用 wsl.exe。
"""
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = [
    ("git", "Git 版本管理", "必需", "https://git-scm.com/downloads"),
    ("curl", "发 HTTP 请求", "必需", "Windows 10/11 自带"),
    ("docker", "Docker 引擎", "关卡 3 需要", "https://www.docker.com/products/docker-desktop/"),
    ("code", "VS Code 编辑器", "建议", "https://code.visualstudio.com/"),
]
FILES = ["make_dirty_tickets.py", "app.py", "score_eval.py", "discovery_template.md",
         "Dockerfile", "docker-compose.yml", "README.md"]


def ver(cmd):
    try:
        r = subprocess.run([cmd, "--version"], capture_output=True, text=True, timeout=8)
        line = (r.stdout or r.stderr).strip().splitlines()
        if line:
            return line[0][:80]
    except Exception:
        pass
    return None


def main():
    print(f"当前解释器：{sys.executable}")
    print(f"Python 版本：{sys.version.split()[0]}")
    print(f"脚手架目录：{ROOT}")
    print("-" * 60)
    # 单独诊断 python3 命令是否落到 Windows 应用商店空壳
    p3 = shutil.which("python3")
    v3 = ver("python3")
    if p3 and v3:
        print(f"[OK ] python3 命令       {p3}  ({v3})")
    elif p3:
        print(f"[注意] python3 命令       {p3}  —— 无输出，是 Windows 应用商店空壳")
        print("       本机 Git Bash 里请改用 py（实测可用）：py beginner/check_env.py")
    else:
        print("[注意] python3 命令       未找到；本机 Git Bash 里请改用 py beginner/check_env.py")
    print("-" * 60)
    missing = []
    for cmd, name, need, url in TOOLS:
        v = ver(cmd) or ("[已安装，版本探测受限]" if shutil.which(cmd) else None)
        flag = "OK " if v else "缺失"
        print(f"[{flag}] {name:<16} {cmd:<10} {v or '未安装'}")
        if not v and need == "必需":
            missing.append((name, url))
    print("-" * 60)
    for f in FILES:
        p = ROOT / f
        print(f"[{'OK ' if p.exists() else '缺失'}] 文件 {f}")
    print("-" * 60)
    if not shutil.which("docker"):
        print("下一步：先按教程关卡 3 安装 Docker Desktop，安装完重新跑本脚本。")
        print("注意：Docker Desktop 依赖 WSL2；若 WSL 未启用，安装程序会提示。")
    else:
        print("下一步：docker compose version 与 docker run hello-world 做验证（教程 Step 3-5）。")
    if missing:
        print("必需但缺失：")
        for name, url in missing:
            print(f"  - {name}：{url}")
    else:
        print("基础工具齐了，可以进入 Step 0-2。")
    print("check_env 完成（以上为本机真实探测结果，未做任何安装或更改）")


if __name__ == "__main__":
    main()
