# SigCore client SDK (additive first step)

The new client library is `software/libs/SigCoreSDK/SigCoreSDK.csproj`.
It preserves the existing SigCoreCommon C# namespaces and network protocol but builds the separate SigCoreSDK.dll assembly, packed as SigCore.SDK 1.0.0-preview.1. Its only NuGet dependencies are Newtonsoft.Json and Zeroconf; no GPIO, I2C, DB, launcher or update code. SDK diagnostics use a process-local optional sink, defaulting to Trace. The analog protocol domains are declared explicitly in the SDK.

## Stage 1: build a package without excising anything

Extract this ZIP at the SigCore repository root. It adds files only; it does not edit the current build or deploy anything. From the SigCore build directory:

    build-sdk

This produces build/sdk-packages/SigCore.SDK.1.0.0-preview.1.nupkg. Alternatively pass the existing TestCentrix sdk-packages directory as a quoted argument to build-sdk.bat. Use the separately delivered TestCentrix integration overlay and copy this exact package into that repository's sdk-packages directory. Run build, test-local, test-automation in TestCentrix using the existing approved bench conditions. Never overwrite an already-distributed package version with changed contents.

The current SigCoreCommon monolith is deliberately untouched at this stage so the active 2.0.29 distribution and pending excision patch remain valid. This is temporary; do not evolve both copies. The separately delivered SigCore integration Git patch removes the old client/protocol sources on the post-excision tree when ready.

## Scope and limitations

This is an SDK preview, not a 3.0.0 installer or a standalone TestCentrix release. The public protocol message source is byte-identical to the original. Analog enum names/ordinals and JSON wire keys remain unchanged; the new SDK contains public top-level analog enums instead of hardware nested enums. The unused SystemPropertiesPayload hardware-config constructor is replaced with scalar arguments. Existing C# clients need to rebuild against the new assembly; binary compatibility with the old Common DLL is not promised.

The original nullable annotations remain enabled, but legacy nullable flow warnings are deferred in this extracted library. New diagnostics code enables full nullable analysis. No .NET SDK is installed in the authoring workspace, so package generation, compile and runtime verification are pending on the developer PC.
