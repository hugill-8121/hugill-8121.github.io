#!/usr/bin/env python3
"""本地预览 hugill-8121.github.io 的静态服务器（带 .git_api 自动登录）。

用法（在仓库根目录）：
    python serve.py                  # 默认 http://127.0.0.1:8326/ 并自动打开浏览器
    python serve.py --port 9000      # 指定端口
    python serve.py --no-browser     # 不自动开浏览器
    python serve.py --host 0.0.0.0   # 允许局域网访问（手机同网调试）
    python serve.py --no-auto-login  # 本次不注入 .git_api 里的 Token

自动登录的做法：
    启动时读取仓库根目录的 .git_api（已在 .gitignore 中），把 Token 注入到每个
    HTML 响应的 <head> 里，以 localStorage["github-token"] 的形式交给前端现有逻辑。
    前端源码一行都不用改，也不会在磁盘上生成任何新文件。

    注入脚本只在 localStorage 里没有 Token 时写入，所以：
    - 手动登录过（或上次注入过）的浏览器不会被反复覆盖；
    - 想强制用文件里的 Token，清一下站点 localStorage 再刷新即可；
    - 站点部署到公网时不存在这个注入（GitHub Pages 不会执行 serve.py）。

相比 `python -m http.server` 的差异：
1. 显式指定 .js/.mjs 为 text/javascript，避免 Windows 注册表把模块脚本识别成 text/plain；
2. 所有响应加 Cache-Control: no-store，改完代码刷新即生效，不会撞 10 分钟缓存；
3. 端口被占用时自动往后找空闲端口，并在启动时把实际地址打印出来；
4. 请求日志压缩成“路径 -> 状态码”，控制台不刷屏；
5. .git_api 自动登录注入，且该文件本身禁止通过 HTTP 访问。
"""

from __future__ import annotations

import argparse
import errno
import functools
import json
import mimetypes
import os
import re
import socket
import sys
import threading
import webbrowser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

DEFAULT_PORT = 8326
DEFAULT_HOST = "127.0.0.1"
TOKEN_FILE = ".git_api"

# 与前端 sanitizeToken 保持一致：优先取标准 Token 本体，取不到则退回整行
TOKEN_RE = re.compile(r"(gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})")

# 启动后由 main() 赋值；handler 直接读，避免给 __init__ 传自定义参数
AUTO_LOGIN_TOKEN = ""

# 显式映射，不依赖 Windows 注册表；charset 统一 UTF-8，中文路径/正文不会乱码
EXTRA_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".htm": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".md": "text/markdown; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".avif": "image/avif",
    ".ico": "image/x-icon",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    ".ttf": "font/ttf",
    ".otf": "font/otf",
    ".wasm": "application/wasm",
    ".pdf": "application/pdf",
}


def read_token_file(root: Path) -> str:
    """读取 .git_api，兼容裸 Token、"GITHUB_TOKEN=xxx"、{"token":"xxx"} 三种写法。"""
    path = root / TOKEN_FILE
    if not path.is_file():
        return ""
    try:
        text = path.read_text(encoding="utf-8-sig", errors="ignore")
    except OSError as exc:
        print(f"读取 {TOKEN_FILE} 失败: {exc}")
        return ""
    match = TOKEN_RE.search(text)
    if match:
        return match.group(1)
    first = text.strip().splitlines()[0].strip() if text.strip() else ""
    return first.strip('"').strip("'")


class PreviewHandler(SimpleHTTPRequestHandler):
    """带 no-store、显式 MIME、.git_api 自动登录注入的静态文件处理器。"""

    # 默认 HTTP/1.0 每条请求都重开连接，16 个模块会明显变慢；1.1 支持 keep-alive
    protocol_version = "HTTP/1.1"

    extensions_map = {**mimetypes.types_map, **EXTRA_TYPES}

    def end_headers(self) -> None:
        # 本地调试永远不要缓存：避免改了 js 还看到旧渲染
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
        self.send_header("Pragma", "no-cache")
        super().end_headers()

    def log_message(self, fmt: str, *args) -> None:
        # 默认格式太吵，只保留“路径 状态码”
        sys.stdout.write(f"  {args[0]} -> {args[1]}\n")

    # ---------- .git_api 自动登录 ----------

    def _inject_auto_login(self, data: bytes) -> bytes:
        if not AUTO_LOGIN_TOKEN:
            return data
        try:
            html = data.decode("utf-8")
        except UnicodeDecodeError:
            return data
        token = json.dumps(AUTO_LOGIN_TOKEN)  # 保证引号/反斜杠安全
        snippet = (
            '<script id="git-api-auto-login">'
            "try{if(!localStorage.getItem('github-token'))"
            f"localStorage.setItem('github-token',{token});"
            "}catch(e){}"
            "</script>"
        )
        if "</head>" in html:
            html = html.replace("</head>", snippet + "</head>", 1)
        else:
            html = snippet + html
        return html.encode("utf-8")

    def _serve_html(self, path: str) -> None:
        try:
            data = Path(path).read_bytes()
            mtime = int(os.path.getmtime(path))
        except OSError:
            self.send_error(404, "File not found")
            return
        data = self._inject_auto_login(data)
        self.send_response(200)
        self.send_header("Content-type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Last-Modified", self.date_time_string(mtime))
        self.end_headers()
        self.log_request(200)
        if self.command != "HEAD":
            self.wfile.write(data)

    def _resolve_html(self) -> str | None:
        fs_path = self.translate_path(self.path)
        if os.path.isdir(fs_path):
            index = os.path.join(fs_path, "index.html")
            return index if os.path.isfile(index) else None
        if fs_path.lower().endswith((".html", ".htm")) and os.path.isfile(fs_path):
            return fs_path
        return None

    def do_GET(self) -> None:
        # 凭据文件本身不允许通过 HTTP 读取
        if os.path.basename(self.translate_path(self.path)) == TOKEN_FILE:
            self.send_error(404, "File not found")
            return
        html_path = self._resolve_html()
        if html_path:
            self._serve_html(html_path)
            return
        super().do_GET()

    def do_HEAD(self) -> None:
        if os.path.basename(self.translate_path(self.path)) == TOKEN_FILE:
            self.send_error(404, "File not found")
            return
        html_path = self._resolve_html()
        if html_path:
            self._serve_html(html_path)
            return
        super().do_HEAD()


def build_server(host: str, port: int, root: Path) -> ThreadingHTTPServer:
    handler = functools.partial(PreviewHandler, directory=str(root))
    return ThreadingHTTPServer((host, port), handler)


def pick_port(host: str, start: int, root: Path, tries: int = 20) -> ThreadingHTTPServer:
    last_error: OSError | None = None
    for port in range(start, start + tries):
        try:
            return build_server(host, port, root)
        except OSError as exc:
            if exc.errno in (errno.EADDRINUSE, getattr(errno, "WSAEADDRINUSE", 10048)):
                last_error = exc
                continue
            raise
    raise SystemExit(f"端口 {start}-{start + tries - 1} 都被占用，请用 --port 指定其它端口。({last_error})")


def main() -> None:
    global AUTO_LOGIN_TOKEN

    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            pass

    parser = argparse.ArgumentParser(description="本地启动 hugill-8121.github.io")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"监听端口，默认 {DEFAULT_PORT}")
    parser.add_argument("--host", default=DEFAULT_HOST, help=f"监听地址，默认 {DEFAULT_HOST}")
    parser.add_argument("--root", default=str(Path(__file__).resolve().parent), help="站点根目录，默认脚本所在目录")
    parser.add_argument("--no-browser", action="store_true", help="启动后不自动打开浏览器")
    parser.add_argument("--no-auto-login", action="store_true", help=f"不读取 {TOKEN_FILE}，按未登录启动")
    args = parser.parse_args()

    root = Path(args.root).resolve()
    if not (root / "index.html").is_file():
        raise SystemExit(f"{root} 下没有 index.html，请把脚本放到仓库根目录，或用 --root 指定。")

    if not args.no_auto_login:
        AUTO_LOGIN_TOKEN = read_token_file(root)

    httpd = pick_port(args.host, args.port, root)
    port = httpd.server_address[1]
    shown_host = "127.0.0.1" if args.host in ("0.0.0.0", "::") else args.host
    url = f"http://{shown_host}:{port}/"

    print(f"站点根目录: {root}")
    print(f"本地地址:   {url}")
    if AUTO_LOGIN_TOKEN:
        print(f"自动登录:   已读取 {TOKEN_FILE}（Token 长度 {len(AUTO_LOGIN_TOKEN)}，不会打印内容）")
        print("            浏览器里已有 Token 时不覆盖；要强制生效请先清站点 localStorage。")
    else:
        print(f"自动登录:   未启用（没找到 {TOKEN_FILE} 或文件里没有 Token）")
    print("按 Ctrl+C 停止\n")

    if not args.no_browser:
        threading.Thread(target=lambda: webbrowser.open(url), daemon=True).start()

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
