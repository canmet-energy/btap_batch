import docker
from docker.errors import DockerException, BuildError
import os
import logging
from src.btap.docker_batch import DockerBatch
from src.btap.common_paths import common_paths
import time
import subprocess
from icecream import ic


class DockerImageManager:

    def get_build_env_name(self):
        return common_paths.get_build_env_name()

    def __init__(self,
                 build_env_name = None,
                 image_name=None,
                 compute_environement=None):
        self.build_env_name = build_env_name
        self.cli_run_command = "docker run --rm"
        self.cli_build_command = "docker build"
        self.image_name = image_name
        self.build_args = None

    def check_docker(self):
        # Making sure that used installed docker.
        if subprocess.run(["docker", "-v"], capture_output=True, shell=True).returncode != 0:

            logging.exception("Docker is not installed on this system")

        # Try to access the docker daemon. If we cannot.. ask user to turn it on and then exit.
        try:
            docker.from_env()
        except DockerException as err:
            logging.error(
                f"Could not access Docker Daemon. Either it is not running, or you do not have permissions to run docker. {err}")
            exit(1)

    # Common
    def _get_image_build_args(self):
        build_args = self.build_args
        build_args['BUILD_ENV_NAME'] = common_paths.get_build_env_name()
        return build_args

    def get_image(self):
        self.check_docker()
        try:
            image = docker.from_env().images.get(name=self.get_full_image_name())
        except docker.errors.ImageNotFound as err:
            image = None
        return image

    # Common
    def get_full_image_name(self):
        if self.build_env_name is None:
            return f"{self.get_build_env_name()}_{self.image_name}"
        else:
            return f"{self.get_build_env_name()}_{self.image_name}"


    # Common
    def get_image_build_cli(self):
        temp_string = ''
        for key, value in self._get_image_build_args().items():
            temp_string += f"--build-arg {key}={value} "
        docker_build_command = f"{self.cli_build_command} -t {self.get_full_image_name()} {temp_string} {common_paths.get_dockerfile_folder_path(image_name=self.image_name)}"
        return docker_build_command

    # Common
    def build_image(self, build_args=None):
        self.check_docker()
        self.build_args = build_args
        container_client = docker.from_env()
        start = time.time()
        try:
            image, json_log = container_client.images.build(
                # Path to docker file.
                path=common_paths.get_dockerfile_folder_path(image_name=self.image_name),
                # Image name
                tag=self.get_full_image_name(),
                # nocache flag to build use cache or build from scratch.
                nocache=True,
                # ENV variables used in Dockerfile.
                buildargs=self._get_image_build_args(),
                # remove temp containers.
                forcerm=True
            )
        except BuildError as e:
            print(f"Something went wrong with image build {self.get_full_image_name()}! The logs are: ")
            for line in e.build_log:
                if 'stream' in line:
                    print(line['stream'].strip())
                    logging.error(line['stream'].strip())
            print(f"The error description is: {e}")
            print(f"Building ENV used were {self._get_image_build_args()}")
            print(f"You can debug the build with the following docker command:")
            print(self.get_image_build_cli())
            print("Cannot continue. Exiting")
            exit(1)

        print(time.time() - start)
        return image

    # Common
    def get_threads(self):
        return os.cpu_count() - 2

    # Starts a long-lived container that jobs are exec'd into.
    def start_container(self, volumes=None):
        self.check_docker()
        return docker.from_env().containers.run(
            image=self.get_full_image_name(),
            command='sleep infinity',
            volumes=volumes,
            detach=True,
            # Removes the container once it is stopped.
            auto_remove=True
        )

    def exec_in_container(self,
                          container_id=None,
                          engine_command=None,
                          run_options=None):
        run_options['docker_command'] = f"docker exec {container_id} {engine_command}"
        logging.info(f"Running: {run_options['docker_command']}")
        # Exec detached and poll, so long simulations don't hold an HTTP connection open against the client timeout.
        api = docker.from_env().api
        exec_id = api.exec_create(container_id, engine_command)['Id']
        api.exec_start(exec_id, detach=True)
        while True:
            info = api.exec_inspect(exec_id)
            if not info['Running'] and info['ExitCode'] is not None:
                break
            time.sleep(5)
        if info['ExitCode'] != 0:
            raise RuntimeError(f"'{engine_command}' exited with code {info['ExitCode']}")

    def get_batch(self):
        return DockerBatch(image_manager=self)
