"""多数据库连接池管理器，基于 SQLAlchemy"""

import logging
import re
import sqlite3
from typing import Optional, Any
from urllib.parse import quote_plus

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from config import config

# 可选的原生数据库驱动导入
try:
    import pymysql
    MYSQL_AVAILABLE = True
except ImportError:
    MYSQL_AVAILABLE = False

try:
    import psycopg2
    POSTGRESQL_AVAILABLE = True
except ImportError:
    POSTGRESQL_AVAILABLE = False

logger = logging.getLogger(__name__)

# SQL 标识符验证正则表达式
_VALID_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _safe_identifier(name: str) -> str:
    """验证并返回安全的SQL标识符"""
    if not _VALID_IDENTIFIER.match(name):
        raise ValueError(f"不安全的SQL标识符: {name!r}")
    return name


class DatabaseConnector:
    """数据库连接管理器，支持多数据库连接池"""
    
    SUPPORTED_DB_TYPES = {"sqlite", "mysql", "postgresql"}
    
    def __init__(self):
        self._engines: dict[str, Engine] = {}
    
    def _build_url(self, db_type: str, connection_config: dict) -> str:
        """根据数据库类型构建连接 URL
        
        Args:
            db_type: 数据库类型 (sqlite/mysql/postgresql)
            connection_config: 连接配置字典
                - sqlite: {"database": "path/to/db.sqlite"}
                - mysql/postgresql: {"host", "port", "database", "username", "password"}
        
        Returns:
            SQLAlchemy 连接 URL
            
        Raises:
            ValueError: 不支持的数据库类型或缺少必要配置
        """
        db_type = db_type.lower()
        
        if db_type not in self.SUPPORTED_DB_TYPES:
            raise ValueError(f"Unsupported database type: {db_type}. "
                           f"Supported types: {self.SUPPORTED_DB_TYPES}")
        
        if db_type == "sqlite":
            database = connection_config.get("database")
            if not database:
                raise ValueError("SQLite requires 'database' (file path) in connection_config")
            return f"sqlite:///{database}"
        
        # mysql 和 postgresql 需要完整的连接信息
        required_keys = ["host", "port", "database", "username", "password"]
        missing_keys = [k for k in required_keys if k not in connection_config]
        if missing_keys:
            raise ValueError(f"Missing required connection config keys: {missing_keys}")
        
        host = connection_config["host"]
        port = connection_config["port"]
        database = connection_config["database"]
        username = quote_plus(str(connection_config["username"]))
        password = quote_plus(str(connection_config["password"]))
        
        if db_type == "mysql":
            return f"mysql+pymysql://{username}:{password}@{host}:{port}/{database}?charset=utf8mb4"
        else:  # postgresql
            return f"postgresql+psycopg2://{username}:{password}@{host}:{port}/{database}"
    
    def register(self, id: str, db_type: str, connection_config: dict) -> Engine:
        """注册数据库连接
        
        Args:
            id: 连接唯一标识
            db_type: 数据库类型 (sqlite/mysql/postgresql)
            connection_config: 连接配置字典
        
        Returns:
            SQLAlchemy Engine 实例
            
        Raises:
            ValueError: 配置无效
            SQLAlchemyError: 连接失败
        """
        if id in self._engines:
            logger.warning(f"Engine '{id}' already exists, replacing with new engine")
            self.remove(id)
        
        url = self._build_url(db_type, connection_config)
        
        try:
            # 创建 engine，配置连接池参数
            engine = create_engine(
                url,
                pool_pre_ping=True,  # 自动检测连接有效性
                pool_recycle=3600,   # 连接池回收时间（秒）
                echo=False           # 不打印 SQL 日志
            )
            
            # 测试连接
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            
            self._engines[id] = engine
            logger.info(f"Registered database connection: id={id}, type={db_type}")
            return engine
            
        except SQLAlchemyError as e:
            logger.error(f"Failed to register database connection '{id}': {e}")
            raise
    
    def get_engine(self, id: str) -> Engine:
        """获取已注册的 engine
        
        Args:
            id: 连接唯一标识
        
        Returns:
            SQLAlchemy Engine 实例
            
        Raises:
            KeyError: 连接不存在
        """
        if id not in self._engines:
            raise KeyError(f"Database connection '{id}' not found. "
                          f"Available connections: {list(self._engines.keys())}")
        return self._engines[id]
    
    def execute_sql(self, id: str, sql: str, params: Optional[dict] = None) -> dict:
        """执行 SQL 查询
        
        Args:
            id: 连接唯一标识
            sql: SQL 语句
            params: SQL 参数字典（可选）
        
        Returns:
            {"columns": [...], "rows": [...]}
            
        Raises:
            KeyError: 连接不存在
            ValueError: 非 SELECT 语句
            SQLAlchemyError: SQL 执行失败
            TimeoutError: 执行超时
        """
        # 只读校验：仅允许 SELECT 语句
        sql_stripped = sql.strip().lower()
        if not sql_stripped.startswith("select"):
            raise ValueError("execute_sql 仅允许执行 SELECT 语句")
        
        engine = self.get_engine(id)
        
        try:
            with engine.connect() as conn:
                # 设置执行超时（针对支持的数据库）
                timeout = config.SQL_EXECUTE_TIMEOUT
                max_rows = config.SQL_MAX_ROWS
                
                # 尝试设置会话级超时（不同数据库语法不同）
                dialect_name = engine.dialect.name
                try:
                    if dialect_name == "mysql":
                        conn.execute(text(f"SET SESSION MAX_EXECUTION_TIME={timeout * 1000}"))
                    elif dialect_name == "postgresql":
                        conn.execute(text(f"SET statement_timeout = '{timeout}s'"))
                    # SQLite 不支持会话级超时设置
                except Exception as e:
                    logger.debug(f"Could not set timeout for {dialect_name}: {e}")
                
                # 执行 SQL
                if params:
                    result = conn.execute(text(sql), params)
                else:
                    result = conn.execute(text(sql))
                
                # 处理结果
                if result.returns_rows:
                    columns = list(result.keys())
                    rows = []
                    for i, row in enumerate(result):
                        if i >= max_rows:
                            logger.warning(f"Result truncated at {max_rows} rows (SQL_MAX_ROWS limit)")
                            break
                        # 将 Row 对象转换为可序列化的 list
                        rows.append(list(row))
                    
                    logger.info(f"SQL executed successfully: {len(rows)} rows returned")
                    return {"columns": columns, "rows": rows}
                else:
                    # 非查询语句（INSERT/UPDATE/DELETE）
                    conn.commit()
                    affected = result.rowcount
                    logger.info(f"SQL executed successfully: {affected} rows affected")
                    return {"columns": [], "rows": [], "affected_rows": affected}
                    
        except SQLAlchemyError as e:
            logger.error(f"SQL execution failed: {e}")
            raise
    
    def remove(self, id: str) -> None:
        """移除并释放数据库连接
        
        Args:
            id: 连接唯一标识
        """
        if id in self._engines:
            try:
                self._engines[id].dispose()
                logger.info(f"Database connection '{id}' disposed")
            except Exception as e:
                logger.warning(f"Error disposing engine '{id}': {e}")
            finally:
                del self._engines[id]
        else:
            logger.warning(f"Database connection '{id}' not found, nothing to remove")
    
    def list_connections(self) -> list[str]:
        """列出所有已注册的连接 ID"""
        return list(self._engines.keys())
    
    def close_all(self) -> None:
        """关闭所有数据库连接"""
        for id in list(self._engines.keys()):
            self.remove(id)
        logger.info("All database connections closed")

    def get_table_stats(self, id: str, table_name: str) -> dict:
        """获取表的统计信息（行数、大小等）
        
        Args:
            id: 连接唯一标识
            table_name: 表名
            
        Returns:
            {
                "row_count": 行数,
                "size_bytes": 表大小（字节）,
                "size_human": 人类可读的大小,
                "last_updated": 最后更新时间（如果可获取）
            }
        """
        engine = self.get_engine(id)
        dialect_name = engine.dialect.name
        stats = {"row_count": 0, "size_bytes": 0, "size_human": "0 B", "last_updated": None}
        
        try:
            safe_table = _safe_identifier(table_name)
            with engine.connect() as conn:
                # 获取行数
                result = conn.execute(text(f"SELECT COUNT(*) FROM \"{safe_table}\""))
                stats["row_count"] = result.scalar()
                
                # 根据数据库类型获取表大小
                if dialect_name == "mysql":
                    result = conn.execute(text("""
                        SELECT data_length + index_length 
                        FROM information_schema.tables 
                        WHERE table_schema = DATABASE() AND table_name = :table_name
                    """), {"table_name": table_name})
                    row = result.fetchone()
                    if row:
                        stats["size_bytes"] = row[0] or 0
                        
                elif dialect_name == "postgresql":
                    result = conn.execute(text("""
                        SELECT pg_total_relation_size(:table_name)
                    """), {"table_name": table_name})
                    row = result.fetchone()
                    if row:
                        stats["size_bytes"] = row[0] or 0
                        
                elif dialect_name == "sqlite":
                    # SQLite 没有直接的表大小统计，可以通过页数估算
                    result = conn.execute(text("PRAGMA page_count"))
                    page_count = result.scalar()
                    result = conn.execute(text("PRAGMA page_size"))
                    page_size = result.scalar()
                    # 估算整个数据库大小
                    stats["size_bytes"] = page_count * page_size
                
                # 转换为人类可读格式
                stats["size_human"] = self._format_bytes(stats["size_bytes"])
                
        except Exception as e:
            logger.warning(f"Failed to get stats for table '{table_name}': {e}")
        
        return stats
    
    def get_table_sample_data(self, id: str, table_name: str, limit: int = 5) -> dict:
        """获取表的采样数据
        
        Args:
            id: 连接唯一标识
            table_name: 表名
            limit: 采样行数，默认5行
            
        Returns:
            {"columns": [...], "rows": [...]}
        """
        engine = self.get_engine(id)
        
        try:
            safe_table = _safe_identifier(table_name)
            with engine.connect() as conn:
                # 使用不同的采样策略
                dialect_name = engine.dialect.name
                
                if dialect_name == "postgresql":
                    # PostgreSQL 使用 TABLESAMPLE 进行随机采样
                    sql = f'SELECT * FROM "{safe_table}" TABLESAMPLE SYSTEM (10) LIMIT {limit}'
                elif dialect_name == "mysql":
                    # MySQL 使用 ORDER BY RAND() 随机采样
                    sql = f"SELECT * FROM `{safe_table}` ORDER BY RAND() LIMIT {limit}"
                else:
                    # SQLite 直接取前 N 行
                    sql = f'SELECT * FROM "{safe_table}" LIMIT {limit}'
                
                result = conn.execute(text(sql))
                columns = list(result.keys())
                rows = [list(row) for row in result.fetchall()]
                
                return {"columns": columns, "rows": rows}
                
        except Exception as e:
            logger.error(f"Failed to get sample data for table '{table_name}': {e}")
            # 如果随机采样失败，回退到简单 LIMIT
            try:
                safe_table = _safe_identifier(table_name)
                with engine.connect() as conn:
                    result = conn.execute(text(f'SELECT * FROM "{safe_table}" LIMIT {limit}'))
                    columns = list(result.keys())
                    rows = [list(row) for row in result.fetchall()]
                    return {"columns": columns, "rows": rows}
            except Exception as e2:
                logger.error(f"Fallback also failed for table '{table_name}': {e2}")
                return {"columns": [], "rows": [], "error": str(e)}
    
    def get_column_stats(self, id: str, table_name: str, column_name: str) -> dict:
        """获取列的统计信息
        
        Args:
            id: 连接唯一标识
            table_name: 表名
            column_name: 列名
            
        Returns:
            {
                "distinct_count": 不同值数量,
                "null_count": NULL值数量,
                "min_value": 最小值,
                "max_value": 最大值,
                "sample_values": [采样值列表]
            }
        """
        engine = self.get_engine(id)
        dialect_name = engine.dialect.name
        stats = {
            "distinct_count": 0,
            "null_count": 0,
            "min_value": None,
            "max_value": None,
            "sample_values": []
        }
        
        try:
            safe_table = _safe_identifier(table_name)
            safe_column = _safe_identifier(column_name)
            with engine.connect() as conn:
                # 引用处理
                if dialect_name == "mysql":
                    col_quoted = f"`{safe_column}`"
                    table_quoted = f"`{safe_table}`"
                else:
                    col_quoted = f'"{safe_column}"'
                    table_quoted = f'"{safe_table}"'
                
                # 获取不同值数量
                result = conn.execute(text(f"""
                    SELECT COUNT(DISTINCT {col_quoted}) 
                    FROM {table_quoted}
                """))
                stats["distinct_count"] = result.scalar()
                
                # 获取NULL值数量
                result = conn.execute(text(f"""
                    SELECT COUNT(*) 
                    FROM {table_quoted} 
                    WHERE {col_quoted} IS NULL
                """))
                stats["null_count"] = result.scalar()
                
                # 获取最小/最大值
                result = conn.execute(text(f"""
                    SELECT MIN({col_quoted}), MAX({col_quoted}) 
                    FROM {table_quoted}
                """))
                row = result.fetchone()
                if row:
                    stats["min_value"] = row[0]
                    stats["max_value"] = row[1]
                
                # 获取采样值（最常见的值）
                result = conn.execute(text(f"""
                    SELECT {col_quoted}, COUNT(*) as cnt 
                    FROM {table_quoted} 
                    WHERE {col_quoted} IS NOT NULL 
                    GROUP BY {col_quoted} 
                    ORDER BY cnt DESC 
                    LIMIT 5
                """))
                stats["sample_values"] = [row[0] for row in result.fetchall()]
                
        except Exception as e:
            logger.warning(f"Failed to get column stats for '{table_name}.{column_name}': {e}")
        
        return stats
    
    def _format_bytes(self, size_bytes: int) -> str:
        """将字节数转换为人类可读格式"""
        if size_bytes == 0:
            return "0 B"
        size_names = ["B", "KB", "MB", "GB", "TB"]
        import math
        i = int(math.floor(math.log(size_bytes, 1024)))
        p = math.pow(1024, i)
        s = round(size_bytes / p, 2)
        return f"{s} {size_names[i]}"
    
    def _parse_column_name(self, col_name: str) -> str:
        """将 snake_case 的列名转成可读文本
        
        Args:
            col_name: 列名，如 "user_name"、"order_id"
        
        Returns:
            可读文本，如 "user name"、"order id"
        
        Examples:
            >>> self._parse_column_name("user_name")
            "user name"
            >>> self._parse_column_name("order_id")
            "order id"
        """
        return col_name.replace("_", " ")
    
    def _is_numeric_type(self, col_type: str) -> bool:
        """判断列类型是否为数值类型
        
        Args:
            col_type: 列类型字符串
        
        Returns:
            True 表示是数值类型，False 表示不是
        
        支持的类型：
            int, integer, bigint, smallint, tinyint, float, double, 
            decimal, numeric, real, number, money, smallmoney
        """
        numeric_types = {
            "int", "integer", "bigint", "smallint", "tinyint",
            "float", "double", "decimal", "numeric", "real",
            "number", "money", "smallmoney"
        }
        col_type_lower = col_type.lower().strip()
        # 提取基础类型（去掉括号内的精度等信息，如 decimal(10,2) -> decimal）
        base_type = col_type_lower.split("(")[0].strip()
        return base_type in numeric_types
    
    def _is_text_type(self, col_type: str) -> bool:
        """判断列类型是否为文本类型
        
        Args:
            col_type: 列类型字符串
        
        Returns:
            True 表示是文本类型，False 表示不是
        
        支持的类型：
            varchar, char, text, string, nvarchar, nchar, ntext, clob, blob
        """
        text_types = {
            "varchar", "char", "text", "string",
            "nvarchar", "nchar", "ntext", "clob", "blob"
        }
        col_type_lower = col_type.lower().strip()
        # 提取基础类型（去掉括号内的长度等信息，如 varchar(255) -> varchar）
        base_type = col_type_lower.split("(")[0].strip()
        return base_type in text_types
    
    def _is_date_type(self, col_type: str) -> bool:
        """判断列类型是否为日期/时间类型
        
        Args:
            col_type: 列类型字符串
        
        Returns:
            True 表示是日期/时间类型，False 表示不是
        
        支持的类型：
            date, datetime, timestamp, time, year, interval
        """
        date_types = {
            "date", "datetime", "timestamp", "time", "year", "interval"
        }
        col_type_lower = col_type.lower().strip()
        # 提取基础类型（去掉括号内的精度等信息，如 timestamp(6) -> timestamp）
        base_type = col_type_lower.split("(")[0].strip()
        return base_type in date_types
    
    def is_test_table(self, table_name: str) -> bool:
        """判断一张表是否为测试表
        
        Args:
            table_name: 表名
        
        Returns:
            True 表示是测试表，False 表示不是
        
        判断规则：
            - 表名以 test_、tmp_、temp_、bak_、backup_ 开头
            - 表名以 _bak、_test、_tmp、_temp、_copy、_backup 结尾
            - 表名包含 _test_、_tmp_、_temp_、_bak_ 等中间标记
            - 表名完全等于 test、tmp、temp 等
        """
        table_lower = table_name.lower().strip()
        
        # 表名完全等于测试标识
        exact_matches = {"test", "tmp", "temp", "bak", "backup"}
        if table_lower in exact_matches:
            return True
        
        # 前缀匹配
        prefixes = ("test_", "tmp_", "temp_", "bak_", "backup_")
        if table_lower.startswith(prefixes):
            return True
        
        # 后缀匹配
        suffixes = ("_bak", "_test", "_tmp", "_temp", "_copy", "_backup")
        if table_lower.endswith(suffixes):
            return True
        
        # 中间标记匹配
        middle_markers = ("_test_", "_tmp_", "_temp_", "_bak_")
        for marker in middle_markers:
            if marker in table_lower:
                return True
        
        return False
    
    def get_column_category(self, col_name: str, col_type: str) -> str:
        """综合列名和列类型，返回列的类别分类
        
        Args:
            col_name: 列名
            col_type: 列类型
        
        Returns:
            列的类别，可能的值：
            - "identifier": 标识符列（以 _id 结尾或等于 id）
            - "numeric": 数值类型列
            - "text": 文本类型列
            - "datetime": 日期/时间类型列
            - "other": 其他类型列
        
        分类逻辑（按优先级）：
            1. 如果列名以 _id 结尾或等于 id，返回 "identifier"
            2. 如果是数值类型，返回 "numeric"
            3. 如果是文本类型，返回 "text"
            4. 如果是日期类型，返回 "datetime"
            5. 其他返回 "other"
        """
        col_name_lower = col_name.lower().strip()
        
        # 1. 判断是否为标识符列
        if col_name_lower == "id" or col_name_lower.endswith("_id"):
            return "identifier"
        
        # 2. 判断是否为数值类型
        if self._is_numeric_type(col_type):
            return "numeric"
        
        # 3. 判断是否为文本类型
        if self._is_text_type(col_type):
            return "text"
        
        # 4. 判断是否为日期类型
        if self._is_date_type(col_type):
            return "datetime"
        
        # 5. 其他类型
        return "other"
    
    # ======================== 原生驱动方法 ========================
    
    def connect_database(self, ip: str, port: int, sql_type: str, sql_name: str, 
                         sql_user_name: str = None, sql_user_password: str = None) -> Any:
        """使用原生驱动直接连接数据库
        
        Args:
            ip: 数据库主机地址（SQLite时忽略）
            port: 数据库端口（SQLite时忽略）
            sql_type: 数据库类型 (mysql/postgresql/sqlite)
            sql_name: 数据库名（SQLite时为文件路径）
            sql_user_name: 用户名（SQLite时可选）
            sql_user_password: 密码（SQLite时可选）
        
        Returns:
            原生数据库连接对象
            
        Raises:
            ValueError: 不支持的数据库类型或驱动未安装
            Exception: 连接失败
        """
        sql_type = sql_type.lower()
        
        if sql_type == 'mysql':
            if not MYSQL_AVAILABLE:
                raise ValueError("MySQL driver (pymysql) is not installed. Run: pip install pymysql")
            try:
                conn = pymysql.connect(
                    host=ip,
                    port=int(port),
                    user=sql_user_name,
                    password=sql_user_password,
                    database=sql_name,
                    charset='utf8mb4'
                )
                logger.info(f"Connected to MySQL database: {sql_name}@{ip}:{port}")
                return conn
            except Exception as e:
                logger.error(f"Failed to connect to MySQL: {e}")
                raise
                
        elif sql_type == 'postgresql':
            if not POSTGRESQL_AVAILABLE:
                raise ValueError("PostgreSQL driver (psycopg2) is not installed. Run: pip install psycopg2-binary")
            try:
                conn = psycopg2.connect(
                    host=ip,
                    port=int(port),
                    user=sql_user_name,
                    password=sql_user_password,
                    database=sql_name
                )
                logger.info(f"Connected to PostgreSQL database: {sql_name}@{ip}:{port}")
                return conn
            except Exception as e:
                logger.error(f"Failed to connect to PostgreSQL: {e}")
                raise
                
        elif sql_type == 'sqlite':
            try:
                conn = sqlite3.connect(sql_name)
                logger.info(f"Connected to SQLite database: {sql_name}")
                return conn
            except Exception as e:
                logger.error(f"Failed to connect to SQLite: {e}")
                raise
        else:
            raise ValueError(f"Unsupported database type: {sql_type}. Supported: mysql, postgresql, sqlite")
    
    def get_tables(self, conn: Any, db_type: str) -> list[str]:
        """获取数据库中所有表名
        
        Args:
            conn: 数据库连接对象
            db_type: 数据库类型 (mysql/postgresql/sqlite)
        
        Returns:
            表名列表
        """
        db_type = db_type.lower()
        tables = []
        
        cursor = conn.cursor()
        try:
            if db_type == 'mysql':
                cursor.execute("SHOW TABLES")
                tables = [row[0] for row in cursor.fetchall()]
                
            elif db_type == 'postgresql':
                cursor.execute("""
                    SELECT table_name 
                    FROM information_schema.tables 
                    WHERE table_schema = 'public'
                """)
                tables = [row[0] for row in cursor.fetchall()]
                
            elif db_type == 'sqlite':
                cursor.execute("""
                    SELECT name FROM sqlite_master 
                    WHERE type='table' AND name NOT LIKE 'sqlite_%'
                """)
                tables = [row[0] for row in cursor.fetchall()]
            else:
                logger.warning(f"Unknown database type: {db_type}")
                
            logger.debug(f"Found {len(tables)} tables in {db_type} database")
            return tables
            
        except Exception as e:
            logger.error(f"Failed to get tables: {e}")
            raise
        finally:
            cursor.close()
    
    def get_table_description(self, conn: Any, db_type: str, table_name: str) -> str:
        """获取表的描述/注释
        
        Args:
            conn: 数据库连接对象
            db_type: 数据库类型 (mysql/postgresql/sqlite)
            table_name: 表名
        
        Returns:
            表描述字符串，无描述则返回空字符串
        """
        db_type = db_type.lower()
        description = ""
        
        cursor = conn.cursor()
        try:
            if db_type == 'mysql':
                cursor.execute("""
                    SELECT TABLE_COMMENT 
                    FROM information_schema.TABLES 
                    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s
                """, (table_name,))
                row = cursor.fetchone()
                if row and row[0]:
                    description = row[0]
                    
            elif db_type == 'postgresql':
                cursor.execute("""
                    SELECT obj_description(c.oid)
                    FROM pg_catalog.pg_class c
                    LEFT JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
                    WHERE c.relname = %s AND n.nspname = 'public'
                """, (table_name,))
                row = cursor.fetchone()
                if row and row[0]:
                    description = row[0]
                    
            elif db_type == 'sqlite':
                # SQLite 原生不支持表注释
                description = ""
            
            return description
            
        except Exception as e:
            logger.warning(f"Failed to get description for table '{table_name}': {e}")
            return ""
        finally:
            cursor.close()
    
    def get_table_columns(self, conn: Any, db_type: str, table_name: str) -> dict:
        """获取表的列信息和表描述
        
        Args:
            conn: 数据库连接对象
            db_type: 数据库类型 (mysql/postgresql/sqlite)
            table_name: 表名
        
        Returns:
            {
                "columns": [{"name", "type", "nullable", "default", "comment", "key"}, ...],
                "table_description": str
            }
        """
        db_type = db_type.lower()
        columns = []
        
        cursor = conn.cursor()
        try:
            safe_table = _safe_identifier(table_name)
            
            if db_type == 'mysql':
                cursor.execute(f"SHOW FULL COLUMNS FROM `{safe_table}`")
                for row in cursor.fetchall():
                    columns.append({
                        "name": row[0],
                        "type": row[1],
                        "nullable": row[3] == "YES",
                        "key": row[4] or "",
                        "default": row[5],
                        "comment": row[8] if len(row) > 8 else ""
                    })
                    
            elif db_type == 'postgresql':
                cursor.execute("""
                    SELECT 
                        c.column_name,
                        c.data_type,
                        c.is_nullable,
                        c.column_default,
                        COALESCE(pgd.description, '') as comment
                    FROM information_schema.columns c
                    LEFT JOIN pg_catalog.pg_statio_all_tables st 
                        ON c.table_schema = st.schemaname AND c.table_name = st.relname
                    LEFT JOIN pg_catalog.pg_description pgd 
                        ON pgd.objoid = st.relid AND pgd.objsubid = c.ordinal_position
                    WHERE c.table_schema = 'public' AND c.table_name = %s
                    ORDER BY c.ordinal_position
                """, (table_name,))
                for row in cursor.fetchall():
                    columns.append({
                        "name": row[0],
                        "type": row[1],
                        "nullable": row[2] == "YES",
                        "default": row[3],
                        "comment": row[4],
                        "key": ""
                    })
                    
            elif db_type == 'sqlite':
                cursor.execute(f"PRAGMA table_info({safe_table})")
                for row in cursor.fetchall():
                    columns.append({
                        "name": row[1],
                        "type": row[2],
                        "nullable": row[3] == 0,  # notnull 为 0 表示可为空
                        "default": row[4],
                        "comment": "",  # SQLite 不支持列注释
                        "key": "PRI" if row[5] == 1 else ""  # pk 字段
                    })
            
            # 获取表描述
            table_description = self.get_table_description(conn, db_type, table_name)
            
            logger.debug(f"Found {len(columns)} columns in table '{table_name}'")
            return {
                "columns": columns,
                "table_description": table_description
            }
            
        except Exception as e:
            logger.error(f"Failed to get columns for table '{table_name}': {e}")
            raise
        finally:
            cursor.close()
    
    def get_table_foreign_keys(self, conn: Any, db_type: str, table_name: str) -> list[dict]:
        """获取表的外键信息
        
        Args:
            conn: 数据库连接对象
            db_type: 数据库类型 (mysql/postgresql/sqlite)
            table_name: 表名
        
        Returns:
            [{
                "column": str,
                "referenced_table": str,
                "referenced_column": str
            }, ...]
        """
        db_type = db_type.lower()
        foreign_keys = []
        
        cursor = conn.cursor()
        try:
            if db_type == 'mysql':
                cursor.execute("""
                    SELECT 
                        COLUMN_NAME,
                        REFERENCED_TABLE_NAME,
                        REFERENCED_COLUMN_NAME
                    FROM information_schema.KEY_COLUMN_USAGE
                    WHERE TABLE_SCHEMA = DATABASE() 
                        AND TABLE_NAME = %s 
                        AND REFERENCED_TABLE_NAME IS NOT NULL
                """, (table_name,))
                for row in cursor.fetchall():
                    foreign_keys.append({
                        "column": row[0],
                        "referenced_table": row[1],
                        "referenced_column": row[2]
                    })
                    
            elif db_type == 'postgresql':
                cursor.execute("""
                    SELECT
                        kcu.column_name,
                        ccu.table_name AS referenced_table,
                        ccu.column_name AS referenced_column
                    FROM information_schema.table_constraints tc
                    JOIN information_schema.key_column_usage kcu
                        ON tc.constraint_name = kcu.constraint_name
                        AND tc.table_schema = kcu.table_schema
                    JOIN information_schema.constraint_column_usage ccu
                        ON ccu.constraint_name = tc.constraint_name
                        AND ccu.table_schema = tc.table_schema
                    WHERE tc.constraint_type = 'FOREIGN KEY'
                        AND tc.table_schema = 'public'
                        AND tc.table_name = %s
                """, (table_name,))
                for row in cursor.fetchall():
                    foreign_keys.append({
                        "column": row[0],
                        "referenced_table": row[1],
                        "referenced_column": row[2]
                    })
                    
            elif db_type == 'sqlite':
                safe_table = _safe_identifier(table_name)
                cursor.execute(f"PRAGMA foreign_key_list({safe_table})")
                for row in cursor.fetchall():
                    foreign_keys.append({
                        "column": row[3],  # from column
                        "referenced_table": row[2],  # table
                        "referenced_column": row[4]  # to column
                    })
            
            logger.debug(f"Found {len(foreign_keys)} foreign keys in table '{table_name}'")
            return foreign_keys
            
        except Exception as e:
            logger.error(f"Failed to get foreign keys for table '{table_name}': {e}")
            raise
        finally:
            cursor.close()
    
    # ======================== 关系数据存储方法 ========================
    
    def _get_relation_db_path(self) -> str:
        """获取关系数据库文件路径"""
        data_dir = os.path.join(os.path.dirname(__file__), '..', 'data')
        os.makedirs(data_dir, exist_ok=True)
        return os.path.join(data_dir, 'relations.db')
    
    def _init_relation_db(self) -> None:
        """初始化关系数据存储的 SQLite 数据库"""
        db_path = self._get_relation_db_path()
        try:
            with sqlite3.connect(db_path) as conn:
                cursor = conn.cursor()
                try:
                    cursor.execute("""
                        CREATE TABLE IF NOT EXISTS relation_map (
                            id INTEGER PRIMARY KEY AUTOINCREMENT,
                            sql_id TEXT NOT NULL,
                            table_name TEXT NOT NULL,
                            column_name TEXT NOT NULL,
                            referenced_table TEXT NOT NULL,
                            referenced_column TEXT NOT NULL,
                            created_at TEXT NOT NULL,
                            UNIQUE(sql_id, table_name, column_name, referenced_table, referenced_column)
                        )
                    """)
                    conn.commit()
                finally:
                    cursor.close()
            logger.debug(f"Relation DB initialized at {db_path}")
        except sqlite3.Error as e:
            logger.error(f"Failed to initialize relation DB: {e}")
            raise
    
    def save_relation(self, sql_id: str, foreign_keys: dict[str, list[dict]]) -> None:
        """保存外键关系到本地 SQLite
        
        Args:
            sql_id: 数据库唯一标识
            foreign_keys: 外键关系字典 {table_name: [{column, referenced_table, referenced_column}, ...]}
        """
        self._init_relation_db()
        db_path = self._get_relation_db_path()
        
        try:
            with sqlite3.connect(db_path) as conn:
                cursor = conn.cursor()
                try:
                    # 删除该 sql_id 的旧关系
                    cursor.execute("DELETE FROM relation_map WHERE sql_id = ?", (sql_id,))
                    
                    # 插入新关系
                    from datetime import datetime
                    now = datetime.now().isoformat()
                    
                    for table_name, fks in foreign_keys.items():
                        for fk in fks:
                            cursor.execute("""
                                INSERT OR IGNORE INTO relation_map 
                                (sql_id, table_name, column_name, referenced_table, referenced_column, created_at)
                                VALUES (?, ?, ?, ?, ?, ?)
                            """, (sql_id, table_name, fk["column"], fk["referenced_table"], fk["referenced_column"], now))
                    
                    conn.commit()
                finally:
                    cursor.close()
            logger.info(f"Saved foreign key relations for sql_id '{sql_id}'")
            
        except sqlite3.Error as e:
            logger.error(f"Failed to save relations: {e}")
            raise
    
    def get_relation(self, sql_id: str) -> dict[str, list[dict]]:
        """从本地 SQLite 获取外键关系
        
        Args:
            sql_id: 数据库唯一标识
        
        Returns:
            外键关系字典 {table_name: [{column, referenced_table, referenced_column}, ...]}
        """
        self._init_relation_db()
        db_path = self._get_relation_db_path()
        all_foreign_keys_map = {}
        
        try:
            with sqlite3.connect(db_path) as conn:
                cursor = conn.cursor()
                try:
                    cursor.execute("""
                        SELECT table_name, column_name, referenced_table, referenced_column
                        FROM relation_map
                        WHERE sql_id = ?
                    """, (sql_id,))
                    
                    for row in cursor.fetchall():
                        table_name = row[0]
                        if table_name not in all_foreign_keys_map:
                            all_foreign_keys_map[table_name] = []
                        all_foreign_keys_map[table_name].append({
                            "column": row[1],
                            "referenced_table": row[2],
                            "referenced_column": row[3]
                        })
                finally:
                    cursor.close()
            
            logger.debug(f"Loaded {len(all_foreign_keys_map)} table relations for sql_id '{sql_id}'")
            return all_foreign_keys_map
            
        except sqlite3.Error as e:
            logger.error(f"Failed to get relations: {e}")
            return {}
    
    def delete_relation(self, sql_id: str) -> None:
        """删除指定 sql_id 的所有外键关系缓存
        
        Args:
            sql_id: 数据库唯一标识
        """
        db_path = self._get_relation_db_path()
        try:
            self._init_relation_db()
            with sqlite3.connect(db_path) as conn:
                cursor = conn.cursor()
                cursor.execute("DELETE FROM relation_map WHERE sql_id = ?", (sql_id,))
                conn.commit()
                deleted = cursor.rowcount
            logger.info(f"Deleted {deleted} foreign key relation(s) for sql_id '{sql_id}'")
        except sqlite3.Error as e:
            logger.error(f"Failed to delete relations for sql_id '{sql_id}': {e}")


# 模块级实例
db_connector = DatabaseConnector()
