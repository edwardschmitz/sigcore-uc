# SigCore UC source snapshot for development review.
# Run from any working directory. No parameters are required.
$ErrorActionPreference = 'Stop'

$repo = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$zip = Join-Path $PSScriptRoot 'SigCore_UC_Source.zip'
$manifest = Join-Path $PSScriptRoot 'SigCore_UC_Source_manifest.txt'

if (-not (Test-Path (Join-Path $repo '.git'))) {
    throw "Git repository not found at $repo. Put this script in <repo>\build\."
}
if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
    throw 'Git was not found in PATH.'
}

# Include tracked files and new, non-ignored files so recent work is not lost.
Push-Location $repo
try {
    $gitOutput = & git ls-files --cached --others --exclude-standard -z
    if ($LASTEXITCODE -ne 0) { throw 'git ls-files failed.' }
} finally { Pop-Location }

# The snapshot is intentionally source-focused, across connected components.
# Include runtime/build configuration and WPF sources as well as program text.
$allowedExtensions = @(
    '.cs', '.csproj', '.sln', '.slnx', '.fs', '.fsproj', '.vb', '.vbproj',
    '.props', '.targets', '.razor', '.cshtml', '.resx',
    '.py', '.js', '.jsx', '.ts', '.tsx', '.mjs', '.cjs',
    '.html', '.htm', '.css', '.scss', '.php', '.sql',
    '.sh', '.bash', '.bat', '.cmd', '.ps1', '.psm1',
    '.json', '.jsonc', '.xml', '.config', '.toml', '.ini',
    '.yaml', '.yml', '.md', '.txt', '.editorconfig', '.gitignore',
    '.xaml', '.iss', '.conf', '.service', '.socket', '.timer', '.target', '.rules', '.desktop',
    '.gitmodules', '.dockerfile'
)
# Binary/static assets required by software projects and packaged websites.
# Do not include hardware photos or unrelated artwork.
$softwareAssetExtensions = @('.png', '.jpg', '.jpeg', '.gif', '.webp', '.svg', '.ico',
                             '.bmp', '.ttf', '.otf', '.woff', '.woff2', '.cur', '.wav')
$allowedNames = @('Dockerfile', 'Makefile', 'NuGet.Config', 'Directory.Build.props',
                  'Directory.Build.targets', 'global.json', '.editorconfig', '.gitignore')
$ignoredSegments = '(?i)(^|/)(\.git|\.vs|\.idea|\.vscode|node_modules|packages|bin|obj|dist|publish|coverage|TestResults|__pycache__|\.venv|venv|artifacts|\.next|\.cache)(/|$)'
$ignoredOutputs = '(?i)(^|/)(build/automationservice|build/pre-launch|build/revB|build/revC|build/publish|build/output)(/|$)'
$privateNames = '(?i)(^|/)(\.env($|\.)|id_rsa|id_ed25519|.*\.(pem|pfx|p12|key|snk|cer|crt|db|sqlite|sqlite3|db-wal|db-shm|log|zip|7z|exe|dll|pdb|pdf|docx|xlsx|pptx)$)'
$secretHints = '(?i)(^|/)(secrets?|credentials?|tokens?|private)[._/-]'
$privateDirectories = '(?i)(^|/)(keys|private-files|\.ssh)(/|$)'
$privateConfig = '(?i)(^|/)(properties|device|update-telemetry|releases|completed-tasks)\.json$'

$entries = New-Object System.Collections.Generic.List[string]
foreach ($relative in ($gitOutput -split "`0")) {
    if ([string]::IsNullOrWhiteSpace($relative)) { continue }
    $relative = $relative.Replace('\', '/')
    if ($relative -match $ignoredSegments -or $relative -match $ignoredOutputs -or
        $relative -match $privateNames -or $relative -match $secretHints -or
        $relative -match $privateDirectories -or $relative -match $privateConfig) { continue }
    $fullPath = Join-Path $repo ($relative.Replace('/', [IO.Path]::DirectorySeparatorChar))
    if (-not [IO.File]::Exists($fullPath)) { continue }
    $name = [IO.Path]::GetFileName($relative)
    $extension = [IO.Path]::GetExtension($name).ToLowerInvariant()
    $isSoftwareAsset = $relative.StartsWith('software/', [StringComparison]::OrdinalIgnoreCase) -and
        $extension -in $softwareAssetExtensions
    if ($extension -notin $allowedExtensions -and $name -notin $allowedNames -and -not $isSoftwareAsset) { continue }
    $entries.Add($relative)
}

# Git ignores /build/* except .bat files. Explicitly include top-level
# build source scripts, including PowerShell installers and regression tests,
# whether or not they are tracked by Git. Keep build outputs excluded.
$buildScriptExtensions = @('.bat', '.cmd', '.ps1', '.psm1', '.py', '.sh', '.bash')
foreach ($file in (Get-ChildItem -LiteralPath $PSScriptRoot -File)) {
    $extension = $file.Extension.ToLowerInvariant()
    if ($extension -notin $buildScriptExtensions) { continue }
    $relative = 'build/' + $file.Name
    if ($relative -match $ignoredSegments -or $relative -match $ignoredOutputs -or
        $relative -match $privateNames -or $relative -match $secretHints -or
        $relative -match $privateDirectories -or $relative -match $privateConfig) { continue }
    if ($relative -notin $entries) { $entries.Add($relative) }
}

# Include this script, even if it has not yet been added to Git.
$scriptRelative = 'build/zip-sigcore-source.ps1'
if ($scriptRelative -notin $entries) { $entries.Add($scriptRelative) }
$launcherRelative = 'build/zip-sigcore-source.bat'
if ((Test-Path (Join-Path $repo $launcherRelative)) -and $launcherRelative -notin $entries) { $entries.Add($launcherRelative) }

# Explicitly validate baseline inputs that the previous exporter omitted.
# Include these known repository sources even if they happen to be Git-ignored.
$required = @(
    'software/UpdaterFiles/sigcore-website.conf',
    'software/libs/SigCoreSDK/SigCoreSDK.csproj',
    'software/libs/SigCoreDesktopSupport/SigCoreDesktopSupport.csproj',
    'software/FactorySettings/getting-started-qr.png'
)
foreach ($relative in $required) {
    $path = Join-Path $repo $relative
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
        throw "Required baseline input missing from repository: $relative"
    }
    if ($relative -notin $entries) { $entries.Add($relative) }
}
$entries = @($entries | Sort-Object -Unique)
if ($entries.Count -eq 0) { throw 'No source files found.' }

# Identify the baseline without shipping Git history or private signing keys.
$gitHead = & git -C $repo rev-parse HEAD
if ($LASTEXITCODE -ne 0) { throw 'Cannot determine Git baseline revision.' }
$gitStatus = @(& git -C $repo status --porcelain)
if ($LASTEXITCODE -ne 0) { throw 'Cannot determine Git working-tree status.' }
$treeStatus = if ($gitStatus.Count -eq 0) { 'clean' } else { 'modified or untracked source present' }

Add-Type -AssemblyName System.IO.Compression
Add-Type -AssemblyName System.IO.Compression.FileSystem
if (Test-Path $zip) { Remove-Item -LiteralPath $zip -Force }
$archive = [IO.Compression.ZipFile]::Open($zip, [IO.Compression.ZipArchiveMode]::Create)
try {
    $index = 0
    foreach ($relative in $entries) {
        $fullPath = Join-Path $repo ($relative.Replace('/', [IO.Path]::DirectorySeparatorChar))
        [void][IO.Compression.ZipFileExtensions]::CreateEntryFromFile(
            $archive, $fullPath, $relative, [IO.Compression.CompressionLevel]::Optimal)
        $index++
        if ($index % 100 -eq 0) { Write-Host "Packed $index / $($entries.Count) files..." }
    }
} finally { $archive.Dispose() }

# Save the manifest both alongside and inside the archive so that a shared
# ZIP alone retains its Git baseline and source inventory.
@(
    'SigCore UC source snapshot',
    "Created: $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss zzz')",
    "Git HEAD: $gitHead",
    "Working tree: $treeStatus",
    "Files: $($entries.Count)",
    '',
    'FILES:'
) + $entries | Set-Content -LiteralPath $manifest -Encoding UTF8
$archive = [IO.Compression.ZipFile]::Open($zip, [IO.Compression.ZipArchiveMode]::Update)
try {
    [void][IO.Compression.ZipFileExtensions]::CreateEntryFromFile(
        $archive, $manifest, 'SOURCE_SNAPSHOT_MANIFEST.txt', [IO.Compression.CompressionLevel]::Optimal)
} finally { $archive.Dispose() }

$sizeMB = [Math]::Round((Get-Item $zip).Length / 1MB, 2)
Write-Host ''
Write-Host 'SUCCESS: Source archive created.' -ForegroundColor Green
Write-Host "ZIP:      $zip"
Write-Host "Manifest: $manifest"
Write-Host "Files:    $($entries.Count)"
Write-Host "Size:     $sizeMB MB"
Write-Host 'Review the manifest and configuration contents before sharing; never submit credentials, private signing keys or live databases.'
