import * as cdk from 'aws-cdk-lib/core';
import { Match, Template } from 'aws-cdk-lib/assertions';
import { KohraCallStack } from '../lib/kohracall-stack';

test('stack declares the KohraCall resources', () => {
  const app = new cdk.App({ context: { 'aws:cdk:bundling-stacks': [] } }); // skip Docker bundling in unit tests
  const stack = new KohraCallStack(app, 'TestStack', { env: { account: '123456789012', region: 'us-east-1' } });
  const t = Template.fromStack(stack);

  t.resourceCountIs('AWS::DynamoDB::GlobalTable', 1);
  t.resourceCountIs('AWS::SNS::Topic', 1);
  t.resourceCountIs('AWS::Scheduler::Schedule', 1);
  t.resourceCountIs('AWS::ApiGatewayV2::Route', 4);
  t.resourcePropertiesCountIs('AWS::Lambda::Function', { Runtime: 'python3.12' }, 3);
  for (const handler of [
    'handlers.api.handler',
    'handlers.worker.handler',
    'handlers.corridor_check.handler',
  ]) {
    t.hasResourceProperties('AWS::Lambda::Function', {
      Handler: handler,
      Runtime: 'python3.12',
      Architectures: ['x86_64'],
    });
  }
  t.hasResourceProperties('AWS::Lambda::Function', {
    Environment: {
      Variables: Match.objectLike({
        MODEL_ID: 'us.amazon.nova-pro-v1:0',
      }),
    },
  });
});

test('stack switches default Bedrock profile prefix for ap-south-1', () => {
  const app = new cdk.App({ context: { 'aws:cdk:bundling-stacks': [] } });
  const stack = new KohraCallStack(app, 'ApacStack', { env: { account: '123456789012', region: 'ap-south-1' } });
  const t = Template.fromStack(stack);

  t.hasResourceProperties('AWS::Lambda::Function', {
    Environment: {
      Variables: Match.objectLike({
        MODEL_ID: 'apac.amazon.nova-pro-v1:0',
      }),
    },
  });
});
