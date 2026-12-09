#!/usr/bin/env bash
# Read-only CIS AWS Foundations Benchmark v3.0 spot-check audit script (W2-04).
# Requires authenticated AWS CLI with read-only security audit permissions.
#
# Usage:
#   ./scripts/validate-cis-benchmark.sh [environment] [aws-region]

set -euo pipefail

ENVIRONMENT="${1:-prod}"
AWS_REGION="${2:-us-east-1}"
NAME_PREFIX="${ENVIRONMENT}-product-value-system"
ACCOUNT_ID="$(aws sts get-caller-identity --query Account --output text)"

PASS=0
WARN=0
FAIL=0

record_pass() { echo "[PASS] $1"; PASS=$((PASS + 1)); }
record_warn() { echo "[WARN] $1"; WARN=$((WARN + 1)); }
record_fail() { echo "[FAIL] $1"; FAIL=$((FAIL + 1)); }

echo "CIS AWS Benchmark v3.0 Read-Only Audit — Account ${ACCOUNT_ID} (${AWS_REGION}, prefix=${NAME_PREFIX})"
echo "--------------------------------------------------------------------------------"

# CIS 1.5 - Root account MFA enabled
ROOT_MFA="$(aws iam get-account-summary --query 'SummaryMap.AccountMFAEnabled' --output text 2>/dev/null || echo 0)"
[ "${ROOT_MFA}" = "1" ] && record_pass "CIS 1.5: Root account MFA enabled" || record_fail "CIS 1.5: Root account MFA NOT enabled"

# CIS 1.4 - No root access keys present
ROOT_KEYS="$(aws iam get-account-summary --query 'SummaryMap.AccountAccessKeysPresent' --output text 2>/dev/null || echo 1)"
[ "${ROOT_KEYS}" = "0" ] && record_pass "CIS 1.4: Zero root account access keys" || record_fail "CIS 1.4: Root account access keys detected"

# CIS 1.8 - IAM password policy minimum length >= 14
MIN_LEN="$(aws iam get-account-password-policy --query 'PasswordPolicy.MinimumPasswordLength' --output text 2>/dev/null || echo 0)"
if [ "${MIN_LEN}" -ge 14 ] 2>/dev/null; then
  record_pass "CIS 1.8: IAM password policy min length (${MIN_LEN} >= 14)"
else
  record_fail "CIS 1.8: IAM password policy missing or min length < 14 (${MIN_LEN})"
fi

# CIS 2.1.4 - S3 account-level Block Public Access
BPA_OK="$(aws s3control get-public-access-block --account-id "${ACCOUNT_ID}" \
  --query 'PublicAccessBlockConfiguration | [BlockPublicAcls,IgnorePublicAcls,BlockPublicPolicy,RestrictPublicBuckets]' \
  --output text 2>/dev/null || echo 'False')"
if echo "${BPA_OK}" | grep -qv "False"; then
  record_pass "CIS 2.1.4: S3 account-level Block Public Access fully enabled"
else
  record_fail "CIS 2.1.4: S3 account-level Block Public Access incomplete (${BPA_OK})"
fi

# CIS 2.2.1 & 2.2.3 - RDS encryption & private accessibility
RDS_INFO="$(aws rds describe-db-instances --db-instance-identifier "${NAME_PREFIX}-rds" --region "${AWS_REGION}" \
  --query 'DBInstances[0].[StorageEncrypted,PubliclyAccessible,MultiAZ,DeletionProtection]' --output text 2>/dev/null || echo 'MISSING')"
if [ "${RDS_INFO}" = "MISSING" ]; then
  record_warn "CIS 2.2.x: RDS instance ${NAME_PREFIX}-rds not found in ${AWS_REGION}"
else
  read -r ENC PUB MAZ DEL <<< "${RDS_INFO}"
  [ "${ENC}" = "True" ] && record_pass "CIS 2.2.1: RDS storage encrypted with KMS" || record_fail "CIS 2.2.1: RDS storage unencrypted"
  [ "${PUB}" = "False" ] && record_pass "CIS 2.2.3: RDS publicly_accessible is False" || record_fail "CIS 2.2.3: RDS is publicly accessible"
  [ "${MAZ}" = "True" ] && record_pass "Reliability: RDS Multi-AZ enabled" || record_warn "Reliability: RDS Multi-AZ disabled"
  [ "${DEL}" = "True" ] && record_pass "Reliability: RDS deletion protection enabled" || record_warn "Reliability: RDS deletion protection disabled"
fi

# CIS 3.1 - Multi-region CloudTrail enabled
TRAILS="$(aws cloudtrail describe-trails --region "${AWS_REGION}" \
  --query 'trailList[?IsMultiRegionTrail==`true`].Name' --output text 2>/dev/null || echo '')"
[ -n "${TRAILS}" ] && record_pass "CIS 3.1: Multi-region CloudTrail present (${TRAILS})" || record_fail "CIS 3.1: No multi-region CloudTrail found"

# CIS 3.7 - KMS customer-managed key annual rotation
for alias_suffix in logs data ecr; do
  ROT="$(aws kms get-key-rotation-status --key-id "alias/${NAME_PREFIX}-${alias_suffix}" --region "${AWS_REGION}" \
    --query 'KeyRotationEnabled' --output text 2>/dev/null || echo 'MISSING')"
  if [ "${ROT}" = "True" ]; then
    record_pass "CIS 3.7: KMS key rotation enabled (alias/${NAME_PREFIX}-${alias_suffix})"
  elif [ "${ROT}" = "MISSING" ]; then
    record_warn "CIS 3.7: KMS alias/${NAME_PREFIX}-${alias_suffix} not found"
  else
    record_fail "CIS 3.7: KMS key rotation disabled (alias/${NAME_PREFIX}-${alias_suffix})"
  fi
done

# CIS 3.9 - VPC Flow Logs enabled
VPC_ID="$(aws ec2 describe-vpcs --region "${AWS_REGION}" \
  --filters "Name=tag:Name,Values=${NAME_PREFIX}-vpc" \
  --query 'Vpcs[0].VpcId' --output text 2>/dev/null || echo 'None')"
if [ "${VPC_ID}" = "None" ] || [ -z "${VPC_ID}" ]; then
  record_warn "CIS 3.9: VPC ${NAME_PREFIX}-vpc not found in ${AWS_REGION}"
else
  FLOW_CNT="$(aws ec2 describe-flow-logs --region "${AWS_REGION}" \
    --filter "Name=resource-id,Values=${VPC_ID}" \
    --query 'length(FlowLogs)' --output text 2>/dev/null || echo 0)"
  [ "${FLOW_CNT}" -ge 1 ] && record_pass "CIS 3.9: VPC Flow Logs active on ${VPC_ID}" || record_fail "CIS 3.9: No VPC Flow Logs on ${VPC_ID}"
fi

# Threat detection & posture (GuardDuty, Security Hub, AWS Config)
GD_CNT="$(aws guardduty list-detectors --region "${AWS_REGION}" --query 'length(DetectorIds)' --output text 2>/dev/null || echo 0)"
[ "${GD_CNT}" -ge 1 ] && record_pass "Detection: Amazon GuardDuty detector enabled" || record_warn "Detection: GuardDuty not enabled in ${AWS_REGION}"

aws securityhub describe-hub --region "${AWS_REGION}" >/dev/null 2>&1 \
  && record_pass "Posture: AWS Security Hub enabled" \
  || record_warn "Posture: AWS Security Hub not enabled in ${AWS_REGION}"

CFG_REC="$(aws configservice describe-configuration-recorder-status --region "${AWS_REGION}" \
  --query 'ConfigurationRecordersStatus[?recording==`true`] | length(@)' --output text 2>/dev/null || echo 0)"
[ "${CFG_REC}" -ge 1 ] && record_pass "CIS 3.5: AWS Config recorder active" || record_warn "CIS 3.5: AWS Config recorder not active"

echo "--------------------------------------------------------------------------------"
echo "Summary: PASS=${PASS}  WARN=${WARN}  FAIL=${FAIL}"
[ "${FAIL}" -eq 0 ]
