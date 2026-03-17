import docker
import asyncio
import os
from pathlib import Path
from project_root.core.config import settings
import logging

logger = logging.getLogger(__name__)

class DockerService:
    _client = None

    def __init__(self):
        self.base_workspace = Path("workspaces")
        self.base_workspace.mkdir(exist_ok=True)

    @property
    def client(self):
        if self._client is None:
            self._client = docker.from_env()
        return self._client

    async def spawn_worker(self, session_id: str) -> dict:
        container_name = f"computer-use-{session_id}"
        
        # 1. Ensure the local folder exists (in the backend container)
        session_workspace = self.base_workspace / session_id
        await asyncio.to_thread(session_workspace.mkdir, parents=True, exist_ok=True)
        
        # 2. Determine the path to mount from the Docker Engine's perspective
        # If we are in Docker-out-of-Docker, we must mount the HOST path, not the container path.
        logger.info(f"DEBUG: settings.HOST_WORKSPACE_PATH = {settings.HOST_WORKSPACE_PATH}")
        if settings.HOST_WORKSPACE_PATH:
            mount_source = f"{settings.HOST_WORKSPACE_PATH}/{session_id}"
        else:
            mount_source = str(session_workspace.absolute())
        
        logger.info(f"DEBUG: Spawning container {container_name} with mount_source: {mount_source}")

        env_vars = {
            "WIDTH": settings.DISPLAY_WIDTH,
            "HEIGHT": settings.DISPLAY_HEIGHT,
            "DISPLAY_NUM": settings.DISPLAY_NUM,
        }

        try:
            container = await asyncio.to_thread(
                self.client.containers.run,
                image=settings.DOCKER_IMAGE_NAME,
                name=container_name,
                detach=True,
                environment=env_vars,
                shm_size="2g",
                cap_add=["SYS_ADMIN"],
                # Bind port 6080 (noVNC) to a random available host port.
                # Port 0 tells Docker to auto-assign a free host port.
                ports={"6080/tcp": None},
                volumes={
                    mount_source: {
                        "bind": "/home/computeruse/workspace",
                        "mode": "rw"
                    }
                }
            )

            # Reload to get the auto-assigned host port Docker picked
            await asyncio.to_thread(container.reload)
            host_port = int(
                container.ports["6080/tcp"][0]["HostPort"]
            )

            return {
                "container_id": container.id,
                "container_name": container_name,
                "workspace_path": mount_source,
                "vnc_port": host_port,
                "status": "created"
            }
        except Exception as e:
            logger.error(f"Failed to spawn worker for session {session_id}: {e}")
            raise

    async def get_container_ip(self, container_id: str) -> str:
        """Return the container's IP on the default bridge network."""
        container = await asyncio.to_thread(self.client.containers.get, container_id)
        await asyncio.to_thread(container.reload)
        networks = container.attrs["NetworkSettings"]["Networks"]
        # Pick the first available network IP
        for net in networks.values():
            ip = net.get("IPAddress")
            if ip:
                return ip
        raise RuntimeError(f"No IP found for container {container_id}")

    async def teardown_worker(self, container_id: str):
        try:
            container = await asyncio.to_thread(self.client.containers.get, container_id)
            await asyncio.to_thread(container.remove, force=True)
            logger.info(f"Successfully tore down container {container_id}")
        except docker.errors.NotFound:
            pass
        except Exception as e:
            logger.error(f"Error during teardown of container {container_id}: {e}")

docker_service = DockerService()
