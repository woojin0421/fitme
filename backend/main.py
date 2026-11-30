from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from config import CORS_ORIGINS, validate_persistence_config
from routers import auth, clothes, health, recommendations, results, sessions, try_on

validate_persistence_config()
app = FastAPI(title='FitMe')
app.add_middleware(CORSMiddleware, allow_origins=CORS_ORIGINS,
                   allow_methods=['GET', 'POST'], allow_headers=['*'])
app.include_router(health.router)
app.include_router(auth.router)
app.include_router(sessions.router)
app.include_router(try_on.router)
app.include_router(results.router)
app.include_router(clothes.router)
app.include_router(recommendations.router)
