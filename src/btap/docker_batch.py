import os
import threading
from src.btap.docker_job import DockerBTAPJob, CONTAINER_OUTPUT_PATH
from src.btap.common_paths import common_paths
from icecream import ic

# Class to manage local Docker batch run. All jobs run in parallel inside one shared container.
class DockerBatch():
    def __init__(self, image_manager=None):
        self.image_manager = image_manager
        self._container = None
        self._container_lock = threading.Lock()

    def setup(self):
        # Ensure image has been created
        # Set up compute, queue and job descriptions if required.
        print("Nothing to set up for local docker batch")

    # Lazily starts the shared container on first use.
    def get_container(self):
        with self._container_lock:
            if self._container is None:
                runs_folder = common_paths.algorithm_run_folder()
                os.makedirs(runs_folder, exist_ok=True)
                self._container = self.image_manager.start_container(
                    volumes={runs_folder: {'bind': CONTAINER_OUTPUT_PATH, 'mode': 'rw'}})
            return self._container

    def teardown(self):
        with self._container_lock:
            if self._container is not None:
                self._container.kill()
                self._container = None

    def create_job(self,
                   job_id=None
                   ):
        return DockerBTAPJob(batch=self,
                             job_id=job_id,
                             )

