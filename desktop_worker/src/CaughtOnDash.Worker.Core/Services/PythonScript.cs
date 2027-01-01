using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Threading;
using System.Threading.Tasks;
using CaughtOnDash.Worker.Models;

namespace CaughtOnDash.Worker.Services
{
    /// <summary>Runs one of the scripts beside analyze.py to its end.</summary>
    internal static class PythonScript
    {
        /// <summary>The script's path, whether or not it is there.</summary>
        public static string Find(WorkerConfig config, string scriptName) =>
            Path.Combine(Path.GetDirectoryName(PythonAnalyzer.ResolveScriptPath(config)) ?? "", scriptName);

        /// <summary>Its exit code and what it wrote to stdout and stderr. A TimeoutException when it took too long.</summary>
        public static async Task<(int ExitCode, string Stdout, string Stderr)> RunAsync(
            string python, string script, IEnumerable<string> arguments, TimeSpan timeout,
            CancellationToken cancellationToken, bool belowNormalPriority = false)
        {
            var scriptName = Path.GetFileName(script);
            if (!File.Exists(script))
            {
                throw new InvalidOperationException($"{scriptName} not found at '{script}'");
            }

            var startInfo = new ProcessStartInfo
            {
                FileName = python,
                RedirectStandardOutput = true,
                RedirectStandardError = true,
                UseShellExecute = false,
                CreateNoWindow = true,
                WorkingDirectory = Path.GetDirectoryName(script) ?? Environment.CurrentDirectory,
            };
            startInfo.ArgumentList.Add(script);
            foreach (var argument in arguments)
            {
                startInfo.ArgumentList.Add(argument);
            }

            using var process = new Process { StartInfo = startInfo };
            process.Start();
            if (belowNormalPriority)
            {
                try
                {
                    process.PriorityClass = ProcessPriorityClass.BelowNormal;
                }
                catch (Exception)
                {
                    // It ended already, or the system refuses: it then runs as any other.
                }
            }
            using var timeoutSource = new CancellationTokenSource(timeout);
            using var linked = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken, timeoutSource.Token);
            try
            {
                // Both pipes at once, so neither can fill up and block the script.
                var stdout = process.StandardOutput.ReadToEndAsync(linked.Token);
                var stderr = process.StandardError.ReadToEndAsync(linked.Token);
                await process.WaitForExitAsync(linked.Token);
                return (process.ExitCode, await stdout, await stderr);
            }
            catch (OperationCanceledException)
            {
                PythonAnalyzer.KillProcessTree(process);
                if (!cancellationToken.IsCancellationRequested)
                {
                    throw new TimeoutException($"{scriptName} did not finish within {timeout.TotalMinutes:0} minutes");
                }
                throw;
            }
        }
    }
}
