"""业务路由汇总：下一站领办等专用路由先于通用资源路由注册，
避免 /api/dispatch/nearby 被 /api/{module}/{entry_id} 抢先匹配。"""
from __future__ import annotations

from app.routers import next_station, resource

ROUTERS = [next_station, resource]
