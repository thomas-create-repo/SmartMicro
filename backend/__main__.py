import uvicorn

from backend.smartmicro.infra.config import settings

if __name__ == "__main__":
    uvicorn.run(
        "backend.gateway.main:create_app",
        factory=True,
        host="127.0.0.1",
        port=settings.openmaic_port,
        access_log=False,
    )
