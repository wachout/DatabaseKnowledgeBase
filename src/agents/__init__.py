"""查询智能体模块

提供完整的智能问数管道，包括：
- MetadataAgent: 加载DB结构 & 元数据快速通道
- DecomposeAgent: 问题拆解与逻辑分析
- IntentAgent: 意图识别
- SQLAgent: SQL 生成闭环
- ResultAgent: 结果增强
- SemanticAgent: 语义分析与维度分类

使用方式:
    from agents import query_orchestrator
    result = query_orchestrator.run(db_id="my_db", query="查询销售总额")
"""

from agents.query_orchestrator import query_orchestrator
from agents.metadata_agent import metadata_agent
from agents.decompose_agent import decompose_agent
from agents.intent_agent import intent_agent
from agents.sql_agent import sql_agent
from agents.result_agent import result_agent
from agents.semantic_agent import semantic_agent

__all__ = [
    "query_orchestrator",
    "metadata_agent",
    "decompose_agent",
    "intent_agent",
    "sql_agent",
    "result_agent",
    "semantic_agent",
]
