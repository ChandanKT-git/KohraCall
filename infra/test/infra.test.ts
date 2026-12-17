import * as cdk from 'aws-cdk-lib/core';
import { Template } from 'aws-cdk-lib/assertions';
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
});
