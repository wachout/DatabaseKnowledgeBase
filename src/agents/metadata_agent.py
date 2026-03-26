"""步骤1/1.2: 加载数据库结构 & 元数据快速通道"""

import logging
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from knowledge.knowledge_base import knowledge_base
from llm.llm_client import llm_client
from llm.prompts import METADATA_SYSTEM_PROMPT

logger = logging.getLogger(__name__)


class MetadataAgent:
    """元数据智能体：加载DB结构 & 元数据快速通道判断"""
    
    def load_schema(self, db_id: str) -> list[dict]:
        """加载数据库完整 schema，返回 list[dict] (TableMeta.to_dict 格式)
        
        Args:
            db_id: 数据库唯一标识
            
        Returns:
            表结构列表，每个元素为 TableMeta.to_dict() 格式
        """
        tables = knowledge_base.get_schema(db_id)
        result = [t.to_dict() for t in tables]
        logger.info(f"Loaded schema for '{db_id}': {len(result)} tables")
        return result
    
    def is_metadata_query(self, query: str, schema: list[dict]) -> dict | None:
        """判断是否为元数据查询（如"有哪些表""某表有什么字段"）
        
        使用 LLM 判断。如果是元数据查询，直接返回结果 dict；如果不是，返回 None。
        
        Args:
            query: 用户问题
            schema: 数据库 schema（TableMeta.to_dict 格式列表）
            
        Returns:
            如果是元数据查询，返回 {"is_metadata": True, "answer": "..."}
            如果不是元数据查询，返回 None
        """
        # 构建简化的 schema 摘要（只列表名和注释，不列所有列）
        schema_summary = ""
        for table in schema:
            table_name = table["table_name"]
            comment = table.get("comment", "") or ""
            col_count = len(table.get("columns", []))
            schema_summary += f"- {table_name}: {comment} ({col_count}列)\n"
        
        # 使用 LLM 判断
        messages = [{"role": "user", "content": f"数据库表概览:\n{schema_summary}\n\n用户问题: {query}"}]
        result = llm_client.chat_json(messages=messages, system_prompt=METADATA_SYSTEM_PROMPT)
        
        if not result:
            logger.warning("Failed to get LLM response for metadata query check")
            return None
        
        # 检查是否为元数据查询（prompts.py 中返回的是 is_metadata_query）
        if result.get("is_metadata_query"):
            logger.info(f"Detected metadata query: type={result.get('metadata_type')}")
            
            # 根据元数据类型生成详细回答
            answer = self._generate_metadata_answer(query, schema, result)
            
            return {
                "is_metadata": True,
                "answer": answer,
                "metadata_type": result.get("metadata_type"),
                "target_object": result.get("target_object"),
                "confidence": result.get("confidence", 0.9)
            }
        
        return None
    
    def _generate_metadata_answer(self, query: str, schema: list[dict], llm_result: dict) -> str:
        """根据元数据查询类型生成详细回答
        
        Args:
            query: 用户问题
            schema: 数据库 schema
            llm_result: LLM 判断结果
            
        Returns:
            元数据查询的回答文本
        """
        metadata_type = llm_result.get("metadata_type", "tables")
        target_object = llm_result.get("target_object")
        
        if metadata_type == "tables":
            # 列出所有表
            table_list = []
            for table in schema:
                table_name = table["table_name"]
                comment = table.get("comment", "") or "无说明"
                col_count = len(table.get("columns", []))
                table_list.append(f"- {table_name}: {comment} (共{col_count}列)")
            
            return f"数据库共有 {len(schema)} 张表:\n" + "\n".join(table_list)
        
        elif metadata_type == "columns" and target_object:
            # 列出指定表的所有列
            target_lower = target_object.lower()
            for table in schema:
                if table["table_name"].lower() == target_lower:
                    columns = table.get("columns", [])
                    col_lines = []
                    for col in columns:
                        col_name = col.get("name", "")
                        col_type = col.get("type", "")
                        col_comment = col.get("comment", "") or ""
                        is_pk = col.get("is_pk", False)
                        
                        line = f"- {col_name} ({col_type})"
                        if is_pk:
                            line += " [主键]"
                        if col_comment:
                            line += f": {col_comment}"
                        col_lines.append(line)
                    
                    table_comment = table.get("comment", "") or ""
                    header = f"表 {table['table_name']}"
                    if table_comment:
                        header += f" ({table_comment})"
                    header += f" 共有 {len(columns)} 个字段:\n"
                    
                    return header + "\n".join(col_lines)
            
            # 未找到指定表
            return f"未找到名为 '{target_object}' 的表。请检查表名是否正确。"
        
        elif metadata_type == "relationships":
            # 列出表之间的关系（基于外键）
            relationships = []
            for table in schema:
                table_name = table["table_name"]
                for col in table.get("columns", []):
                    fk_ref = col.get("fk_ref")
                    if fk_ref:
                        col_name = col.get("name", "")
                        relationships.append(f"- {table_name}.{col_name} -> {fk_ref}")
            
            if relationships:
                return "表之间的关联关系:\n" + "\n".join(relationships)
            else:
                return "未检测到明确的外键关系。表之间可能通过命名约定（如 xxx_id）进行关联。"
        
        elif metadata_type == "constraints":
            # 列出主键约束
            pk_info = []
            for table in schema:
                table_name = table["table_name"]
                pks = [col.get("name") for col in table.get("columns", []) if col.get("is_pk")]
                if pks:
                    pk_info.append(f"- {table_name}: 主键 ({', '.join(pks)})")
            
            if pk_info:
                return "主键约束信息:\n" + "\n".join(pk_info)
            else:
                return "未检测到主键约束信息。"
        
        # 默认返回 LLM 的原始理由
        return llm_result.get("reason", "这是一个关于数据库结构的查询。")


# 模块级实例
metadata_agent = MetadataAgent()
