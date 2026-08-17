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
DEFAULT_BEDS_URL = (
    "https://jzyx.zcst.edu.cn/_web/_apps/welcomeNew/api/student/dorms.rst"
)
MAX_WORKERS = 10
MIN_INTERVAL = 0.1
BED_PAGE_SIZE = 100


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


def parse_bed_payload(payload: Any) -> tuple[list[dict[str, Any]], int]:
    """验证床位查询响应，并提取床位数据与总数。"""
    if not isinstance(payload, dict) or payload.get("resultCode") != 0:
        message = payload.get("errorMsg", "未知响应") if isinstance(payload, dict) else "响应不是 JSON 对象"
        raise ValueError(message)

    result = payload.get("result")
    if not isinstance(result, dict) or not isinstance(result.get("data"), list):
        raise ValueError("床位查询响应缺少 result.data")

    beds = [item for item in result["data"] if isinstance(item, dict)]
    total = result.get("total", len(beds))
    return beds, total if isinstance(total, int) else len(beds)


def fetch_bed_page(
    url: str,
    cookies: dict[str, str],
    timeout: float,
    begin: int,
    campus: str,
    building: str,
    dormitory: str,
    bed: str,
    choose_dorm_status: str,
) -> tuple[list[dict[str, Any]], int]:
    """读取当前账号可见的床位及其 SID。"""
    with httpx.Client(http2=True, cookies=cookies, timeout=timeout) as client:
        response = client.get(
            url,
            params={
                "tt": str(int(time.time() * 1000)),
                "begin": str(begin),
                "length": str(BED_PAGE_SIZE),
                "campus": campus,
                "building": building,
                "dormitory": dormitory,
                "chooseDormStatus": choose_dorm_status,
                "bed": bed,
                "totalSize": "0",
            },
            headers={
                "Accept": "application/json, text/javascript, */*; q=0.01",
                "X-Requested-With": "XMLHttpRequest",
                "Referer": (
                    "https://jzyx.zcst.edu.cn/_web/_apps/welcomeNew/"
                    "studentAffair/checkArrange.html"
                ),
            },
        )
        response.raise_for_status()
        return parse_bed_payload(response.json())


def fetch_beds(
    url: str,
    cookies: dict[str, str],
    timeout: float,
    campus: str,
    building: str,
    dormitory: str,
    bed: str,
    choose_dorm_status: str,
) -> tuple[list[dict[str, Any]], int]:
    """自动翻页读取当前账号可见的全部床位及其 SID。"""
    all_beds: list[dict[str, Any]] = []
    total = 0

    while True:
        beds, total = fetch_bed_page(
            url,
            cookies,
            timeout,
            len(all_beds),
            campus,
            building,
            dormitory,
            bed,
            choose_dorm_status,
        )
        all_beds.extend(beds)
        if not beds or len(all_beds) >= total:
            return all_beds, total


def print_beds(beds: list[dict[str, Any]], total: int) -> None:
    """以便于复制 SID 的单行格式输出床位列表。"""
    print(f"本次返回 {len(beds)} 条，共 {total} 条床位记录。")
    if not beds:
        print("没有符合条件的床位记录。")
        return

    for item in beds:
        status = item.get("status")
        status_text = "已选中" if status is True else "可选" if status is False else "状态未知"
        print(
            f"[{status_text}] {item.get('campus', '')} {item.get('building', '')} "
            f"{item.get('dormitory', '')} 室 {item.get('bed', '')} 号床 "
            f"| SID: {item.get('sid', '')}"
        )


def should_list_beds(answer: str) -> bool:
    """交互式查询默认开启，只有明确否定时才进入选宿请求。"""
    return answer.strip().lower() not in {"n", "no", "否"}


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
    parser.add_argument(
        "--list-beds", action="store_true", help="查询当前账号可见床位并显示 SID，再继续选宿"
    )
    parser.add_argument("--beds-url", default=DEFAULT_BEDS_URL, help="床位列表接口 URL")
    parser.add_argument("--campus", default="", help="查询床位时按校区筛选")
    parser.add_argument("--building", default="", help="查询床位时按楼栋筛选")
    parser.add_argument("--dormitory", default="", help="查询床位时按宿舍号筛选")
    parser.add_argument("--bed", default="", help="查询床位时按床位号筛选")
    parser.add_argument(
        "--choose-dorm-status", default="", help="床位列表接口的 chooseDormStatus 参数"
    )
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
    raw_cookie = args.cookie or getpass.getpass("Cookie（输入不会回显）: ").strip()
    try:
        cookies = parse_cookie(raw_cookie)
    except ValueError as exc:
        parser.error(str(exc))

    if not args.list_beds and not args.sid:
        args.list_beds = should_list_beds(input("是否查询床位 SID？[Y/n]: "))

    if args.list_beds:
        try:
            beds, total = fetch_beds(
                args.beds_url,
                cookies,
                args.timeout,
                args.campus,
                args.building,
                args.dormitory,
                args.bed,
                args.choose_dorm_status,
            )
        except (httpx.HTTPError, ValueError) as exc:
            print(f"床位查询失败：{exc}", file=sys.stderr)
            return 1
        print_beds(beds, total)
        print("查询完成，请从上方复制目标床位的 SID 继续选择。")

    sid = args.sid or input("SID: ").strip()
    if not sid:
        parser.error("SID 不能为空")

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
