from __future__ import annotations

import argparse
import sys

from .pipeline import MonitorPipeline


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Commodity monitor demo")
    subparsers = parser.add_subparsers(dest="command", required=True)

    run_parser = subparsers.add_parser("run", help="采集、分析并同步飞书")
    run_parser.add_argument("--config", required=True, help="TOML 配置文件路径")
    run_parser.add_argument("--allow-playwright", action="store_true", help="允许在连续失败后启用 Playwright")
    run_parser.add_argument("--no-lark", action="store_true", help="禁用飞书写回和消息发送")

    bootstrap_parser = subparsers.add_parser("bootstrap-base", help="创建并初始化飞书 Base")
    bootstrap_parser.add_argument("--config", required=True, help="TOML 配置文件路径")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "bootstrap-base":
        pipeline = MonitorPipeline.from_config_file(args.config)
        token = pipeline.bootstrap_base()
        print(f"Base 初始化完成，base_token={token}")
        return 0

    if args.command == "run":
        pipeline = MonitorPipeline.from_config_file(
            args.config,
            allow_playwright=args.allow_playwright,
            disable_lark=args.no_lark,
        )
        summary = pipeline.run()
        print(summary.daily_message)
        return 0

    parser.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
