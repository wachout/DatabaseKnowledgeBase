"""步骤1.5: 问题拆解与逻辑分析"""

import logging
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from knowledge.knowledge_base import knowledge_base
from llm.llm_client import llm_client
from llm.prompts import DECOMPOSE_SYSTEM_PROMPT
from utils.helpers import build_table_info_text

logger = logging.getLogger(__name__)


class DecomposeAgent:
    """问题拆解智能体：提取实体/指标/关键词，并做 LIKE 匹配缩小上下文"""
    
    def decompose(self, db_id: str, query: str, table_info_list: list[dict]) -> dict:
        """拆解用户问题，提取实体/指标/关键词，并做 LIKE 匹配缩小上下文
        
        Args:
            db_id: 数据库唯一标识
            query: 用户问题
            table_info_list: 表结构列表（来自 ES 召回或全量 schema）
            
        Returns:
            {
                "entities": [...],           # 核心业务实体
                "metrics": [...],            # 量化指标
                "time_dimensions": [...],    # 时间维度
                "keywords": [...],           # 其他关键词
                "analysis": "逻辑分析",       # 问题理解说明
                "filtered_tables": [...]     # LIKE 匹配后缩小的表列表
            }
        """
        # 1. LLM 提取关键词和分析问题
        table_text = build_table_info_text(table_info_list)
        messages = [{"role": "user", "content": f"数据库表结构:\n{table_text}\n\n用户问题: {query}"}]
        decomposition = llm_client.chat_json(messages=messages, system_prompt=DECOMPOSE_SYSTEM_PROMPT)
        
        # 处理 LLM 调用失败的情况
        if not decomposition:
            logger.warning("LLM decomposition failed, using default extraction")
            decomposition = {
                "entities": [],
                "metrics": [],
                "time_dimensions": [],
                "keywords": [query],
                "analysis": "无法解析问题，使用原始查询作为关键词"
            }
        
        logger.info(f"Decomposed query: entities={decomposition.get('entities', [])}, "
                   f"metrics={decomposition.get('metrics', [])}, "
                   f"keywords={decomposition.get('keywords', [])}")
        
        # 2. 用提取的关键词在 SQLite 元数据做 LIKE 匹配
        all_keywords = (
            decomposition.get("entities", []) + 
            decomposition.get("metrics", []) + 
            decomposition.get("keywords", [])
        )
        
        # 去重并过滤空值
        all_keywords = list(set(kw for kw in all_keywords if kw and isinstance(kw, str)))
        
        if all_keywords:
            matched = knowledge_base.search_metadata_like(db_id, all_keywords)
            if matched:
                decomposition["filtered_tables"] = matched
                logger.info(f"LIKE search narrowed down to {len(matched)} tables")
            else:
                # LIKE 匹配无结果，保留原始表列表
                decomposition["filtered_tables"] = table_info_list
                logger.info("LIKE search returned no results, keeping original tables")
        else:
            # 无关键词，保留原始表列表
            decomposition["filtered_tables"] = table_info_list
            logger.info("No keywords extracted, keeping original tables")
        
        return decomposition


# 模块级实例
decompose_agent = DecomposeAgent()
