#!/usr/bin/env node
import * as cdk from 'aws-cdk-lib/core';
import { KohraCallStack } from '../lib/kohracall-stack';

const app = new cdk.App();
new KohraCallStack(app, 'KohraCallStack', {
  env: {
    account: process.env.CDK_DEFAULT_ACCOUNT,
    region: process.env.CDK_DEFAULT_REGION ?? 'us-east-1',
  },
});
