#!/usr/bin/env bash
set -euo pipefail

REGION="${AWS_REGION:-${AWS_DEFAULT_REGION:-$(aws configure get region 2>/dev/null || true)}}"
REGION="${REGION:-us-east-1}"

echo "== 1. AWS CLI & Caller Identity (region: ${REGION}) =="
aws --version
if ! IDENTITY=$(aws sts get-caller-identity --region "${REGION}" --output json 2>/dev/null); then
  echo "FAIL: No valid AWS credentials found."
  echo "Run:  aws configure   (or aws configure sso)"
  exit 1
fi
echo "${IDENTITY}"
ACCOUNT=$(python3 -c 'import json,sys; print(json.loads(sys.stdin.read())["Account"])' <<<"${IDENTITY}")

echo ""
echo "== 2. CDK Bootstrap Stack Check =="
if aws cloudformation describe-stacks --region "${REGION}" --stack-name CDKToolkit >/dev/null 2>&1; then
  echo "OK: CDKToolkit stack exists in ${ACCOUNT}/${REGION}."
else
  echo "WARN: CDKToolkit not bootstrapped in ${ACCOUNT}/${REGION}."
  echo "Run:  cd infra && npx cdk bootstrap aws://${ACCOUNT}/${REGION}"
fi

echo ""
echo "== 3. Amazon Polly (Kajal neural bilingual voice) =="
if aws polly describe-voices --region "${REGION}" --engine neural --language-code hi-IN \
  --include-additional-language-codes --query 'Voices[?Id==`Kajal`].Id' --output text 2>/dev/null | grep -q Kajal; then
  echo "OK: Polly neural voice 'Kajal' is available in ${REGION}."
else
  echo "WARN: Polly neural voice 'Kajal' was not returned in ${REGION}. Prefer us-east-1 or ap-south-1."
fi

echo ""
echo "== 4. Amazon Bedrock Model Access Probe =="
PREFIX="us"
if [[ "${REGION}" == ap-* ]]; then
  PREFIX="apac"
elif [[ "${REGION}" == eu-* ]]; then
  PREFIX="eu"
fi

for MODEL in "${PREFIX}.amazon.nova-pro-v1:0" "${PREFIX}.amazon.nova-lite-v1:0" "${PREFIX}.anthropic.claude-haiku-4-5-20251001-v1:0"; do
  printf "Probing %-52s ... " "${MODEL}"
  if aws bedrock-runtime converse \
    --region "${REGION}" \
    --model-id "${MODEL}" \
    --messages '[{"role":"user","content":[{"text":"Reply OK"}]}]' \
    --inference-config '{"maxTokens":8,"temperature":0}' \
    >/dev/null 2>&1; then
    echo "OK"
  else
    echo "UNAVAILABLE (check Bedrock model access / Anthropic use-case form in ${REGION})"
  fi
done

echo ""
echo "Preflight complete."
