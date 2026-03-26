"""步骤2: 意图识别智能体"""

import logging
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from llm.llm_client import llm_client
from llm.prompts import INTENT_SYSTEM_PROMPT
from utils.helpers import build_table_info_text

logger = logging.getLogger(__name__)


class IntentAgent:
    """意图识别智能体：识别用户查询意图，映射到具体的表和字段"""
    
    def recognize(self, query: str, table_info_list: list[dict], decomposition: dict) -> dict:
        """意图识别
        
        Args:
            query: 用户问题
            table_info_list: 缩小后的表结构列表
            decomposition: 问题拆解结果（包含 analysis 等信息）
            
        Returns:
            {
                "main_entity": "主实体",
                "attributes": ["属性1"],
                "metrics": ["指标1"],
                "time_dimension": "时间维度",
                "relationships": ["关系描述"],
                "relevant_tables": ["表名"],
                "relevant_columns": ["表名.列名"],
                "query_type": "aggregation|filter|join|simple"
            }
        """
        # 构建表结构文本
        table_text = build_table_info_text(table_info_list)
        
        # 获取问题分析结果
        analysis = decomposition.get("analysis", "")
        entities = decomposition.get("entities", [])
        metrics = decomposition.get("metrics", [])
        time_dims = decomposition.get("time_dimensions", [])
        
        # 构建额外的上下文信息
        context_parts = []
        if analysis:
            context_parts.append(f"问题分析: {analysis}")
        if entities:
            context_parts.append(f"识别到的实体: {', '.join(entities)}")
        if metrics:
            context_parts.append(f"识别到的指标: {', '.join(metrics)}")
        if time_dims:
            context_parts.append(f"时间维度: {', '.join(time_dims)}")
        
        context_text = "\n".join(context_parts) if context_parts else "无额外分析信息"
        
        # 构建用户消息
        user_content = f"数据库表结构:\n{table_text}\n\n{context_text}\n\n用户问题: {query}"
        messages = [{"role": "user", "content": user_content}]
        
        # 调用 LLM 进行意图识别，格式化 system prompt 注入表结构
        formatted_intent_prompt = INTENT_SYSTEM_PROMPT.format(table_info=table_text)
        result = llm_client.chat_json(messages=messages, system_prompt=formatted_intent_prompt)
        
        # 处理 LLM 调用失败的情况
        if not result:
            logger.warning("LLM intent recognition failed, using default result")
            result = {
                "main_entity": "",
                "attributes": [],
                "metrics": [],
                "time_dimension": None,
                "relationships": [],
                "relevant_tables": [],
                "relevant_columns": [],
                "query_type": "simple"
            }
        
        # 确保结果包含所有必要字段
        result.setdefault("main_entity", "")
        result.setdefault("attributes", [])
        result.setdefault("metrics", [])
        result.setdefault("time_dimension", None)
        result.setdefault("relationships", [])
        result.setdefault("relevant_tables", [])
        result.setdefault("relevant_columns", [])
        result.setdefault("query_type", "simple")
        result.setdefault("scene_type", "数据展示")  # 默认为数据展示
        
        logger.info(f"Intent recognized: type={result['query_type']}, "
                   f"scene={result['scene_type']}, "
                   f"tables={result['relevant_tables']}, "
                   f"entity={result['main_entity']}")
        
        return result


# 模块级实例
intent_agent = IntentAgent()
