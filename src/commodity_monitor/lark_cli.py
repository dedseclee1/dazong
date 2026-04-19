from __future__ import annotations

import json
import os
import shutil
import subprocess
from collections.abc import Iterable

from .models import AppConfig

TABLE_SCHEMAS: dict[str, list[dict[str, object]]] = {
    "商品主数据": [
        {"type": "text", "name": "商品编码"},
        {"type": "text", "name": "商品名称"},
        {"type": "text", "name": "主数据源"},
        {"type": "text", "name": "备用数据源"},
        {"type": "text", "name": "页面链接"},
        {"type": "text", "name": "规格口径"},
        {"type": "text", "name": "单位"},
        {"type": "checkbox", "name": "是否启用"},
    ],
    "价格快照": [
        {"type": "text", "name": "商品名称"},
        {"type": "text", "name": "报价日期"},
        {"type": "number", "name": "参考价"},
        {"type": "text", "name": "单位"},
        {"type": "text", "name": "来源名称"},
        {"type": "text", "name": "来源链接"},
        {"type": "text", "name": "抓取方式"},
        {"type": "text", "name": "抓取时间"},
        {"type": "text", "name": "原始文本"},
    ],
    "风险规则": [
        {"type": "text", "name": "商品名称"},
        {"type": "number", "name": "黄灯阈值"},
        {"type": "number", "name": "红灯阈值"},
        {"type": "number", "name": "近5日阈值"},
        {"type": "number", "name": "近10日阈值"},
    ],
    "风险预警": [
        {"type": "text", "name": "日期"},
        {"type": "text", "name": "商品名称"},
        {"type": "text", "name": "风险等级"},
        {"type": "number", "name": "最新价格"},
        {"type": "number", "name": "1日涨幅"},
        {"type": "number", "name": "5日涨幅"},
        {"type": "number", "name": "10日涨幅"},
        {"type": "text", "name": "触发原因"},
        {"type": "text", "name": "建议动作"},
    ],
    "日报汇总": [
        {"type": "text", "name": "日期"},
        {"type": "number", "name": "监控商品数"},
        {"type": "number", "name": "黄灯数"},
        {"type": "number", "name": "红灯数"},
        {"type": "text", "name": "重点商品"},
        {"type": "text", "name": "AI摘要"},
    ],
    "采集日志": [
        {"type": "text", "name": "任务批次"},
        {"type": "text", "name": "商品名称"},
        {"type": "text", "name": "执行状态"},
        {"type": "text", "name": "失败原因"},
        {"type": "checkbox", "name": "是否已切备用源"},
    ],
}


class LarkCLIError(RuntimeError):
    """Raised when lark-cli command fails."""


class LarkCLI:
    def __init__(self, binary: str = "lark-cli", profile: str = ""):
        self.binary = binary
        self.profile = profile

    def ensure_base(self, config: AppConfig) -> str:
        base_token = config.lark.base.base_token.strip()
        if base_token:
            return base_token
        if not config.lark.base.create_if_missing:
            raise LarkCLIError("未提供 base_token，且 create_if_missing=false。")

        payload = self.run(
            [
                "base",
                "+base-create",
                "--name",
                config.lark.base.base_name,
                "--time-zone",
                config.timezone,
                "--as",
                config.lark.base.identity,
            ]
            + (
                ["--folder-token", config.lark.base.folder_token]
                if config.lark.base.folder_token
                else []
            )
        )
        token = self._find_first(payload, {"app_token", "base_token", "token"})
        if not token:
            raise LarkCLIError(f"创建 Base 成功，但未从返回中解析出 token: {payload}")
        return token

    def ensure_tables(self, base_token: str, identity: str) -> None:
        existing = {item.get("name", "") for item in self.table_list(base_token, identity)}
        for table_name, fields in TABLE_SCHEMAS.items():
            if table_name in existing:
                continue
            self.run(
                [
                    "base",
                    "+table-create",
                    "--base-token",
                    base_token,
                    "--name",
                    table_name,
                    "--fields",
                    json.dumps(fields, ensure_ascii=False),
                    "--as",
                    identity,
                ]
            )

    def table_list(self, base_token: str, identity: str) -> list[dict]:
        payload = self.run(
            [
                "base",
                "+table-list",
                "--base-token",
                base_token,
                "--as",
                identity,
            ]
        )
        items = self._find_first(payload, {"items", "tables"})
        return items if isinstance(items, list) else []

    def record_upsert(
        self,
        *,
        base_token: str,
        table_name: str,
        record: dict[str, object],
        identity: str,
        record_id: str = "",
    ) -> str | None:
        command = [
            "base",
            "+record-upsert",
            "--base-token",
            base_token,
            "--table-id",
            table_name,
            "--json",
            json.dumps(record, ensure_ascii=False),
            "--as",
            identity,
        ]
        if record_id:
            command.extend(["--record-id", record_id])

        payload = self.run(command)
        return self._find_first(payload, {"record_id", "recordId", "id"})

    def list_records(
        self,
        *,
        base_token: str,
        table_name: str,
        identity: str,
        limit: int = 200,
    ) -> list[dict[str, object]]:
        offset = 0
        records: list[dict[str, object]] = []

        while True:
            payload = self.run(
                [
                    "base",
                    "+record-list",
                    "--base-token",
                    base_token,
                    "--table-id",
                    table_name,
                    "--as",
                    identity,
                    "--limit",
                    str(limit),
                    "--offset",
                    str(offset),
                ]
            )
            payload_data = payload.get("data", {}) if isinstance(payload, dict) else {}
            data = payload_data.get("data", [])
            fields = payload_data.get("fields", [])
            record_ids = payload_data.get("record_id_list", [])
            has_more = bool(payload_data.get("has_more", False))

            for row, record_id in zip(data, record_ids):
                item = {field: value for field, value in zip(fields, row)}
                item["__record_id"] = record_id
                records.append(item)

            if not has_more:
                break
            offset += limit

        return records

    def send_message(
        self,
        *,
        markdown: str,
        chat_id: str,
        user_id: str,
        identity: str,
    ) -> None:
        command = [
            "im",
            "+messages-send",
            "--as",
            identity,
            "--markdown",
            markdown,
        ]
        if chat_id:
            command.extend(["--chat-id", chat_id])
        elif user_id:
            command.extend(["--user-id", user_id])
        else:
            raise LarkCLIError("飞书消息发送需要 chat_id 或 user_id。")

        self.run(command)

    def run(self, args: Iterable[str]) -> object:
        command = self._build_command(args)
        result = subprocess.run(
            command,
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        if result.returncode != 0:
            raise LarkCLIError(result.stderr.strip() or result.stdout.strip() or "lark-cli 执行失败")

        stdout = result.stdout.strip()
        if not stdout:
            return {}
        try:
            return json.loads(stdout)
        except json.JSONDecodeError:
            return {"raw": stdout}

    def _find_first(self, node: object, keys: set[str]) -> object | None:
        if isinstance(node, dict):
            for key, value in node.items():
                if key in keys:
                    return value
                found = self._find_first(value, keys)
                if found is not None:
                    return found
        if isinstance(node, list):
            for item in node:
                found = self._find_first(item, keys)
                if found is not None:
                    return found
        return None

    def _build_command(self, args: Iterable[str]) -> list[str]:
        resolved = shutil.which(self.binary)
        if resolved:
            command = [resolved, *args]
            return self._apply_profile(command)

        if os.name == "nt":
            ps1 = shutil.which(f"{self.binary}.ps1") or shutil.which(self.binary)
            if ps1 and ps1.lower().endswith(".ps1"):
                command = [
                    "powershell",
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    ps1,
                    *args,
                ]
                return self._apply_profile(command)

            cmd = shutil.which(f"{self.binary}.cmd")
            if cmd:
                command = [cmd, *args]
                return self._apply_profile(command)

        raise LarkCLIError(f"找不到可执行文件: {self.binary}")

    def _apply_profile(self, command: list[str]) -> list[str]:
        if not self.profile:
            return command

        insert_at = 1
        if command[0].lower().endswith("powershell") or command[0].lower().endswith("powershell.exe"):
            insert_at = len(command)
            file_index = command.index("-File") if "-File" in command else -1
            if file_index != -1:
                insert_at = file_index + 2

        return [*command[:insert_at], "--profile", self.profile, *command[insert_at:]]
