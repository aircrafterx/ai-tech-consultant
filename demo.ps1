$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$EnvFile = Join-Path $RepoRoot ".env"

$Task1Port = "8000"
$Task2Port = "3001"
if (Test-Path $EnvFile) {
    Get-Content $EnvFile | ForEach-Object {
        $line = $_.Trim()
        if ($line -match '^TASK1_PORT=(.+)$') { $Task1Port = $Matches[1].Trim().Trim('"').Trim("'") }
        if ($line -match '^TASK2_PORT=(.+)$') { $Task2Port = $Matches[1].Trim().Trim('"').Trim("'") }
    }
}

$Task1Base = "http://localhost:$Task1Port"
$Task2Base = "http://localhost:$Task2Port"
$RunTag = Get-Date -Format "yyyyMMddHHmmss"

function Invoke-Api {
    param(
        [string]$Method,
        [string]$Uri,
        [object]$Body = $null
    )
    if ($null -ne $Body) {
        $json = $Body | ConvertTo-Json -Depth 10
        return Invoke-RestMethod -Method $Method -Uri $Uri -ContentType "application/json" -Body $json -TimeoutSec 30
    }
    return Invoke-RestMethod -Method $Method -Uri $Uri -TimeoutSec 15
}

Write-Host "`n=== 1. Cross-Service Health Checks ===" -ForegroundColor Cyan
$t1Health = Invoke-Api -Method "GET" -Uri "$Task1Base/health"
$t2Health = Invoke-Api -Method "GET" -Uri "$Task2Base/health"
Write-Host ("Task 1 ($Task1Base): status={0}, kb_articles={1}, kb_chunks={2}, pending_human_tasks={3}" -f `
    $t1Health.status, $t1Health.kb_articles, $t1Health.kb_chunks, $t1Health.pending_human_tasks) -ForegroundColor Green
Write-Host ("Task 2 ($Task2Base): status={0}, task1.reachable={1}" -f `
    $t2Health.status, $t2Health.task1.reachable) -ForegroundColor Green

if ($t1Health.kb_articles -eq 0) {
    Write-Host "Note: Task 1 KB currently has 0 indexed articles. To populate Brilliant Directories docs, run:" -ForegroundColor Yellow
    Write-Host "      task1-knowledge-brain\.venv\Scripts\python.exe -m app.crawler --limit 15" -ForegroundColor Yellow
}

Write-Host "`n=== 2. Ingest How-To Customer Email (Task 2 -> Task 1 /ask) ===" -ForegroundColor Cyan
$howtoResp = Invoke-Api -Method "POST" -Uri "$Task2Base/emails/ingest" -Body @{
    thread_id      = "demo-howto-$RunTag"
    customer_email = "alice@example.com"
    subject        = "How do I enable free trials on membership plans?"
    body           = "Hi, where in the Brilliant Directories Admin do I turn on the free trial toggle for a membership plan?"
}
Write-Host ("Email ID: {0} | Intent: {1} | Status: {2} | Needs Human: {3} | KB Confidence: {4}" -f `
    $howtoResp.email.id, $howtoResp.email.intent, $howtoResp.email.status, $howtoResp.needs_human, $howtoResp.draft.kb_confidence)
Write-Host ("Citations: {0}" -f (($howtoResp.draft.citations | ForEach-Object { $_.url }) -join ", "))
Write-Host "Draft Reply Preview:" -ForegroundColor DarkGray
Write-Host $howtoResp.draft.ai_draft

Write-Host "`n=== 3. Ingest Unknown Policy Email (Human Escalation Check) ===" -ForegroundColor Cyan
$unknownResp = Invoke-Api -Method "POST" -Uri "$Task2Base/emails/ingest" -Body @{
    thread_id      = "demo-policy-$RunTag"
    customer_email = "enterprise@example.com"
    subject        = "Custom HIPAA BAA & Dedicated Bare-Metal SLA"
    body           = "Do you offer a signed HIPAA Business Associate Agreement with single-tenant bare-metal servers and a 99.999% uptime penalty SLA?"
}
Write-Host ("Email ID: {0} | Intent: {1} | Status: {2} | Needs Human: {3} | Human Task ID: {4}" -f `
    $unknownResp.email.id, $unknownResp.email.intent, $unknownResp.email.status, $unknownResp.needs_human, $unknownResp.human_task_id) -ForegroundColor Yellow

Write-Host "`n=== 4. Human Edit Learning Loop & Metrics Proof ===" -ForegroundColor Cyan
$refund1 = Invoke-Api -Method "POST" -Uri "$Task2Base/emails/ingest" -Body @{
    thread_id      = "demo-refund-1-$RunTag"
    customer_email = "carol@example.com"
    subject        = "Refund request for my recent upgrade"
    body           = "Hi team, I upgraded my directory plan yesterday by mistake. Can I request a refund?"
}
Write-Host ("Draft 1 ID: {0} | Intent: {1} | Applied Rules: {2}" -f `
    $refund1.draft.id, $refund1.email.intent, $refund1.applied_rules_count)

$humanEditedReply = "Hi Carol, thanks for reaching out! Under our 30-day refund policy, please reply with your invoice ID and the email address on your account so our billing team can review and process your refund promptly."
$feedback1 = Invoke-Api -Method "POST" -Uri "$Task2Base/drafts/$($refund1.draft.id)/feedback" -Body @{
    action     = "EDIT"
    final_text = $humanEditedReply
}
Write-Host ("Feedback 1: action={0}, edit_distance_ratio={1}" -f `
    $feedback1.draft.action_type, $feedback1.draft.edit_distance_ratio) -ForegroundColor Green
if ($null -ne $feedback1.learned_rule) {
    Write-Host ("Extracted Learned Rule: {0}" -f $feedback1.learned_rule.rule_text) -ForegroundColor Green
}

$refund2 = Invoke-Api -Method "POST" -Uri "$Task2Base/emails/ingest" -Body @{
    thread_id      = "demo-refund-2-$RunTag"
    customer_email = "dave@example.com"
    subject        = "Need a refund for accidental plan renewal"
    body           = "Hello, my plan renewed earlier today and I meant to cancel. Could I get a refund?"
}
Write-Host ("Draft 2 ID: {0} | Applied Rules: {1} | Applied Golden Examples: {2}" -f `
    $refund2.draft.id, $refund2.applied_rules_count, $refund2.applied_examples_count)
Write-Host "Draft 2 Reply (with learned rule injected):" -ForegroundColor DarkGray
Write-Host $refund2.draft.ai_draft

$feedback2 = Invoke-Api -Method "POST" -Uri "$Task2Base/drafts/$($refund2.draft.id)/feedback" -Body @{
    action     = "SEND_AS_IS"
    final_text = $refund2.draft.ai_draft
}
Write-Host ("Feedback 2: action={0}, edit_distance_ratio={1}" -f `
    $feedback2.draft.action_type, $feedback2.draft.edit_distance_ratio) -ForegroundColor Green

Write-Host "`n=== 5. Learning Metrics (GET /metrics) ===" -ForegroundColor Cyan
$metrics = Invoke-Api -Method "GET" -Uri "$Task2Base/metrics"
$metrics | ConvertTo-Json -Depth 6
