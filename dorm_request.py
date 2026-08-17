#!/usr/bin/env python3
"""学校宿舍接口的受控请求客户端。

仅用于你已获授权的账号和接口。脚本会在首次收到 ``resultCode == 0`` 后
停止调度新请求；可使用 --attempts 限制总请求次数。
"""

from __future__ import annotations

import argparse
import getpass
import json
import sys
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass
from typing import Any, Optional

import httpx


DEFAULT_URL = (
    "https://jzyx.zcst.edu.cn/_web/_apps/welcomeNew/api/student/dorm.rst"
)
MAX_WORKERS = 10
MIN_INTERVAL = 0.1


@dataclass
class Result:
    attempt: int
    status: Optional[int]
    text: str
    success: bool = False
    error: Optional[str] = None


def parse_cookie(raw: str) -> dict[str, str]:
    """将浏览器复制的 `a=1; b=2` Cookie 字符串转换为字典。"""
    cookies: dict[str, str] = {}
    for item in raw.split(";"):
        item = item.strip()
        if not item or "=" not in item:
            continue
        name, value = item.split("=", 1)
        name = name.strip()
        if name:
            cookies[name] = value.strip()
    if not cookies:
        raise ValueError("Cookie 格式不正确，应类似：JSESSIONID=...; token=...")
    return cookies


def is_success_response(
    status_code: int, body: str, success_text: Optional[str]
) -> bool:
    """仅将接口约定的 ``resultCode == 0`` 视为选宿成功。"""
    if not 200 <= status_code < 300:
        return False

    try:
        payload: Any = json.loads(body)
    except json.JSONDecodeError:
        return False

    if not isinstance(payload, dict) or payload.get("resultCode") != 0:
        return False
    return success_text is None or success_text in body


def send_once(
    attempt: int,
    url: str,
    sid: str,
    cookies: dict[str, str],
    timeout: float,
    success_text: Optional[str],
) -> Result:
    try:
        # 每个线程独立 Client，避免在线程间共享连接状态。
        with httpx.Client(http2=True, cookies=cookies, timeout=timeout) as client:
            response = client.post(
                url,
                params={"tt": str(int(time.time() * 1000))},
                data={"sid": sid},
                headers={
                    "Accept": "*/*",
                    "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
                    "X-Requested-With": "XMLHttpRequest",
                    "Referer": (
                        "https://jzyx.zcst.edu.cn/_web/_apps/welcomeNew/"
                        "studentAffair/checkArrange.html"
                    ),
                },
            )
            response_body = response.text
            body = response_body[:2000]
            success = is_success_response(
                response.status_code, response_body, success_text
            )
            if success:
                body = "[成功判定] " + body
            return Result(attempt, response.status_code, body, success=success)
    except (httpx.HTTPError, ValueError) as exc:
        return Result(attempt, None, "", error=str(exc))


def main() -> int:
    parser = argparse.ArgumentParser(description="受控的宿舍接口请求工具（HTTP/2）")
    parser.add_argument("--url", default=DEFAULT_URL, help="接口 URL")
    parser.add_argument("--sid", help="SID；不提供则交互输入")
    parser.add_argument("--cookie", help="Cookie；不提供则安全地交互输入")
    parser.add_argument("--workers", type=int, default=2, help="并发数，范围 1-10，默认 2")
    parser.add_argument(
        "--interval",
        type=float,
        default=0.4,
        help="请求周期秒数；多线程会在周期内均匀错开，至少 0.1",
    )
    parser.add_argument("--timeout", type=float, default=15.0, help="单次超时秒数")
    parser.add_argument(
        "--success-text",
        help="额外的成功文本；设置后需同时满足 resultCode=0 且包含此文本",
    )
    parser.add_argument(
        "--attempts",
        type=int,
        help="最多请求次数；省略时持续请求，首次成功后始终自动停止",
    )
    args = parser.parse_args()

    if args.workers < 1 or args.workers > MAX_WORKERS:
        parser.error(f"--workers 必须在 1 到 {MAX_WORKERS} 之间")
    if args.interval < MIN_INTERVAL:
        parser.error(f"--interval 不能小于 {MIN_INTERVAL} 秒")
    if args.attempts is not None and args.attempts < 1:
        parser.error("--attempts 必须大于 0")

    sid = args.sid or input("SID: ").strip()
    raw_cookie = args.cookie or getpass.getpass("Cookie（输入不会回显）: ").strip()
    if not sid:
        parser.error("SID 不能为空")
    try:
        cookies = parse_cookie(raw_cookie)
    except ValueError as exc:
        parser.error(str(exc))

    # 多线程时，将一个请求周期均匀分摊到各线程的启动时间上。
    # 例如 interval=0.1、workers=2 时，任务启动时间为 0、0.05、0.1……
    launch_interval = args.interval / args.workers
    request_limit = "持续" if args.attempts is None else f"最多 {args.attempts} 次"
    print(
        f"HTTP/2 已启用；{request_limit}请求、并发 {args.workers}、"
        f"周期 {args.interval:g} 秒、线程启动错开 {launch_interval:g} 秒。"
    )
    print("首次收到 resultCode=0 后会停止新请求；按 Ctrl+C 可手动停止。")

    # 保持有限的在途请求，并将任务启动时间均匀错开，避免同时提交。
    next_send = time.monotonic()
    attempt = 0
    successful_attempt: Optional[int] = None
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = set()
        try:
            while successful_attempt is None:
                while (
                    successful_attempt is None
                    and len(futures) < args.workers
                    and (args.attempts is None or attempt < args.attempts)
                ):
                    delay = next_send - time.monotonic()
                    if delay > 0:
                        time.sleep(delay)
                    attempt += 1
                    next_send = time.monotonic() + launch_interval
                    futures.add(
                        pool.submit(
                            send_once,
                            attempt,
                            args.url,
                            sid,
                            cookies,
                            args.timeout,
                            args.success_text,
                        )
                    )

                if not futures:
                    break

                done, futures = wait(futures, return_when=FIRST_COMPLETED)
                for future in done:
                    result = future.result()
                    if result.error:
                        print(f"第 {result.attempt} 次失败：{result.error}", file=sys.stderr)
                    else:
                        print(f"第 {result.attempt} 次 HTTP {result.status}:\n{result.text}")
                        if result.success and successful_attempt is None:
                            successful_attempt = result.attempt
                            print(
                                f"第 {successful_attempt} 次确认选宿成功，"
                                "停止提交新的请求。"
                            )
        except KeyboardInterrupt:
            print("\n已停止请求。")

    if successful_attempt is None and args.attempts is not None:
        print(f"达到请求上限（{args.attempts} 次），未收到成功响应。")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
