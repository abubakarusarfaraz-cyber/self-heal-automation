$ErrorActionPreference = "Stop"
$baseUrl = "http://127.0.0.1:8000"

function Show-RunResult {
    param([string]$Label, [object]$Obj)
    Write-Host "=== $Label ===" -ForegroundColor Cyan
    $Obj | Select-Object thread_id, status, step_count, pending_payload, error, final_answer | ConvertTo-Json -Depth 6
}

# 1. HITL Login -> Approve (approved = true -> completed)
$loginApproveBody = @{
    goal                 = "Log in using username tomsmith and password SuperSecretPassword!"
    start_url            = "https://the-internet.herokuapp.com/login"
    max_steps            = 8
    max_retries_per_step = 2
} | ConvertTo-Json

$loginApproveStart = Invoke-RestMethod -Method Post -Uri "$baseUrl/runs/start" -ContentType "application/json" -Body $loginApproveBody
Show-RunResult "1A. HITL Login Start" $loginApproveStart

if ($loginApproveStart.status -eq "waiting_approval") {
    $approvePayload = @{
        approved = $true
        feedback = "Approved login submit in full test suite"
    } | ConvertTo-Json

    $loginApproved = Invoke-RestMethod -Method Post -Uri "$baseUrl/runs/$($loginApproveStart.thread_id)/resume" -ContentType "application/json" -Body $approvePayload
    Show-RunResult "1B. HITL Login After Approve" $loginApproved

    if ($loginApproved.status -ne "completed") {
        throw "Expected HITL approve status 'completed', got '$($loginApproved.status)'."
    }
}
else {
    throw "Expected HITL login to pause at 'waiting_approval', got '$($loginApproveStart.status)'."
}

# 2. HITL Login -> Reject (approved = false -> failed)
$loginRejectStart = Invoke-RestMethod -Method Post -Uri "$baseUrl/runs/start" -ContentType "application/json" -Body $loginApproveBody
Show-RunResult "2A. HITL Reject Start" $loginRejectStart

if ($loginRejectStart.status -eq "waiting_approval") {
    $rejectPayload = @{
        approved = $false
        feedback = "Rejected login submit in full test suite"
    } | ConvertTo-Json

    $loginRejected = Invoke-RestMethod -Method Post -Uri "$baseUrl/runs/$($loginRejectStart.thread_id)/resume" -ContentType "application/json" -Body $rejectPayload
    Show-RunResult "2B. HITL Login After Reject" $loginRejected

    if ($loginRejected.status -ne "failed") {
        throw "Expected HITL reject status 'failed', got '$($loginRejected.status)'."
    }
}
else {
    throw "Expected HITL reject test to pause at 'waiting_approval', got '$($loginRejectStart.status)'."
}

# 3. Dynamic Loading (/dynamic_loading/2)
$dynamicLoadBody = @{
    goal                 = "Click Start, wait until Hello World! appears on the page, and report that it is visible"
    start_url            = "https://the-internet.herokuapp.com/dynamic_loading/2"
    max_steps            = 8
    max_retries_per_step = 3
} | ConvertTo-Json

$dynamicLoadRun = Invoke-RestMethod -Method Post -Uri "$baseUrl/runs/start" -ContentType "application/json" -Body $dynamicLoadBody
Show-RunResult "3. Dynamic Loading (/dynamic_loading/2)" $dynamicLoadRun

if ($dynamicLoadRun.status -ne "completed") {
    throw "Expected dynamic loading status 'completed', got '$($dynamicLoadRun.status)'."
}

# 4. Dynamic Controls (/dynamic_controls)
$dynamicCtrlBody = @{
    goal                 = "Click Enable to enable the text input, type 'Self-Healed', and confirm the input is enabled"
    start_url            = "https://the-internet.herokuapp.com/dynamic_controls"
    max_steps            = 8
    max_retries_per_step = 3
} | ConvertTo-Json

$dynamicCtrlRun = Invoke-RestMethod -Method Post -Uri "$baseUrl/runs/start" -ContentType "application/json" -Body $dynamicCtrlBody
Show-RunResult "4. Dynamic Controls (/dynamic_controls)" $dynamicCtrlRun

if ($dynamicCtrlRun.status -ne "completed") {
    throw "Expected dynamic controls status 'completed', got '$($dynamicCtrlRun.status)'."
}

Write-Host "ALL 4 HEROKUAPP TESTS PASSED." -ForegroundColor Green
