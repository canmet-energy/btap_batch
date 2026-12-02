from src.btap.aws_credentials import aws_credentials
from src.btap.constants import MAX_AWS_VCPUS, MAX_SIMULATIONS_PER_ANALYSIS, SHARED_RESOURCE_NAMES
from src.btap.docker_image_manager import DockerImageManager
from src.btap.aws_s3 import S3
from src.btap.aws_iam_roles import IAMCodeBuildRole
from src.btap.aws_batch import AWSBatch
from src.btap.common_paths import common_paths
import json
import time
import logging

# Old builds' untagged images are expired so the shared repositories don't grow with every rebuild.
ECR_LIFECYCLE_POLICY = json.dumps({'rules': [{
    'rulePriority': 1,
    'description': 'Expire untagged images',
    'selection': {'tagStatus': 'untagged', 'countType': 'sinceImagePushed', 'countUnit': 'days', 'countNumber': 1},
    'action': {'type': 'expire'}}]})


# Images live in one ECR repository per image name, shared by all build environments and tagged by build_env_name.
class AWSImageManager(DockerImageManager):

    def __init__(self,
                 build_env_name=None,
                 image_name=None,
                 compute_environment=None
                 ):
        super().__init__(build_env_name=build_env_name, image_name=image_name)
        self.bucket = aws_credentials.account_id
        self.compute_environment = compute_environment

    def _image_tag(self):
        return self.get_build_env_name()

    def get_image_uri(self):
        return f"{aws_credentials.account_id}.dkr.ecr.{aws_credentials.region_name}.amazonaws.com/{self._image_repo_name()}:{self._image_tag()}"

    def get_threads(self):
        if MAX_AWS_VCPUS > MAX_SIMULATIONS_PER_ANALYSIS:
            return MAX_SIMULATIONS_PER_ANALYSIS
        else:
            return MAX_AWS_VCPUS

    def _image_repo_name(self):
        return self.image_name

    def _codebuild_project_name(self):
        return f"{self.image_name}_image_build"

    def _get_image_build_args(self):
        build_args = super()._get_image_build_args()
        build_args['IMAGE_REPO_NAME'] = self._image_repo_name()
        build_args['IMAGE_TAG'] = self._image_tag()
        return build_args

    def build_image(self, build_args=None):
        self.build_args = build_args
        self._create_image_repository(repository_name=self._image_repo_name())

        message = f"Building image."
        logging.info(message)
        print(message)
        # Codebuild image.
        codebuild = aws_credentials.codebuild_client

        # Upload files to S3 using custom s3 class to a user folder.
        s3 = S3()

        source_folder = common_paths.get_dockerfile_folder_path(image_name=self.image_name)

        s3.copy_folder_to_s3(self.bucket, source_folder, self.get_build_env_name() + '/' + self.image_name)
        s3_location = 's3://' + self.bucket + '/' + self.get_build_env_name() + '/' + self.image_name
        message = f"Copied build configuration files:\n\t from {source_folder}\n to \n\t {s3_location}"
        logging.info(message)
        print(message)

        # create project if it does not exist. This set the environment variables for the build. Note: if you change an
        # ENV to the build process.. you must DELETE the build project first!!!
        # create build project
        environment_vars = [
                               {
                                   "name": "AWS_DEFAULT_REGION",
                                   "value": aws_credentials.region_name
                               },
                               {
                                   "name": "AWS_ACCOUNT_ID",
                                   "value": aws_credentials.account_id
                               }
                           ] + [{"name": k, "value": v} for k, v in self._get_image_build_args().items()]

        codebuild_project_name = self._codebuild_project_name()
        # The project is shared; each build passes its own source location and variables as overrides.
        if not codebuild.batch_get_projects(names=[codebuild_project_name])['projects']:
            codebuild.create_project(
                name=codebuild_project_name,
                description=f'Builds the {self.image_name} image for any build environment.',
                source={
                    'type': 'S3',
                    'location': self.bucket + '/' + self.get_build_env_name() + '/' + self.image_name + '/'
                },
                artifacts={
                    'type': 'NO_ARTIFACTS',
                },
                environment={
                    'type': 'LINUX_CONTAINER',
                    'image': 'aws/codebuild/standard:4.0',
                    'computeType': 'BUILD_GENERAL1_2XLARGE',
                    'privilegedMode': True
                },
                serviceRole=IAMCodeBuildRole().arn(),
            )

        # Start building image.
        start = time.time()
        url = f"https://{aws_credentials.region_name}.console.aws.amazon.com/codesuite/codebuild"
        message = f'Building Image {self.get_image_uri()} on {url}, will take ~10m'
        print(message)
        logging.info(message)
        source_location = self.bucket + '/' + self.get_build_env_name() + '/' + self.image_name + '/'
        message = f'Code build image env overrides {environment_vars}'
        logging.info(message)

        message = f"Building from sources at {source_location}"
        logging.info(message)
        response = codebuild.start_build(projectName=codebuild_project_name,
                                         sourceTypeOverride='S3',
                                         sourceLocationOverride=source_location,
                                         environmentVariablesOverride=environment_vars
                                         )
        build_id = response['build']['id']
        # Check state of creating CE.
        while True:
            status = codebuild.batch_get_builds(ids=[build_id])['builds'][0]['buildStatus']
            # If CE is in valid state, inform user and break from loop.
            if status == 'SUCCEEDED':
                message = f'Image {self.image_name} Created on Amazon. \nImage built in {time.time() - start}.'
                logging.info(message)
                print(message)
                break
            # If CE is in invalid state... break
            elif status == 'FAILED' or status == 'FAULT' or status == 'TIMED_OUT' or status == 'STOPPED':
                message = f'Build Failed: See amazon web console Codebuild to determine error. buildID:{build_id}'
                print(message)
                logging.error(message)
                exit(1)
            # Check status every 5 secs.
            time.sleep(5)


    # Removes this build environment's image tag from the shared repository.
    def delete_image(self):
        ecr = aws_credentials.ecr_client
        try:
            ecr.batch_delete_image(repositoryName=self._image_repo_name(),
                                   imageIds=[{'imageTag': self._image_tag()}])
            message = f"Deleted image {self._image_repo_name()}:{self._image_tag()}"
            logging.info(message)
            print(message)
        except ecr.exceptions.RepositoryNotFoundException:
            print(f"Repository {self._image_repo_name()} does not exist. Not deleting image.")

    # Repository named after the build environment, used before repositories were shared.
    def delete_legacy_repository(self):
        self._delete_image_repository(repository_name=self.get_full_image_name())

    def delete_shared_resources(self):
        self._delete_image_repository(repository_name=self._image_repo_name())
        codebuild = aws_credentials.codebuild_client
        if codebuild.batch_get_projects(names=[self._codebuild_project_name()])['projects']:
            print(f"Deleting CodeBuild project {self._codebuild_project_name()}")
            codebuild.delete_project(name=self._codebuild_project_name())

    def _create_image_repository(self, repository_name=None):
        ecr = aws_credentials.ecr_client
        repositories = ecr.describe_repositories()['repositories']
        if next((item for item in repositories if item["repositoryName"] == repository_name), None) == None:
            message = f"Creating repository {repository_name}"
            logging.info(message)
            ecr.create_repository(repositoryName=repository_name)
            ecr.put_lifecycle_policy(repositoryName=repository_name, lifecyclePolicyText=ECR_LIFECYCLE_POLICY)
        else:
            message = f"Repository {repository_name} already exists. Using existing."
            logging.info(message)

    @staticmethod
    def list_repositories():
        ecr = aws_credentials.ecr_client

        repositories = []
        describe_repo_paginator = ecr.get_paginator('describe_repositories')
        for response_listrepopaginator in describe_repo_paginator.paginate():
            for repo in response_listrepopaginator['repositories']:
                    repositories.append(repo['repositoryName'])

        return repositories

    # Build environments with a btap_cli image, either tagged in the shared repository or in a legacy repository.
    @staticmethod
    def get_existing_build_env_names():
        ecr = aws_credentials.ecr_client
        repositories = AWSImageManager.list_repositories()
        build_env_names = set(x.removesuffix('_btap_cli') for x in repositories if x.endswith('_btap_cli'))
        if 'btap_cli' in repositories:
            for page in ecr.get_paginator('describe_images').paginate(repositoryName='btap_cli'):
                for image in page['imageDetails']:
                    build_env_names.update(image.get('imageTags', []))
        return sorted(build_env_names)

    def _delete_image_repository(self, repository_name=None):
        ecr = aws_credentials.ecr_client
        repositories = ecr.describe_repositories()['repositories']
        if not next((item for item in repositories if item["repositoryName"] == repository_name), None) == None:
            message = f"Deleting repository {repository_name}"
            logging.info(message)
            print(message)
            ecr.delete_repository(repositoryName=repository_name, force=True)
        else:
            message = f"Repository {repository_name} does not exists. Not Deleting it."
            logging.info(message)
            print(message)

    # Only used for simulations (btap_cli image) by analyses managed with local_managed_aws_workers.
    def get_batch(self):
        return AWSBatch(image_manager=self,
                        name=SHARED_RESOURCE_NAMES[0],
                        compute_environment=self.compute_environment
                        )

