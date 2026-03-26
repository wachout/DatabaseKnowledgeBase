"""智能查询 API"""

from flask import Blueprint, request, jsonify
import logging

logger = logging.getLogger(__name__)

query_bp = Blueprint("query", __name__)


@query_bp.route("/", methods=["POST"])
def smart_query():
    """智能问数查询
    
    请求体:
    {
        "id": "unique_db_id",
        "query": "用户的自然语言问题"
    }
    
    响应:
    {
        "sql": "SELECT ...",
        "sql_type": "SELECT",
        "execution_result": {"columns": [...], "rows": [...]},
        "satisfaction_score": 0.95,
        "columns_with_description": [...],
        "columns_with_table_prefix": [...],
        "logical_calculations": [...],
        "tables_used": [...]
    }
    """
    data = request.get_json()
    if not data:
        return jsonify({"error": "请求体不能为空"}), 400
    
    db_id = data.get("id")
    query = data.get("query")
    
    if not db_id:
        return jsonify({"error": "缺少必填参数: id"}), 400
    if not query:
        return jsonify({"error": "缺少必填参数: query"}), 400
    
    try:
        from agents.query_orchestrator import query_orchestrator
        
        result = query_orchestrator.run(db_id=db_id, query=query)
        return jsonify(result)
    
    except Exception as e:
        logger.exception(f"Query failed: {e}")
        return jsonify({"error": str(e), "success": False}), 500
