#nullable enable
using System.Diagnostics;
using System.Runtime.CompilerServices;
using System.Threading;

namespace SigCoreCommon;

/// <summary>Optional process-local transport diagnostic sink. The SDK has no database or product configuration dependency.</summary>
public static class SigCoreClientDiagnostics
{
    public delegate void DiagnosticSink(string level, string category, string eventName, string message, string sourceFile);
    private static DiagnosticSink? _sink;
    public static DiagnosticSink? Sink
    {
        get => Volatile.Read(ref _sink);
        set => Volatile.Write(ref _sink, value);
    }

    internal static void Report(string level, string category, string eventName, string message, string sourceFile)
    {
        try
        {
            var sink = Sink;
            if (sink != null) sink(level, category, eventName, message, sourceFile);
            else Trace.WriteLine($"{level} {category}/{eventName}: {message}");
        }
        catch
        {
            // A diagnostic consumer must not affect transport operation.
        }
    }
}

internal sealed class ClientDiagnosticLog
{
    public void Info(string category, string eventName, string message, [CallerFilePath] string sourceFile = "")
        => SigCoreClientDiagnostics.Report("INFO", category, eventName, message, sourceFile);
    public void Warn(string category, string eventName, string message, [CallerFilePath] string sourceFile = "")
        => SigCoreClientDiagnostics.Report("WARN", category, eventName, message, sourceFile);
    public void Error(string category, string eventName, string message, [CallerFilePath] string sourceFile = "")
        => SigCoreClientDiagnostics.Report("ERROR", category, eventName, message, sourceFile);
    public void Error(string category, string eventName, string message, Exception? ex, [CallerFilePath] string sourceFile = "")
        => Error(category, eventName, ex == null ? message : $"{message} ({ex.GetType().Name}: {ex.Message})", sourceFile);
}
