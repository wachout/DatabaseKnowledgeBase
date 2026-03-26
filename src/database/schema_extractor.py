"""数据库表结构抽取器，利用 SQLAlchemy inspect 抽取表结构"""

import logging
from typing import Optional

from sqlalchemy import inspect
from sqlalchemy.engine import Engine

from database.models import TableMeta, ColumnMeta

logger = logging.getLogger(__name__)


def extract_schema(engine: Engine) -> list[TableMeta]:
    """从数据库引擎抽取完整的表结构元数据
    
    Args:
        engine: SQLAlchemy Engine 实例
    
    Returns:
        TableMeta 列表，包含所有表的元数据信息
    """
    inspector = inspect(engine)
    tables = []
    
    try:
        table_names = inspector.get_table_names()
    except Exception as e:
        logger.error(f"Failed to get table names: {e}")
        return []
    
    for table_name in table_names:
        try:
            table_meta = _extract_table_meta(inspector, table_name)
            if table_meta:
                tables.append(table_meta)
        except Exception as e:
            logger.warning(f"Failed to extract metadata for table '{table_name}': {e}")
            continue
    
    logger.info(f"Extracted schema: {len(tables)} tables")
    return tables


def _extract_table_meta(inspector, table_name: str) -> Optional[TableMeta]:
    """抽取单个表的元数据
    
    Args:
        inspector: SQLAlchemy Inspector 实例
        table_name: 表名
    
    Returns:
        TableMeta 实例，如果抽取失败则返回 None
    """
    # 获取表注释
    table_comment = _get_table_comment(inspector, table_name)
    
    # 获取主键列
    pk_columns = _get_primary_keys(inspector, table_name)
    
    # 获取外键映射
    fk_map = _get_foreign_keys(inspector, table_name)
    
    # 获取列信息
    columns = _get_columns(inspector, table_name, pk_columns, fk_map)
    
    return TableMeta(
        table_name=table_name,
        comment=table_comment,
        columns=columns
    )


def _get_table_comment(inspector, table_name: str) -> Optional[str]:
    """获取表注释"""
    try:
        comment_info = inspector.get_table_comment(table_name)
        return comment_info.get("text") if comment_info else None
    except Exception as e:
        logger.debug(f"Could not get comment for table '{table_name}': {e}")
        return None


def _get_primary_keys(inspector, table_name: str) -> set[str]:
    """获取主键列名集合"""
    try:
        pk_constraint = inspector.get_pk_constraint(table_name)
        return set(pk_constraint.get("constrained_columns", []))
    except Exception as e:
        logger.debug(f"Could not get primary keys for table '{table_name}': {e}")
        return set()


def _get_foreign_keys(inspector, table_name: str) -> dict[str, str]:
    """获取外键映射 {local_column: "referenced_table.referenced_column"}"""
    fk_map = {}
    try:
        for fk in inspector.get_foreign_keys(table_name):
            constrained_columns = fk.get("constrained_columns", [])
            referred_columns = fk.get("referred_columns", [])
            referred_table = fk.get("referred_table", "")
            
            for local_col, ref_col in zip(constrained_columns, referred_columns):
                fk_map[local_col] = f"{referred_table}.{ref_col}"
    except Exception as e:
        logger.debug(f"Could not get foreign keys for table '{table_name}': {e}")
    
    return fk_map


def _get_columns(
    inspector, 
    table_name: str, 
    pk_columns: set[str], 
    fk_map: dict[str, str]
) -> list[ColumnMeta]:
    """获取列元数据列表"""
    columns = []
    
    try:
        for col_info in inspector.get_columns(table_name):
            col = ColumnMeta(
                name=col_info["name"],
                type=str(col_info["type"]),
                comment=col_info.get("comment"),
                is_pk=col_info["name"] in pk_columns,
                fk_ref=fk_map.get(col_info["name"])
            )
            columns.append(col)
    except Exception as e:
        logger.error(f"Failed to get columns for table '{table_name}': {e}")
    
    return columns


def extract_table_schema(engine: Engine, table_name: str) -> Optional[TableMeta]:
    """抽取指定表的结构元数据
    
    Args:
        engine: SQLAlchemy Engine 实例
        table_name: 表名
    
    Returns:
        TableMeta 实例，如果表不存在或抽取失败则返回 None
    """
    inspector = inspect(engine)
    
    try:
        table_names = inspector.get_table_names()
        if table_name not in table_names:
            logger.warning(f"Table '{table_name}' not found in database")
            return None
        
        return _extract_table_meta(inspector, table_name)
    except Exception as e:
        logger.error(f"Failed to extract schema for table '{table_name}': {e}")
        return None
