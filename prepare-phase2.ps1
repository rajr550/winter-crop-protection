param([switch]$EncoderOnly)
# Optional setup for another Windows x64 development laptop. No cloud runtime.
$ErrorActionPreference = "Stop"
$target = Join-Path $PSScriptRoot ".phase2-models"
New-Item -ItemType Directory -Force -Path $target | Out-Null

function Get-PhaseTwoArtifact([string]$Url, [string]$Name, [string]$Expected) {
    $file = Join-Path $target $Name
    if (!(Test-Path -LiteralPath $file)) {
        $partial = "$file.partial"
        & curl.exe --fail --location --show-error --retry 2 --proto "=https" --proto-redir "=https" $Url --output $partial
        if ($LASTEXITCODE) { throw "Download failed for $Name" }
        if ((Get-FileHash -LiteralPath $partial -Algorithm SHA256).Hash -ne $Expected) {
            throw "Unexpected download digest for $Name"
        }
        Move-Item -LiteralPath $partial -Destination $file
    }
    if ((Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash -ne $Expected) {
        throw "Unexpected local digest for $Name"
    }
    Write-Output "Verified $Name"
}

$base = "https://huggingface.co/Xenova/all-MiniLM-L6-v2/resolve/751bff37182d3f1213fa05d7196b954e230abad9"
Get-PhaseTwoArtifact "$base/tokenizer.json" "tokenizer.json" "da0e79933b9ed51798a3ae27893d3c5fa4a201126cef75586296df9b4d2c62a0"
Get-PhaseTwoArtifact "$base/onnx/model_quantized.onnx" "minilm.onnx" "afdb6f1a0e45b715d0bb9b11772f032c399babd23bfc31fed1c170afc848bdb1"
if ($EncoderOnly) { return }
Get-PhaseTwoArtifact "https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/91cad51170dc346986eccefdc2dd33a9da36ead9/qwen2.5-1.5b-instruct-q4_k_m.gguf" "qwen.gguf" "6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e"
Get-PhaseTwoArtifact "https://github.com/ggml-org/llama.cpp/releases/download/b13494/llama-b13494-bin-win-cpu-x64.zip" "llama.zip" "60d3182c9ef369847771545e47a28904823e3309ca5c36044f1ab503c00acf9f"
$cpu = Join-Path $target "cpu"
if (!(Test-Path -LiteralPath $cpu)) {
    Expand-Archive -LiteralPath (Join-Path $target "llama.zip") -DestinationPath $cpu
}
if ((Get-FileHash -LiteralPath (Join-Path $cpu "llama-completion.exe")).Hash -ne "c9f805df41afa51e578fe6287c9cc67d2f1bbf6029c4e48e06e6ffea478e66ed") {
    throw "CPU runtime verification failed"
}
Write-Output "Verified Windows CPU runtime"

