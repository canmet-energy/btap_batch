import time
import logging
from random import random
from src.btap.aws_credentials import aws_credentials
from src.btap.aws_iam_roles import IAMBatchJobRole
from src.btap.aws_job import AWSBTAPJob
from src.btap.aws_analysis_job import AWSAnalysisJob
from src.btap.common_paths import common_paths
from src.btap.constants import SHARED_RESOURCE_PREFIX


ACTIVE_JOB_STATUSES = ["SUBMITTED", "PENDING", "RUNNABLE", "STARTING", "RUNNING"]


class AWSBatch:

    # The job queue is shared by all build environments (unless queue_prefix is set to address a legacy
    # per-build-environment queue). Job definitions are per build environment since they reference its image.
    # name is one of SHARED_RESOURCE_NAMES, or the image name for a legacy per-build-environment queue.
    def __init__(self,
                 build_env_name = None,
                 image_manager=None,
                 name=None,
                 compute_environment=None,
                 queue_prefix=SHARED_RESOURCE_PREFIX
                 ):
        self.build_env_name = build_env_name
        self.image_manager = image_manager
        if compute_environment is None:
            self.compute_environment_name = f'{queue_prefix}_{name}_compute_environment'
        else:
            self.compute_environment_name = compute_environment.get_compute_environment_name()
        self.job_queue_name = f'{queue_prefix}_{name}_job_queue'
        self.job_def_name = f'{self._build_env_name()}_{image_manager.image_name}_job_def'


    def setup(self, container_vcpu = None, container_memory = None):
        if len(self.__describe_job_queues(self.job_queue_name)['jobQueues']) == 0:
            self.__create_job_queue()
        else:
            logging.info(f'Job Queue {self.job_queue_name} already exists. Using existing.')
        self.__register_job_definition(unitVCpus=container_vcpu,
                                       unitMemory=container_memory)

    def tear_down(self):
        self.deregister_job_definitions()
        self.delete_job_queue()

    def _build_env_name(self):
        if self.build_env_name is None:
            return common_paths.get_build_env_name().replace('.', '_')
        else:
            return self.build_env_name



    def __describe_job_queues(self, job_queue_name, n=0):
        batch_client = aws_credentials.batch_client
        try:
            # See https://boto3.amazonaws.com/v1/documentation/api/latest/reference/services/batch.html#Batch.Client.describe_job_queues
            return batch_client.describe_job_queues(jobQueues=[job_queue_name])
        except:
            if n == 8:
                raise (
                    f'Failed to get job Queue status for {job_queue_name} in 7 tries while using exponential backoff.')
            wait_time = 2 ** n + random()
            logging.warning(f"Implementing exponential backoff for job {job_queue_name} for {wait_time}s")
            time.sleep(wait_time)
            return self.__describe_job_queues(job_queue_name, n=n + 1)

    def __create_job_queue(self):

        message = f'Creating Job Queue {self.job_queue_name}'
        logging.info(message)
        print(message)

        batch_client = aws_credentials.batch_client

        response = batch_client.create_job_queue(jobQueueName=self.job_queue_name,
                                                 priority=100,
                                                 computeEnvironmentOrder=[
                                                     {
                                                         'order': 0,
                                                         'computeEnvironment': self.compute_environment_name
                                                     }
                                                 ])

        while True:
            describe = self.__describe_job_queues(self.job_queue_name)
            jobQueue = describe['jobQueues'][0]
            status = jobQueue['status']
            state = jobQueue['state']
            if status == 'VALID' and state == 'ENABLED':
                message = f'Created Job Queue {self.job_queue_name}, You can monitor your job queue on the AWS Batch management console dashboard.'
                logging.info(message)
                print(message)
                break
            elif status == 'INVALID':
                reason = jobQueue['statusReason']
                message = f'Failed to create job queue: {reason}'
                logging.error(message)
                exit(1)
            time.sleep(5)

        return response

    def __register_job_definition(self,
                                  unitVCpus=None,
                                  unitMemory=None):

        # Store the aws service role arn for AWSBatchServiceRole. This role is created by default when AWSBatch
        # compute environment is created for the first time via the web console automatically.
        message = f'Creating Job Definition {self.job_def_name}'
        logging.info(message)
        print(message)
        batch_client = aws_credentials.batch_client

        response = batch_client.register_job_definition(jobDefinitionName=self.job_def_name,
                                                        type='container',
                                                        containerProperties={
                                                            'image': self.image_manager.get_image_uri(),
                                                            'vcpus': unitVCpus,
                                                            'memory': unitMemory,
                                                            'jobRoleArn': IAMBatchJobRole().arn()
                                                        })

        # Only the newest revision is needed. Running jobs are not affected by deregistering older ones.
        for job_def in self.__active_job_definitions():
            if job_def['jobDefinitionArn'] != response['jobDefinitionArn']:
                batch_client.deregister_job_definition(jobDefinition=job_def['jobDefinitionArn'])

        return response

    def __active_job_definitions(self):
        paginator = aws_credentials.batch_client.get_paginator('describe_job_definitions')
        job_defs = []
        for page in paginator.paginate(jobDefinitionName=self.job_def_name, status='ACTIVE'):
            job_defs.extend(page['jobDefinitions'])
        return job_defs

    def deregister_job_definitions(self):
        batch_client = aws_credentials.batch_client
        for job_def in self.__active_job_definitions():
            message = f"Deregistering Job Definition {job_def['jobDefinitionName']}:{job_def['revision']}"
            print(message)
            logging.info(message)
            batch_client.deregister_job_definition(jobDefinition=job_def['jobDefinitionArn'])

    def delete_job_queue(self):

        describe = self.__describe_job_queues(self.job_queue_name)
        if len(describe['jobQueues']) != 0:

            batch_client = aws_credentials.batch_client
            # Disable Queue
            # Tell user
            message = f'Disable Job Queue {self.job_queue_name}'
            print(message)
            logging.info(message)
            # See https://boto3.amazonaws.com/v1/documentation/api/latest/reference/services/batch.html#Batch.Client.update_job_queue
            batch_client.update_job_queue(jobQueue=self.job_queue_name, state='DISABLED')
            while True:
                # https://boto3.amazonaws.com/v1/documentation/api/latest/reference/services/batch.html#Batch.Client.describe_job_queues
                describe = self.__describe_job_queues(self.job_queue_name)
                item = describe['jobQueues'][0]
                state = item['state']
                status = item['status']
                if state == 'DISABLED' and status == 'VALID':
                    break
                elif status == 'INVALID':
                    reason = item['statusReason']
                    raise Exception('Failed to job queue is invalid state: %s' % (reason))
                time.sleep(5)
            # Delete Queue

            # Tell user.
            message = f'Delete Job Queue {self.job_queue_name}'
            print(message)
            logging.info(message)

            # See https://boto3.amazonaws.com/v1/documentation/api/latest/reference/services/batch.html#Batch.Client.delete_job_queue
            response = batch_client.delete_job_queue(jobQueue=self.job_queue_name)
            # Wait until queue is deleted.
            while True:
                # See https://boto3.amazonaws.com/v1/documentation/api/latest/reference/services/batch.html#Batch.Client.describe_job_queues
                describe = self.__describe_job_queues(self.job_queue_name)
                if not describe['jobQueues']:
                    break
                time.sleep(5)
            return response
        else:
            print(f"Job Queue {self.job_queue_name} already deleted.")
            return True

    def create_job(self, job_id=None, reference_run=False):
        job=None
        if self.image_manager.image_name == 'btap_cli':
            job = AWSBTAPJob(batch=self, job_id=job_id)
        if self.image_manager.image_name == 'btap_batch':
            job = AWSAnalysisJob(batch=self, job_id=job_id, reference_run=reference_run)
        return job



    # Jobs of this build environment only, since the job queue is shared.
    def get_jobs(self, statuses=ACTIVE_JOB_STATUSES):
        paginator = aws_credentials.batch_client.get_paginator('list_jobs')
        jobs = []
        # With filters, list_jobs ignores jobStatus and returns jobs of every status.
        for page in paginator.paginate(jobQueue=self.job_queue_name,
                                       filters=[{'name': 'JOB_DEFINITION', 'values': [self.job_def_name]}]):
            jobs.extend(j for j in page['jobSummaryList'] if j['status'] in statuses)
        return jobs

    def get_active_jobs(self):
        jobs = self.get_jobs()
        if len(jobs) == 0:
            return None
        return jobs


    def clear_queue(self):
        jobs =  self.get_active_jobs()
        if jobs != None:
            for j in jobs:
                if j["status"] not in ["SUCCEEDED", "FAILED", "CANCELED"]:
                    print("Cancelling {}".format(j["jobId"]))
                    # Get a message to submit as justfication for the failure
                    cancel_msg = "Cancelled by user\n"
                    # Connect to AWS Batch
                    client = aws_credentials.batch_client
                    client.cancel_job(jobId=j["jobId"], reason=cancel_msg)
                    client.terminate_job(jobId=j["jobId"], reason=cancel_msg)


