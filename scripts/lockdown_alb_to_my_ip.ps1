<#
.SYNOPSIS
Restricts the ENVIOR prod ALB security group (ports 80 & 443) to your current public IP only.
ECS task outbound egress (0.0.0.0/0) is untouched so ENVIOR can still reach external APIs/GitHub.
#>
param(
    [string]$Region = "us-west-2",
    [string]$SecurityGroupName = "envior-prod-alb-sg"
)

$ErrorActionPreference = "Stop"

$myIp = (curl.exe -s https://checkip.amazonaws.com).Trim()
if (-not $myIp) {
    throw "Could not determine your public IP address."
}
$cidr = "$myIp/32"
Write-Host "Your current public IP: $cidr" -ForegroundColor Cyan

$sgJson = aws ec2 describe-security-groups `
    --region $Region `
    --filters "Name=group-name,Values=$SecurityGroupName" `
    --query "SecurityGroups[0]" `
    --output json

if (-not $sgJson -or $sgJson -eq "null") {
    throw "Security group '$SecurityGroupName' not found in $Region. Make sure you ran 'aws login'."
}

$sg = $sgJson | ConvertFrom-Json
$sgId = $sg.GroupId
Write-Host "Found security group: $sgId ($SecurityGroupName)" -ForegroundColor Green

# Revoke all existing ingress rules on ports 80 and 443
foreach ($perm in $sg.IpPermissions) {
    if ($perm.FromPort -in @(80, 443) -and $perm.IpProtocol -eq "tcp") {
        foreach ($range in $perm.IpRanges) {
            if ($range.CidrIp -ne $cidr) {
                Write-Host "Revoking port $($perm.FromPort) from $($range.CidrIp)..." -ForegroundColor Yellow
                aws ec2 revoke-security-group-ingress `
                    --region $Region `
                    --group-id $sgId `
                    --protocol tcp `
                    --port $perm.FromPort `
                    --cidr $range.CidrIp | Out-Null
            }
        }
    }
}

# Authorize current IP on ports 80 and 443
foreach ($port in @(80, 443)) {
    Write-Host "Allowing port $port from $cidr..." -ForegroundColor Green
    aws ec2 authorize-security-group-ingress `
        --region $Region `
        --group-id $sgId `
        --protocol tcp `
        --port $port `
        --cidr $cidr 2>$null | Out-Null
}

Write-Host "Done! Only $cidr can now reach $SecurityGroupName on ports 80/443." -ForegroundColor Cyan
