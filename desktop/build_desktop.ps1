# 打包《巴别记》独立桌面应用（PyInstaller + pywebview）
# 用法：.\desktop\build_desktop.ps1
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Push-Location $Root
try {
    $DistDir = Join-Path $Root "dist-app"
    $WorkDir = Join-Path $Root "build-app"
    $IconPath = Join-Path $Root "desktop\app.ico"

    $argsList = @(
        "-m", "PyInstaller",
        "--noconfirm",
        "--clean",
        "--windowed",
        "--onedir",
        "--name", "BabelWorkbench",
        "--distpath", $DistDir,
        "--workpath", $WorkDir,
        "--specpath", $WorkDir,
        "--paths", (Join-Path $Root "scripts"),
        "--add-data", "$(Join-Path $Root 'dashboard');dashboard",
        "--add-data", "$(Join-Path $Root 'scripts');scripts",
        "--add-data", "$(Join-Path $Root 'templates');templates",
        "--hidden-import", "_common",
        "--hidden-import", "align",
        "--hidden-import", "compare_service",
        "--hidden-import", "glossary_service",
        "--hidden-import", "qa_service",
        "--hidden-import", "llm_service",
        "--hidden-import", "bilingual_export",
        "--hidden-import", "dashboard_server",
        "--hidden-import", "estimate",
        "--hidden-import", "review",
        "--hidden-import", "check",
        "--hidden-import", "export",
        "--hidden-import", "prepare",
        "--hidden-import", "extract",
        "--hidden-import", "build",
        "--hidden-import", "webview.platforms.winforms",
        "--hidden-import", "webview.platforms.edgechromium",
        "--collect-data", "webview",
        "--collect-binaries", "webview",
        "--collect-binaries", "clr_loader",
        "--collect-binaries", "pythonnet",
        "--exclude-module", "matplotlib",
        "--exclude-module", "scipy",
        "--exclude-module", "numpy",
        "--exclude-module", "pandas",
        "--exclude-module", "PIL",
        "--exclude-module", "lxml",
        "--exclude-module", "PyQt5",
        "--exclude-module", "PyQt6",
        "--exclude-module", "PySide6",
        "--exclude-module", "wx",
        "--exclude-module", "IPython",
        "--exclude-module", "jupyter",
        "--exclude-module", "pytest",
        "--exclude-module", "torch",
        "--exclude-module", "fitz",
        "--exclude-module", "pymupdf",
        "--exclude-module", "pypdf",
        "--exclude-module", "onnxruntime",
        "--exclude-module", "speech_recognition",
        "--exclude-module", "markitdown",
        "--exclude-module", "pdfminer",
        "--exclude-module", "pypdfium2",
        "--exclude-module", "pypdfium2_raw",
        "--exclude-module", "pydantic",
        "--exclude-module", "pydantic_core",
        "--exclude-module", "magika",
        "--exclude-module", "pydub",
        "--exclude-module", "openai",
        "--exclude-module", "anthropic",
        "--exclude-module", "cryptography",
        "--exclude-module", "fontTools"
    )
    if (Test-Path $IconPath) {
        $argsList += @("--icon", $IconPath)
    }
    $argsList += (Join-Path $Root "desktop\app_main.py")

    Write-Host "正在打包独立桌面应用 BabelWorkbench（瘦身版）..." -ForegroundColor Cyan
    & python @argsList
    if ($LASTEXITCODE -ne 0) {
        throw "PyInstaller 打包失败（退出码 $LASTEXITCODE）"
    }

    # 清除打包产物中误带入的本地私钥/缓存文件
    $AppOutDir = Join-Path $DistDir "BabelWorkbench"
    $bundledDash = Join-Path $AppOutDir "_internal\dashboard"
    foreach ($secret in @("llm_config.json", "data.json", "pricing.json")) {
        $p = Join-Path $bundledDash $secret
        if (Test-Path $p) { Remove-Item $p -Force }
    }

    $exe = Join-Path $AppOutDir "BabelWorkbench.exe"
    $dirMb = [math]::Round(((Get-ChildItem $AppOutDir -Recurse -File | Measure-Object Length -Sum).Sum / 1MB), 2)
    Write-Host "目录打包完成：$exe ($dirMb MB)" -ForegroundColor Green

    # 自动打成可分发的 ZIP 压缩包并生成 SHA256SUMS.txt
    $ZipName = "BabelWorkbench-win64.zip"
    $ZipPath = Join-Path $DistDir $ZipName
    if (Test-Path $ZipPath) { Remove-Item $ZipPath -Force }
    Compress-Archive -Path $AppOutDir -DestinationPath $ZipPath -CompressionLevel Optimal
    $zipMb = [math]::Round(((Get-Item $ZipPath).Length / 1MB), 2)
    $hash = (Get-FileHash -Path $ZipPath -Algorithm SHA256).Hash.ToLowerInvariant()
    $SumsPath = Join-Path $DistDir "SHA256SUMS.txt"
    [System.IO.File]::WriteAllText($SumsPath, "$hash  $ZipName`n", [System.Text.UTF8Encoding]::new($false))
    Write-Host "分发压缩包：$ZipPath ($zipMb MB)" -ForegroundColor Green
    Write-Host "SHA256：$hash" -ForegroundColor Cyan
} finally {
    Pop-Location
}
