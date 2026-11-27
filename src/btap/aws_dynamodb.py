import botocore
import logging
from decimal import Decimal
from src.btap.common_paths import common_paths
import json
from src.btap.aws_credentials import aws_credentials


class AWSResultsTable():
    def __init__(self):
        self.table = None
        self.table_name = f"{common_paths.get_build_env_name()}_results"
        self.key_schema = [
            {'AttributeName': ':datapoint_id', 'KeyType': 'HASH'},  # Partition key
            {'AttributeName': ':analysis_name', 'KeyType': 'RANGE'}  # Sort key
        ]
        self.attribute_defs = [
            {'AttributeName': ':datapoint_id', 'AttributeType': 'S'},
            {'AttributeName': ':analysis_name', 'AttributeType': 'S'}
        ]
        self.billing_mode = "PAY_PER_REQUEST"

    def create_table(self):
        if not self.table_name in aws_credentials.dynamodb_client.list_tables()['TableNames']:
            try:
                table = aws_credentials.dynamodb_resource.create_table(
                    TableName=self.table_name,
                    KeySchema=self.key_schema,
                    AttributeDefinitions=self.attribute_defs,
                    BillingMode=self.billing_mode
                )
                table.wait_until_exists()
            except botocore.exceptions.ClientError as err:
                logging.error(
                    "Couldn't create table %s. Here's why: %s: %s", self.table_name,
                    err.response['Error']['Code'], err.response['Error']['Message'])
                raise
            else:
                return self.table

    def save_results(self, dataframe):
        table = aws_credentials.dynamodb_resource.Table(self.table_name)
        with table.batch_writer() as batch:
            for index, row in dataframe.iterrows():
                batch.put_item(json.loads(row.to_json(), parse_float=Decimal))

    def save_dict_result(self, run_options):
        table = aws_credentials.dynamodb_resource.Table(self.table_name)
        with table.batch_writer() as batch:
            batch.put_item(json.loads(json.dumps(run_options), parse_float=Decimal))
