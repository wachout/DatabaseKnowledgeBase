"""通用工具函数"""

import json
import logging
import re

logger = logging.getLogger(__name__)


def safe_json_parse(text: str) -> dict | None:
    """安全解析 JSON 字符串，支持从 markdown code block 中提取"""
    if not text:
        return None
    # 尝试从 ```json ... ``` 中提取
    match = re.search(r"```(?:json)?\s*\n?(.*?)\n?\s*```", text, re.DOTALL)
    if match:
        text = match.group(1)
    try:
        return json.loads(text.strip())
    except json.JSONDecodeError as e:
        logger.warning(f"JSON parse failed: {e}")
        return None


def truncate_text(text: str, max_length: int = 500) -> str:
    """截断文本到指定长度"""
    if len(text) <= max_length:
        return text
    return text[:max_length] + "..."


def build_table_info_text(table_meta_list: list) -> str:
    """将表元数据列表格式化为文本，供 LLM 使用"""
    lines = []
    for table in table_meta_list:
        table_name = table.get("table_name", "") if isinstance(table, dict) else getattr(table, "table_name", "")
        comment = table.get("comment", "") if isinstance(table, dict) else getattr(table, "comment", "")
        columns = table.get("columns", []) if isinstance(table, dict) else getattr(table, "columns", [])

        header = f"表名: {table_name}"
        if comment:
            header += f" (说明: {comment})"
        lines.append(header)

        for col in columns:
            col_name = col.get("name", "") if isinstance(col, dict) else getattr(col, "name", "")
            col_type = col.get("type", "") if isinstance(col, dict) else getattr(col, "type", "")
            col_comment = col.get("comment", "") if isinstance(col, dict) else getattr(col, "comment", "")
            is_pk = col.get("is_pk", False) if isinstance(col, dict) else getattr(col, "is_pk", False)

            col_line = f"  - {col_name} ({col_type})"
            if is_pk:
                col_line += " [PK]"
            if col_comment:
                col_line += f" -- {col_comment}"
            lines.append(col_line)
        lines.append("")

    return "\n".join(lines)
