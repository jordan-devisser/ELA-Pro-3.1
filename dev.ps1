[CmdletBinding()]
param(
    [ValidateSet("up", "down", "logs", "status", "reset")]
    [string] $Action = "up",

    [switch] $Force
)

$RepositoryRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$EnvironmentFile = Join-Path $RepositoryRoot ".env.local"
$ComposeFile = Join-Path $RepositoryRoot "compose.local.yml"

if (-not (Test-Path -LiteralPath $EnvironmentFile)) {
    throw @"
.env.local does not exist.

Run:
  Copy-Item dev/local/env.example .env.local

Then add your private GEMINI_API_KEY.
"@
}

$ComposeArguments = @(
    "compose",
    "--env-file", $EnvironmentFile,
    "-f", $ComposeFile
)

function Invoke-LocalCompose {
    param([string[]] $Tail)

    & docker @ComposeArguments @Tail

    if ($LASTEXITCODE -ne 0) {
        throw "Docker Compose failed with exit code $LASTEXITCODE"
    }
}

Push-Location $RepositoryRoot

try {
    switch ($Action) {
        "up" {
            Invoke-LocalCompose @(
                "up",
                "--build",
                "--detach",
                "--remove-orphans"
            )

            Invoke-LocalCompose @("ps")

            Write-Host ""
            Write-Host "Student: http://localhost:5173/?as=student"
            Write-Host "Teacher: http://localhost:5173/?as=teacher"
            Write-Host "Admin:   http://localhost:5173/?as=admin"
            Write-Host "API:     http://localhost:8000/docs"
        }

        "down" {
            # Preserves the local database volume.
            Invoke-LocalCompose @("down", "--remove-orphans")
        }

        "logs" {
            Invoke-LocalCompose @("logs", "--follow", "api", "web")
        }

        "status" {
            Invoke-LocalCompose @("ps")
        }

        "reset" {
            if (-not $Force) {
                throw @"
Reset permanently deletes this project's local PostgreSQL volume.
Re-run with:
  .\dev.ps1 reset -Force
"@
            }

            Invoke-LocalCompose @(
                "down",
                "--volumes",
                "--remove-orphans"
            )

            Invoke-LocalCompose @(
                "up",
                "--build",
                "--detach",
                "--remove-orphans"
            )
        }
    }
}
finally {
    Pop-Location
}