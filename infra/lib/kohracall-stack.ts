import * as path from 'path';
import * as cdk from 'aws-cdk-lib/core';
import { Construct } from 'constructs';
import * as dynamodb from 'aws-cdk-lib/aws-dynamodb';
import * as s3 from 'aws-cdk-lib/aws-s3';
import * as sns from 'aws-cdk-lib/aws-sns';
import * as iam from 'aws-cdk-lib/aws-iam';
import * as lambda from 'aws-cdk-lib/aws-lambda';
import * as apigw from 'aws-cdk-lib/aws-apigatewayv2';
import { HttpLambdaIntegration } from 'aws-cdk-lib/aws-apigatewayv2-integrations';
import { Schedule, ScheduleExpression } from 'aws-cdk-lib/aws-scheduler';
import { LambdaInvoke } from 'aws-cdk-lib/aws-scheduler-targets';
import { pythonLocalBundling } from './python-bundle';

const BACKEND_DIR = path.join(__dirname, '..', '..', 'backend');
const LAMBDA_BUNDLE_COMMAND = [
  'bash',
  '-c',
  [
    'cp -r /asset-input/handlers /asset-input/kohracall /asset-output/',
    'cd /asset-input',
    'uv export --frozen --no-dev --no-emit-project --no-hashes -o /tmp/requirements.txt',
    'uv pip install -r /tmp/requirements.txt --target /asset-output --python-version 3.12 --python-platform x86_64-unknown-linux-gnu --no-compile',
  ].join(' && '),
];

export class KohraCallStack extends cdk.Stack {
  constructor(scope: Construct, id: string, props?: cdk.StackProps) {
    super(scope, id, props);

    const profilePrefix =
      !cdk.Token.isUnresolved(this.region) && this.region.startsWith('ap-')
        ? 'apac'
        : !cdk.Token.isUnresolved(this.region) && this.region.startsWith('eu-')
          ? 'eu'
          : 'us';
    const modelId =
      this.node.tryGetContext('modelId') ??
      `${profilePrefix}.amazon.nova-pro-v1:0`;

    const table = new dynamodb.TableV2(this, 'Table', {
      partitionKey: { name: 'PK', type: dynamodb.AttributeType.STRING },
      sortKey: { name: 'SK', type: dynamodb.AttributeType.STRING },
      timeToLiveAttribute: 'expiresAt',
      removalPolicy: cdk.RemovalPolicy.DESTROY,
    });

    const audioBucket = new s3.Bucket(this, 'AudioBucket', {
      blockPublicAccess: s3.BlockPublicAccess.BLOCK_ALL,
      enforceSSL: true,
      cors: [
        {
          allowedMethods: [s3.HttpMethods.GET, s3.HttpMethods.HEAD],
          allowedOrigins: ['*'],
          allowedHeaders: ['*'],
        },
      ],
      lifecycleRules: [{ expiration: cdk.Duration.days(1) }],
      removalPolicy: cdk.RemovalPolicy.DESTROY,
      autoDeleteObjects: true,
    });

    const alerts = new sns.Topic(this, 'AlertsTopic');

    const env = {
      TABLE_NAME: table.tableName,
      AUDIO_BUCKET: audioBucket.bucketName,
      ALERTS_TOPIC_ARN: alerts.topicArn,
      MODEL_ID: modelId,
    };

    const lambdaCode = lambda.Code.fromAsset(BACKEND_DIR, {
      bundling: {
        image: cdk.DockerImage.fromRegistry('ghcr.io/astral-sh/uv:python3.12-bookworm-slim'),
        command: LAMBDA_BUNDLE_COMMAND,
        local: pythonLocalBundling(BACKEND_DIR),
      },
    });

    const pyFn = (id: string, modulePath: string, memorySize: number, timeoutSec: number) =>
      new lambda.Function(this, id, {
        code: lambdaCode,
        handler: `${modulePath}.handler`,
        runtime: lambda.Runtime.PYTHON_3_12,
        architecture: lambda.Architecture.X86_64,
        memorySize,
        timeout: cdk.Duration.seconds(timeoutSec),
        environment: env,
      });

    const worker = pyFn('WorkerFn', 'handlers.worker', 1024, 90);
    const api = pyFn('ApiFn', 'handlers.api', 512, 10);
    const corridorCheck = pyFn('CorridorCheckFn', 'handlers.corridor_check', 512, 60);

    api.addEnvironment('WORKER_FUNCTION_NAME', worker.functionName);

    table.grantReadWriteData(worker);
    table.grantReadWriteData(api);
    table.grantReadWriteData(corridorCheck);
    audioBucket.grantReadWrite(worker);
    audioBucket.grantRead(api);
    worker.grantInvoke(api);
    alerts.grantPublish(corridorCheck);

    worker.addToRolePolicy(new iam.PolicyStatement({
      actions: ['bedrock:InvokeModel', 'bedrock:InvokeModelWithResponseStream'],
      resources: [
        'arn:aws:bedrock:*::foundation-model/*',
        `arn:aws:bedrock:*:${this.account}:inference-profile/*`,
      ],
    }));
    worker.addToRolePolicy(new iam.PolicyStatement({
      actions: ['polly:SynthesizeSpeech'],
      resources: ['*'],
    }));
    api.addToRolePolicy(new iam.PolicyStatement({
      actions: ['sns:Subscribe'],
      resources: [alerts.topicArn],
    }));

    const httpApi = new apigw.HttpApi(this, 'HttpApi', {
      corsPreflight: {
        allowOrigins: (this.node.tryGetContext('allowOrigins') as string | undefined)?.split(',') ?? ['*'],
        allowMethods: [apigw.CorsHttpMethod.GET, apigw.CorsHttpMethod.POST],
        allowHeaders: ['content-type'],
      },
    });
    const apiIntegration = new HttpLambdaIntegration('ApiIntegration', api);
    for (const [method, routePath] of [
      [apigw.HttpMethod.GET, '/trains'],
      [apigw.HttpMethod.POST, '/briefings'],
      [apigw.HttpMethod.GET, '/briefings/{id}'],
      [apigw.HttpMethod.POST, '/briefings/{id}/watch'],
    ] as const) {
      httpApi.addRoutes({ path: routePath, methods: [method], integration: apiIntegration });
    }

    new Schedule(this, 'CorridorCheckSchedule', {
      schedule: ScheduleExpression.rate(cdk.Duration.minutes(15)),
      target: new LambdaInvoke(corridorCheck),
    });

    new cdk.CfnOutput(this, 'ApiUrl', { value: httpApi.apiEndpoint });
    new cdk.CfnOutput(this, 'TableName', { value: table.tableName });
    new cdk.CfnOutput(this, 'AudioBucketName', { value: audioBucket.bucketName });
    new cdk.CfnOutput(this, 'AlertsTopicArn', { value: alerts.topicArn });
  }
}
