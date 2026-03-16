import docker
import asyncio
from project_root.core.config import settings
import logging

logger = logging.getLogger(__name__)

class DockerService:
    _client = None

    @property
    def client(self):
        if self._client is None:
            self._client = docker.from_env()
        return self._client

    async def spawn_worker(self, session_id: str) -> dict:
        """
        Dynamically creates a container from the computer-use-demo base image.
        """
        container_name = f"computer-use-{session_id}"
        
        # Define environment variables for the container
        env_vars = {
            "WIDTH": settings.DISPLAY_WIDTH,
            "HEIGHT": settings.DISPLAY_HEIGHT,
            "DISPLAY_NUM": settings.DISPLAY_NUM,
        }

        try:
            # Run container in a thread to avoid blocking asyncio
            container = await asyncio.to_thread(
                self.client.containers.run,
                image=settings.DOCKER_IMAGE_NAME,
                name=container_name,
                detach=True,
                environment=env_vars,
                shm_size="2g",
                cap_add=["SYS_ADMIN"],
            )
            
            return {
                "container_id": container.id,
                "container_name": container_name,
                "status": "created"
            }
        except Exception as e:
            logger.error(f"Failed to spawn worker for session {session_id}: {e}")
            raise

    async def teardown_worker(self, container_id: str):
        """
        Cleans up resources.
        """
        try:
            container = await asyncio.to_thread(self.client.containers.get, container_id)
            await asyncio.to_thread(container.remove, force=True)
            logger.info(f"Successfully tore down container {container_id}")
        except docker.errors.NotFound:
            logger.warning(f"Container {container_id} not found during teardown.")
        except Exception as e:
            logger.error(f"Error during teardown of container {container_id}: {e}")

docker_service = DockerService()
