import docker
import asyncio
import logging
from typing import Dict, Any

logger = logging.getLogger(__name__)

class DockerService:
    def __init__(self):
        # Initialize the Docker client
        # In a real async environment, we might use aio-docker, but the standard docker library
        # can be wrapped in asyncio.to_thread for non-blocking execution.
        try:
            self.client = docker.from_env()
        except Exception as e:
            logger.error(f"Failed to initialize Docker client: {e}")
            self.client = None

    async def spawn_worker(self, session_id: str) -> Dict[str, Any]:
        """
        Dynamically creates a new, isolated Docker container for the session.
        Uses asyncio.to_thread to prevent blocking the main event loop.
        """
        if not self.client:
            raise RuntimeError("Docker client not initialized")

        def _run_container():
            logger.info(f"Spawning Docker container for session {session_id}")
            # Map dynamic ports for VNC and API if needed, or rely on Docker network
            # We use publish_all_ports=True to let Docker assign random host ports
            container = self.client.containers.run(
                image="ghcr.io/anthropics/anthropic-quickstarts:computer-use-demo-latest",
                name=f"agent_worker_{session_id}",
                detach=True,
                publish_all_ports=True,
                environment={
                    "SESSION_ID": session_id,
                    "DISPLAY": ":1" # Xvfb display
                }
            )
            # Reload to get updated port mappings
            container.reload()
            ports = container.attrs['NetworkSettings']['Ports']
            return {
                "container_id": container.id,
                "name": container.name,
                "ports": ports
            }

        # Run the blocking docker SDK call in a separate thread
        container_info = await asyncio.to_thread(_run_container)
        logger.info(f"Worker spawned successfully for session {session_id}: {container_info['container_id']}")
        return container_info

    async def teardown_worker(self, container_id: str) -> None:
        """
        Stops and removes the dynamically spawned container.
        """
        if not self.client:
            return

        def _remove_container():
            try:
                container = self.client.containers.get(container_id)
                logger.info(f"Stopping and removing container {container_id}")
                container.stop(timeout=5)
                container.remove(force=True)
                logger.info(f"Successfully removed container {container_id}")
            except docker.errors.NotFound:
                logger.warning(f"Container {container_id} not found during teardown.")
            except Exception as e:
                logger.error(f"Error tearing down container {container_id}: {e}")

        await asyncio.to_thread(_remove_container)

docker_service = DockerService()
