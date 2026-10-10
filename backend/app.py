import os

from flask import Flask, jsonify
from flask_cors import CORS

from config import Config
from extensions import db, jwt, migrate


def create_app(config_object=Config):
    """Create the Flask application and register its extensions and routes."""
    app = Flask(__name__)
    app.config.from_object(config_object)

    db.init_app(app)
    migrate.init_app(app, db)
    jwt.init_app(app)

    CORS(
        app,
        resources={
            r"/api/*": {"origins": app.config["CORS_ORIGINS"]},
        },
    )

    from models import Subject, Syllabus, Topic, Unit, User
    from routes.analysis import analysis_bp
    from routes.analytics import analytics_bp
    from routes.auth import auth_bp
    from routes.levels import levels_bp
    from routes.subjects import subjects_bp
    from routes.syllabi import syllabi_bp, syllabus_upload_bp
    from routes.topic_banks import topic_banks_bp

    app.register_blueprint(auth_bp, url_prefix="/api/auth")
    app.register_blueprint(subjects_bp, url_prefix="/api/subjects")
    app.register_blueprint(syllabi_bp, url_prefix="/api/syllabi")
    app.register_blueprint(syllabus_upload_bp, url_prefix="/api/subjects")
    app.register_blueprint(analysis_bp, url_prefix="/api")
    app.register_blueprint(analytics_bp, url_prefix="/api/analytics")
    app.register_blueprint(topic_banks_bp, url_prefix="/api/topic-banks")
    app.register_blueprint(levels_bp, url_prefix="/api")

    @app.get("/api/health")
    def health():
        return jsonify(
            {
                "success": True,
                "data": {
                    "status": "ok",
                    "database_configured": bool(
                        app.config["SQLALCHEMY_DATABASE_URI"]
                    ),
                },
                "message": "SkillQuest API is running. Apply database migrations before using account routes.",
            }
        ), 200

    @app.errorhandler(404)
    def not_found(_error):
        return jsonify(
            {
                "success": False,
                "data": None,
                "message": "The requested API route was not found.",
            }
        ), 404

    @app.errorhandler(413)
    def request_too_large(_error):
        return jsonify(
            {
                "success": False,
                "data": None,
                "message": "The upload exceeds the request size limit.",
            }
        ), 413

    @jwt.unauthorized_loader
    def missing_token(_reason):
        return jsonify(
            {
                "success": False,
                "data": None,
                "message": "Authentication is required.",
            }
        ), 401

    @jwt.invalid_token_loader
    def invalid_token(_reason):
        return jsonify(
            {
                "success": False,
                "data": None,
                "message": "The authentication token is invalid.",
            }
        ), 401

    @jwt.expired_token_loader
    def expired_token(_jwt_header, _jwt_payload):
        return jsonify(
            {
                "success": False,
                "data": None,
                "message": "Your session has expired. Please sign in again.",
            }
        ), 401

    @app.errorhandler(500)
    def internal_error(_error):
        return jsonify(
            {
                "success": False,
                "data": None,
                "message": "An unexpected server error occurred.",
            }
        ), 500

    return app


if __name__ == "__main__":
    app = create_app()
    app.run(
        host=os.getenv("FLASK_HOST", "127.0.0.1"),
        port=int(os.getenv("FLASK_PORT", "5000")),
        debug=os.getenv("FLASK_DEBUG", "false").lower() == "true",
    )
