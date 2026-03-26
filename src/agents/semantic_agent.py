# src/agents/semantic_agent.py
"""语义分析智能体 - 对数据库表和列进行语义分析和维度分类"""

import logging
import sys
import os
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from llm.llm_client import LLMClient, llm_client
from llm.prompts import SEMANTIC_ANALYSIS_SYSTEM_PROMPT
from database.models import TableMeta

logger = logging.getLogger(__name__)


class SemanticAgent:
    """语义分析智能体，对数据库表和列进行语义分析和维度分类"""

    def __init__(self, llm_client: LLMClient = None):
        """初始化语义分析智能体
        
        Args:
            llm_client: LLM 客户端，如果不提供则使用默认客户端
        """
        self.llm_client = llm_client or globals()['llm_client']

    def _format_table_info(self, table: TableMeta) -> str:
        """将 TableMeta 格式化为文本描述
        
        Args:
            table: 表元数据对象
            
        Returns:
            格式化的表信息文本
        """
        lines = [
            f"表名: {table.table_name}",
            f"表注释: {table.comment or '无'}",
            "列信息:"
        ]
        
        for col in table.columns:
            # 构建列描述
            col_parts = [f"- {col.name} ({col.type}"]
            
            # 添加主键标记
            if col.is_pk:
                col_parts.append(", 主键")
            
            # 添加外键标记
            if col.fk_ref:
                col_parts.append(f", 外键引用 {col.fk_ref}")
            
            col_parts.append(")")
            
            # 添加注释
            if col.comment:
                col_parts.append(f": {col.comment}")
            
            lines.append("".join(col_parts))
        
        return "\n".join(lines)

    def _get_default_result(self, table: TableMeta) -> dict:
        """获取默认的分析结果（所有列标记为 other）
        
        Args:
            table: 表元数据对象
            
        Returns:
            默认的分析结果字典
        """
        return {
            "table_subject": table.comment or f"表 {table.table_name}",
            "columns": [
                {
                    "column_name": col.name,
                    "dimension": "other",
                    "dimension_reason": "默认分类（LLM 分析失败）"
                }
                for col in table.columns
            ],
            "entities": [],
            "cross_table_entities": []
        }

    def analyze_table(self, table: TableMeta) -> dict:
        """对单表进行语义分析
        
        1. 将 TableMeta 格式化为文本描述（包含表名、注释、所有列信息）
        2. 调用 llm_client.chat_json()，system_prompt 用 SEMANTIC_ANALYSIS_SYSTEM_PROMPT
        3. 返回 LLM 分析结果 dict
        4. 如果 LLM 调用失败，返回默认结构（所有列标记为 other）
        
        Args:
            table: TableMeta 对象，包含表的完整元数据
            
        Returns:
            语义分析结果字典，包含：
            - table_subject: 表主体描述
            - columns: 列维度分类列表
            - entities: 涉及的实体列表
            - cross_table_entities: 可能的跨表关联实体
        """
        try:
            # 1. 格式化表信息
            table_info_text = self._format_table_info(table)
            
            # 2. 构建消息并调用 LLM
            messages = [{"role": "user", "content": table_info_text}]
            result = self.llm_client.chat_json(
                messages=messages,
                system_prompt=SEMANTIC_ANALYSIS_SYSTEM_PROMPT
            )
            
            # 3. 检查 LLM 返回结果
            if not result:
                logger.warning(f"LLM analysis failed for table {table.table_name}, using default result")
                return self._get_default_result(table)
            
            # 4. 验证必要字段存在
            required_fields = ["table_subject", "columns", "entities", "cross_table_entities"]
            for field in required_fields:
                if field not in result:
                    logger.warning(f"Missing field '{field}' in LLM result for table {table.table_name}")
                    result[field] = [] if field != "table_subject" else (table.comment or f"表 {table.table_name}")
            
            logger.info(f"Successfully analyzed table {table.table_name}: "
                       f"subject='{result.get('table_subject', '')}', "
                       f"entities={result.get('entities', [])}")
            
            return result
            
        except Exception as e:
            logger.error(f"Error analyzing table {table.table_name}: {e}")
            return self._get_default_result(table)

    def analyze_database(self, tables: list) -> dict:
        """对整个数据库所有表进行批量语义分析
        
        1. 遍历每个 TableMeta，调用 analyze_table()
        2. 汇总所有实体信息，识别跨表共享实体
        3. 返回格式化的分析结果
        
        Args:
            tables: TableMeta 对象列表
            
        Returns:
            数据库语义分析结果，包含：
            - tables: 各表的分析结果
            - shared_entities: 出现在多个表中的共享实体
            - entity_table_mapping: 实体到表的映射关系
        """
        result = {
            "tables": {},
            "shared_entities": [],
            "entity_table_mapping": defaultdict(list)
        }
        
        # 1. 遍历每个表进行分析
        for table in tables:
            try:
                table_result = self.analyze_table(table)
                result["tables"][table.table_name] = table_result
                
                # 2. 收集实体信息，建立实体到表的映射
                entities = table_result.get("entities", [])
                for entity in entities:
                    if entity:  # 过滤空值
                        result["entity_table_mapping"][entity].append(table.table_name)
                
                # 同时收集跨表关联实体
                cross_entities = table_result.get("cross_table_entities", [])
                for entity in cross_entities:
                    if entity and entity not in entities:  # 避免重复
                        result["entity_table_mapping"][entity].append(table.table_name)
                        
            except Exception as e:
                logger.error(f"Failed to analyze table {table.table_name}: {e}")
                # 继续处理其他表
                continue
        
        # 3. 识别共享实体（出现在 2+ 个表中的实体）
        for entity, table_list in result["entity_table_mapping"].items():
            if len(table_list) >= 2:
                result["shared_entities"].append(entity)
        
        # 转换 defaultdict 为普通 dict
        result["entity_table_mapping"] = dict(result["entity_table_mapping"])
        
        logger.info(f"Database analysis complete: {len(result['tables'])} tables analyzed, "
                   f"{len(result['shared_entities'])} shared entities found")
        
        return result


# 模块级实例
semantic_agent = SemanticAgent()
