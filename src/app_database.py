"""Flask 应用工厂模式"""

import logging
from flask import Flask, jsonify


def create_app():
    app = Flask(__name__)

    # 日志配置
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
    )

    # 注册 Blueprint
    try:
        from api.database_api import database_bp
        from api.query_api import query_bp
        app.register_blueprint(database_bp, url_prefix="/api/database")
        app.register_blueprint(query_bp, url_prefix="/api/query")
    except ImportError:
        logging.getLogger(__name__).warning("API blueprints not yet available, skipping registration")

    # 统一异常处理
    @app.errorhandler(400)
    def bad_request(e):
        return jsonify({"error": "Bad Request", "message": str(e.description)}), 400

    @app.errorhandler(404)
    def not_found(e):
        return jsonify({"error": "Not Found", "message": str(e.description)}), 404

    @app.errorhandler(500)
    def internal_error(e):
        return jsonify({"error": "Internal Server Error", "message": str(e.description)}), 500

    @app.errorhandler(Exception)
    def handle_exception(e):
        logging.getLogger(__name__).exception("Unhandled exception")
        return jsonify({"error": "Internal Server Error", "message": str(e)}), 500

    return app


if __name__ == "__main__":
    from config import config
    app = create_app()
    app.run(host=config.HOST, port=config.PORT, debug=config.DEBUG)
