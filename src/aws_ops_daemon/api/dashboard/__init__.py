"""Dashboard REST API: aggregated lens views, exports, and labeled demo mode."""

from aws_ops_daemon.api.dashboard.routes import create_dashboard_router

__all__ = ["create_dashboard_router"]
