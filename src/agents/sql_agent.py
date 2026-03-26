"""步骤3: SQL 生成闭环"""

import json
import logging
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from database.connector import db_connector
from llm.llm_client import llm_client
from llm.prompts import SQL_GENERATION_SYSTEM_PROMPT, SQL_FIX_SYSTEM_PROMPT
from utils.helpers import build_table_info_text

logger = logging.getLogger(__name__)

MAX_RETRIES = 3


class SQLAgent:
    """SQL 智能体：SQL 生成 -> 执行 -> 检查 -> 失败则修复重试"""
    
    def generate_and_execute(
        self, 
        db_id: str, 
        query: str, 
        intent: dict, 
        table_info_list: list[dict],
        db_type: str
    ) -> dict:
        """SQL 生成 -> 执行 -> 检查 -> 失败则修复重试
        
        Args:
            db_id: 数据库唯一标识
            query: 用户问题
            intent: 意图识别结果
            table_info_list: 表结构列表
            db_type: 数据库类型 (sqlite/mysql/postgresql)
            
        Returns:
            {
                "generated_sql": "SELECT ...",
                "sql_type": "SELECT",
                "execution_result": {"columns": [...], "rows": [...]},
                "satisfaction_score": 0.9,
                "success": True/False,
                "error": None or "error message"
            }
        """
        # 构建表结构文本
        table_text = build_table_info_text(table_info_list)
        
        # 构建意图文本
        intent_text = json.dumps(intent, ensure_ascii=False, indent=2)
        
        # 确定数据库方言
        dialect = self._get_dialect_name(db_type)
        
        # 获取场景类型，用于指导 SQL 生成
        scene_type = intent.get("scene_type", "数据展示")
        
        # 1. 首次生成 SQL
        user_content = (
            f"数据库类型: {dialect}\n"
            f"场景类型: {scene_type}\n"
            f"数据库表结构:\n{table_text}\n"
            f"意图分析:\n{intent_text}\n"
            f"用户问题: {query}"
        )
        messages = [{"role": "user", "content": user_content}]
        
        # 格式化 system prompt，注入上下文
        formatted_sql_prompt = SQL_GENERATION_SYSTEM_PROMPT.format(
            dialect=dialect,
            table_info=table_text,
            intent_result=intent_text,
            scene_type=scene_type
        )
        sql_result = llm_client.chat_json(messages=messages, system_prompt=formatted_sql_prompt)
        
        if not sql_result or "sql" not in sql_result:
            logger.error("SQL generation failed: no SQL returned")
            return {
                "generated_sql": "",
                "sql_type": "",
                "execution_result": None,
                "satisfaction_score": 0.0,
                "success": False,
                "error": "SQL generation failed: LLM did not return valid SQL"
            }
        
        generated_sql = sql_result["sql"]
        sql_type = sql_result.get("sql_type", "SELECT")
        confidence = sql_result.get("confidence", 0.5)
        explanation = sql_result.get("explanation", "")
        
        logger.info(f"Generated SQL (confidence={confidence}): {generated_sql[:100]}...")
        
        # 只读校验：仅允许 SELECT 查询
        normalized = generated_sql.strip().lower()
        if not normalized.startswith("select"):
            logger.error(f"Non-SELECT SQL rejected: {generated_sql[:200]}")
            return {
                "generated_sql": generated_sql,
                "sql_type": sql_type,
                "execution_result": None,
                "satisfaction_score": 0.0,
                "success": False,
                "error": "仅允许执行 SELECT 查询，已拒绝非只读 SQL"
            }
        
        # 2. 执行 SQL 并重试循环
        last_error = None
        for attempt in range(MAX_RETRIES + 1):
            try:
                exec_result = db_connector.execute_sql(db_id, generated_sql)
                
                # 执行成功
                logger.info(f"SQL executed successfully on attempt {attempt + 1}")
                return {
                    "generated_sql": generated_sql,
                    "sql_type": sql_type,
                    "execution_result": exec_result,
                    "satisfaction_score": confidence,
                    "success": True,
                    "error": None,
                    "explanation": explanation
                }
                
            except Exception as e:
                error_msg = str(e)
                last_error = error_msg
                logger.warning(f"SQL execution failed (attempt {attempt + 1}/{MAX_RETRIES + 1}): {error_msg}")
                
                if attempt < MAX_RETRIES:
                    # 3. LLM 修复 SQL
                    fixed_sql = self._fix_sql(
                        original_sql=generated_sql,
                        error_message=error_msg,
                        table_text=table_text,
                        query=query,
                        dialect=dialect
                    )
                    
                    if fixed_sql and fixed_sql != generated_sql:
                        # 对修复后的 SQL 也做只读校验
                        fixed_normalized = fixed_sql.strip().lower()
                        if not fixed_normalized.startswith("select"):
                            logger.error(f"Non-SELECT fixed SQL rejected: {fixed_sql[:200]}")
                            return {
                                "generated_sql": fixed_sql,
                                "sql_type": sql_type,
                                "execution_result": None,
                                "satisfaction_score": 0.0,
                                "success": False,
                                "error": "仅允许执行 SELECT 查询，已拒绝非只读 SQL"
                            }
                        generated_sql = fixed_sql
                        confidence = confidence * 0.8  # 每次修复降低置信度
                        logger.info(f"SQL fixed, new confidence={confidence:.2f}")
                    else:
                        logger.warning("SQL fix returned same or empty SQL, stopping retries")
                        break
        
        # 所有重试都失败
        return {
            "generated_sql": generated_sql,
            "sql_type": sql_type,
            "execution_result": None,
            "satisfaction_score": 0.0,
            "success": False,
            "error": f"SQL execution failed after {MAX_RETRIES + 1} attempts. Last error: {last_error}"
        }
    
    def _fix_sql(
        self,
        original_sql: str,
        error_message: str,
        table_text: str,
        query: str,
        dialect: str
    ) -> str | None:
        """使用 LLM 修复 SQL
        
        Args:
            original_sql: 原始 SQL
            error_message: 错误信息
            table_text: 表结构文本
            query: 用户问题
            dialect: 数据库方言
            
        Returns:
            修复后的 SQL，如果修复失败返回 None
        """
        fix_content = (
            f"数据库类型: {dialect}\n"
            f"数据库表结构:\n{table_text}\n"
            f"原始SQL:\n{original_sql}\n"
            f"错误信息:\n{error_message}\n"
            f"用户问题: {query}"
        )
        fix_messages = [{"role": "user", "content": fix_content}]
        
        # 格式化 system prompt，注入上下文
        formatted_fix_prompt = SQL_FIX_SYSTEM_PROMPT.format(
            dialect=dialect,
            table_info=table_text,
            original_sql=original_sql,
            error_message=error_message
        )
        fix_result = llm_client.chat_json(messages=fix_messages, system_prompt=formatted_fix_prompt)
        
        if fix_result:
            # SQL_FIX_SYSTEM_PROMPT 返回的是 fixed_sql 而不是 sql
            fixed_sql = fix_result.get("fixed_sql")
            if fixed_sql:
                error_analysis = fix_result.get("error_analysis", "")
                fix_explanation = fix_result.get("fix_explanation", "")
                logger.info(f"SQL fix result: {error_analysis} -> {fix_explanation}")
                return fixed_sql
        
        return None
    
    def _get_dialect_name(self, db_type: str) -> str:
        """获取数据库方言名称"""
        db_type = db_type.lower()
        dialect_map = {
            "sqlite": "SQLite",
            "mysql": "MySQL",
            "postgresql": "PostgreSQL",
            "postgres": "PostgreSQL"
        }
        return dialect_map.get(db_type, "SQLite")


# 模块级实例
sql_agent = SQLAgent()
