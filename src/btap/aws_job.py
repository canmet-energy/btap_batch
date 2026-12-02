import json
import logging
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from random import random

import yaml

from src.btap.aws_credentials import aws_credentials
from src.btap.aws_s3 import S3
from src.btap.common_paths import common_paths
from src.btap.docker_job import DockerBTAPJob

# AWS Batch array jobs hold at most 10,000 child jobs.
MAX_ARRAY_SIZE = 10000
# Seconds between status checks of submitted jobs.
POLL_INTERVAL = 60
# Parallel S3 transfers when uploading inputs and collecting results.
S3_WORKERS = 32


# Runs datapoints as AWS Batch array jobs, one child job per datapoint. Each child finds its input folder on S3 by
# its array index and writes its output to the datapoint's own folder, so errors and logs stay per datapoint.
class AWSBTAPArrayJob:
    def __init__(self, batch=None, name=None):
        self.batch = batch
        self.name = re.sub(r'[^\w-]', '_', name)
        self.s3_bucket = aws_credentials.account_id
        self.engine_command = 'bundle exec ruby btap_cli.rb'

    # Returns each datapoint's job_data, in the same order as run_options_list.
    def run(self, run_options_list=None):
        chunks = [run_options_list[i:i + MAX_ARRAY_SIZE] for i in range(0, len(run_options_list), MAX_ARRAY_SIZE)]
        cloud_job_ids = []
        for n, chunk in enumerate(chunks):
            array_name = f"{self.name}_{n}"[-128:]
            input_folder = common_paths.s3_array_input_folder(array_name)
            self._upload_inputs(chunk, input_folder)
            cloud_job_ids.append(self._submit(chunk, input_folder, array_name))
        self._wait(cloud_job_ids, total=len(run_options_list))

        child_job_ids = []
        for cloud_job_id, chunk in zip(cloud_job_ids, chunks):
            child_job_ids.extend([f"{cloud_job_id}:{i}" for i in range(len(chunk))] if len(chunk) > 1 else [cloud_job_id])
        with ThreadPoolExecutor(S3_WORKERS) as executor:
            return list(executor.map(self._job_data, run_options_list, child_job_ids))

    def _upload_inputs(self, chunk, input_folder):
        message = f"Uploading inputs of {len(chunk)} datapoints to s3://{self.s3_bucket}/{input_folder}"
        logging.info(message)
        print(message)
        with ThreadPoolExecutor(S3_WORKERS) as executor:
            futures = [executor.submit(self._copy_with_retry,
                                       common_paths.analysis_job_id_folder(job_id=run_options[':datapoint_id']),
                                       f"{input_folder}/{index}")
                       for index, run_options in enumerate(chunk)]
            for future in futures:
                future.result()

    def _copy_with_retry(self, source, target, n=0):
        try:
            S3().copy_folder_to_s3(bucket_name=self.s3_bucket, source_folder=source, target_folder=target)
        except Exception:
            if n == 7:
                logging.exception(f'Failed to copy files from {source} to bucket {self.s3_bucket} at {target} after 7 tries.')
                raise
            time.sleep(30 + random())
            self._copy_with_retry(source, target, n=n + 1)

    def _submit(self, chunk, input_folder, array_name):
        # Single jobs (array size 1 isn't allowed) don't get an array index, hence the default of 0.
        command = (f"{self.engine_command}"
                   f" --input_path \"s3://{self.s3_bucket}/{input_folder}/${{AWS_BATCH_JOB_ARRAY_INDEX:-0}}\""
                   f" --output_path \"{common_paths.s3_btap_cli_container_output_path()}\"")
        request = dict(jobName=array_name,
                       jobQueue=self.batch.job_queue_name,
                       jobDefinition=self.batch.job_def_name,
                       containerOverrides={'command': ['/bin/bash', '-c', command]})
        if len(chunk) > 1:
            request['arrayProperties'] = {'size': len(chunk)}
        cloud_job_id = self._with_backoff(lambda: aws_credentials.batch_client.submit_job(**request))['jobId']
        message = f"Submitted {array_name} ({len(chunk)} datapoints) as job {cloud_job_id} to the job queue {self.batch.job_queue_name}"
        logging.info(message)
        print(message)
        return cloud_job_id

    def _wait(self, cloud_job_ids, total=None):
        last_message = None
        while True:
            jobs = self._with_backoff(lambda: aws_credentials.batch_client.describe_jobs(jobs=cloud_job_ids))['jobs']
            succeeded = failed = 0
            for job in jobs:
                summary = job.get('arrayProperties', {}).get('statusSummary', {job['status']: 1})
                succeeded += summary.get('SUCCEEDED', 0)
                failed += summary.get('FAILED', 0)
            message = f"{succeeded + failed}/{total} simulations finished ({failed} failed)."
            if message != last_message:
                logging.info(message)
                print(message)
                last_message = message
            if all(job['status'] in ['SUCCEEDED', 'FAILED'] for job in jobs):
                return
            time.sleep(POLL_INTERVAL + random())

    def _job_data(self, run_options, cloud_job_id):
        job_id = run_options[':datapoint_id']
        output_folder = common_paths.s3_datapoint_output_folder(job_id=job_id)
        job_data = dict(run_options)
        job_data[':job_id'] = job_id
        job_data[':s3_bucket'] = self.s3_bucket
        job_data['run_options'] = yaml.dump(run_options)
        job_data['datapoint_output_url'] = common_paths.s3_job_url(job_id=job_id)
        job_data['cloud_job_id'] = cloud_job_id
        s3client = aws_credentials.s3_client
        try:
            body = s3client.get_object(Bucket=self.s3_bucket, Key=f"{output_folder}/btap_data.json")['Body'].read()
        except s3client.exceptions.NoSuchKey:
            job_data['status'] = 'FAILED'
            job_data['container_error'] = self._read_error(output_folder)
            print(f"Datapoint {job_id} failed. The container error is: {job_data['container_error']}")
            local_json = common_paths.analysis_output_job_id_btap_json_path(job_id=job_id)
            Path(os.path.dirname(local_json)).mkdir(parents=True, exist_ok=True)
            with open(local_json, 'w') as outfile:
                json.dump(job_data, outfile, indent=4)
            return job_data
        job_data['status'] = 'SUCCEEDED'
        job_data.update(DockerBTAPJob.enumerate_eplus_warnings(json.loads(body)))
        return job_data

    def _read_error(self, output_folder):
        try:
            body = aws_credentials.s3_client.get_object(Bucket=self.s3_bucket, Key=f"{output_folder}/error.txt")['Body']
            return body.read().decode('utf-8')
        except Exception as error:
            return f"No btap_data.json or error.txt found in {output_folder}. See the job's CloudWatch log. ({error})"

    @staticmethod
    def _with_backoff(call, n=0):
        try:
            return call()
        except Exception:
            if n == 7:
                raise
            wait_time = 2 ** n + random()
            logging.warning(f"AWS call failed, retrying in {wait_time}s")
            time.sleep(wait_time)
            return AWSBTAPArrayJob._with_backoff(call, n=n + 1)
