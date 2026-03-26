"""步骤4: 结果增强 - 列映射与解释"""

import re
import logging
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from llm.llm_client import llm_client
from llm.prompts import RESULT_ENHANCE_SYSTEM_PROMPT

logger = logging.getLogger(__name__)


class ResultAgent:
    """结果增强智能体：列映射、描述补充、逻辑计算说明"""
    
    def enhance(
        self,
        query: str,
        generated_sql: str,
        execution_result: dict,
        intent: dict,
        table_info_list: list[dict]
    ) -> dict:
        """结果增强: 列映射、描述补充
        
        Args:
            query: 用户问题
            generated_sql: 生成的 SQL
            execution_result: SQL 执行结果 {"columns": [...], "rows": [...]}
            intent: 意图识别结果
            table_info_list: 表结构列表
            
        Returns:
            {
                "columns_with_description": [{"column": "col", "table": "t", "description": "..."}],
                "columns_with_table_prefix": ["table.column"],
                "logical_calculations": ["计算逻辑说明"],
                "tables_used": ["table1", "table2"]
            }
        """
        if not execution_result or not execution_result.get("columns"):
            return {
                "columns_with_description": [],
                "columns_with_table_prefix": [],
                "logical_calculations": [],
                "tables_used": intent.get("relevant_tables", [])
            }
        
        result_columns = execution_result["columns"]
        
        # 1. 尝试从意图识别结果做列映射
        column_mapping = self._map_from_intent(result_columns, intent, table_info_list)
        
        # 2. 对未映射的列，回退到 SQL 字符串匹配
        unmapped = [col for col in result_columns if col not in column_mapping]
        if unmapped:
            sql_mapping = self._map_from_sql(unmapped, generated_sql, table_info_list)
            column_mapping.update(sql_mapping)
        
        # 3. 构建增强结果
        columns_with_description = []
        columns_with_table_prefix = []
        
        for col in result_columns:
            mapping = column_mapping.get(col, {})
            table_name = mapping.get("table", "")
            description = mapping.get("description", "")
            
            columns_with_description.append({
                "column": col,
                "table": table_name,
                "description": description
            })
            
            prefix = f"{table_name}.{col}" if table_name else col
            columns_with_table_prefix.append(prefix)
        
        # 4. 改写执行结果中的列名为 table.column 形式
        if execution_result.get("rows"):
            enhanced_rows = []
            for row in execution_result["rows"]:
                new_row = {}
                for i, col in enumerate(result_columns):
                    prefix_col = columns_with_table_prefix[i] if i < len(columns_with_table_prefix) else col
                    if isinstance(row, dict):
                        new_row[prefix_col] = row.get(col, None)
                    elif isinstance(row, (list, tuple)):
                        new_row[prefix_col] = row[i] if i < len(row) else None
                enhanced_rows.append(new_row)
            execution_result["rows"] = enhanced_rows
            execution_result["columns"] = columns_with_table_prefix
        
        # 5. 提取使用的表和逻辑计算
        tables_used = list(set(m.get("table", "") for m in column_mapping.values() if m.get("table")))
        if not tables_used:
            tables_used = intent.get("relevant_tables", [])
        
        # 逻辑计算说明（从 SQL 中提取聚合函数等）
        logical_calculations = self._extract_calculations(generated_sql)
        
        logger.info(f"Result enhanced: {len(columns_with_description)} columns, "
                   f"{len(tables_used)} tables, {len(logical_calculations)} calculations")
        
        return {
            "columns_with_description": columns_with_description,
            "columns_with_table_prefix": columns_with_table_prefix,
            "logical_calculations": logical_calculations,
            "tables_used": tables_used
        }
    
    def _map_from_intent(self, columns: list, intent: dict, table_info_list: list) -> dict:
        """从意图识别结果做列映射
        
        Args:
            columns: 结果集中的列名列表
            intent: 意图识别结果
            table_info_list: 表结构列表
            
        Returns:
            映射字典 {col_name: {"table": ..., "description": ...}}
        """
        mapping = {}
        relevant_columns = intent.get("relevant_columns", [])  # ["table.col" 格式]
        
        # 构建列信息查找表
        col_info_map = {}
        for table in table_info_list:
            t_name = table.get("table_name", "") if isinstance(table, dict) else getattr(table, "table_name", "")
            cols = table.get("columns", []) if isinstance(table, dict) else getattr(table, "columns", [])
            for c in cols:
                c_name = c.get("name", "") if isinstance(c, dict) else getattr(c, "name", "")
                c_comment = c.get("comment", "") if isinstance(c, dict) else getattr(c, "comment", "")
                col_info_map[f"{t_name}.{c_name}"] = {"table": t_name, "description": c_comment or ""}
                col_info_map[c_name.lower()] = {"table": t_name, "description": c_comment or ""}
        
        for col in columns:
            col_lower = col.lower()
            # 在 relevant_columns 中查找
            for rc in relevant_columns:
                if rc.lower().endswith(f".{col_lower}") or rc.lower() == col_lower:
                    if rc in col_info_map:
                        mapping[col] = col_info_map[rc]
                        break
            
            # 在全局列信息中查找
            if col not in mapping and col_lower in col_info_map:
                mapping[col] = col_info_map[col_lower]
        
        return mapping
    
    def _map_from_sql(self, columns: list, sql: str, table_info_list: list) -> dict:
        """从 SQL 字符串匹配列名
        
        Args:
            columns: 未映射的列名列表
            sql: SQL 语句
            table_info_list: 表结构列表
            
        Returns:
            映射字典 {col_name: {"table": ..., "description": ...}}
        """
        mapping = {}
        sql_lower = sql.lower()
        
        for table in table_info_list:
            t_name = table.get("table_name", "") if isinstance(table, dict) else getattr(table, "table_name", "")
            cols = table.get("columns", []) if isinstance(table, dict) else getattr(table, "columns", [])
            for c in cols:
                c_name = c.get("name", "") if isinstance(c, dict) else getattr(c, "name", "")
                c_comment = c.get("comment", "") if isinstance(c, dict) else getattr(c, "comment", "")
                
                # 检查 SQL 中是否出现 table.column 或 column
                if f"{t_name.lower()}.{c_name.lower()}" in sql_lower:
                    for col in columns:
                        if col.lower() == c_name.lower():
                            mapping[col] = {"table": t_name, "description": c_comment or ""}
                elif c_name.lower() in sql_lower:
                    for col in columns:
                        if col.lower() == c_name.lower() and col not in mapping:
                            mapping[col] = {"table": t_name, "description": c_comment or ""}
        
        return mapping
    
    def _extract_calculations(self, sql: str) -> list[str]:
        """从 SQL 中提取逻辑计算说明
        
        Args:
            sql: SQL 语句
            
        Returns:
            计算逻辑说明列表
        """
        calculations = []
        sql_upper = sql.upper()
        
        # 提取聚合函数
        agg_funcs = {"COUNT": "计数", "SUM": "求和", "AVG": "平均值", "MAX": "最大值", "MIN": "最小值"}
        for func, desc in agg_funcs.items():
            pattern = rf"{func}\s*\((.*?)\)"
            matches = re.findall(pattern, sql, re.IGNORECASE)
            for m in matches:
                calculations.append(f"{desc}({m.strip()})")
        
        # 提取 GROUP BY
        if "GROUP BY" in sql_upper:
            gb_match = re.search(r"GROUP\s+BY\s+(.*?)(?:HAVING|ORDER|LIMIT|$)", sql, re.IGNORECASE)
            if gb_match:
                calculations.append(f"按 {gb_match.group(1).strip()} 分组")
        
        # 提取 ORDER BY
        if "ORDER BY" in sql_upper:
            ob_match = re.search(r"ORDER\s+BY\s+(.*?)(?:LIMIT|$)", sql, re.IGNORECASE)
            if ob_match:
                calculations.append(f"按 {ob_match.group(1).strip()} 排序")
        
        # 提取 HAVING
        if "HAVING" in sql_upper:
            having_match = re.search(r"HAVING\s+(.*?)(?:ORDER|LIMIT|$)", sql, re.IGNORECASE)
            if having_match:
                calculations.append(f"筛选条件: {having_match.group(1).strip()}")
        
        # 提取 DISTINCT
        if "DISTINCT" in sql_upper:
            calculations.append("去重")
        
        # 提取 LIMIT
        if "LIMIT" in sql_upper:
            limit_match = re.search(r"LIMIT\s+(\d+)", sql, re.IGNORECASE)
            if limit_match:
                calculations.append(f"限制返回 {limit_match.group(1)} 条")
        
        return calculations


# 模块级实例
result_agent = ResultAgent()
